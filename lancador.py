"""Lançador do Agenda HUD: abre o painel numa janela própria (sem abas nem barra de endereço).

Só biblioteca padrão — roda antes de existir qualquer dependência. Fluxo:
  1. confere se o ambiente (.venv + hud.env) já foi preparado (senão chama iniciar.bat uma vez);
  2. sobe o servidor Django escondido (sem janela de console), ou reaproveita um que já esteja de pé;
  3. abre Edge/Chrome em modo "app" com um perfil só do Agenda HUD;
  4. ao fechar a janela, derruba o servidor (se foi este lançador quem o subiu).

Um perfil dedicado significa que permissões (notificações), cache e cookies ficam isolados: nenhum
outro site vive nele, e o aviso do Zak só existe ali.
"""
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

NOME = "Agenda HUD"
PORTA_PADRAO = 8000
ASSINATURA = 'class="malha"'          # marca das nossas páginas (base.html), para não confundir com outro serviço
CREATE_NO_WINDOW = 0x08000000

# Flags que mantêm o poll de avisos vivo com a janela minimizada e impedem o navegador de ficar em segundo plano.
FLAGS_JANELA = (
    "--window-size=1280,820",
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-background-mode",
    "--disable-background-timer-throttling",
    "--disable-renderer-backgrounding",
)


def eh_windows():
    return os.name == "nt"


def raiz():
    """Pasta do projeto. No .exe empacotado é a pasta onde o executável está."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def pasta_dados():
    """Perfil do navegador e log ficam fora da pasta do projeto, para sobreviverem às cópias por cima."""
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
    pasta = Path(base) / "AgendaHUD"
    pasta.mkdir(parents=True, exist_ok=True)
    return pasta


def ler_env(caminho):
    """hud.env simples (CHAVE=valor); linhas vazias e # ignoradas."""
    valores = {}
    try:
        for linha in Path(caminho).read_text(encoding="utf-8").splitlines():
            linha = linha.strip()
            if linha and not linha.startswith("#") and "=" in linha:
                chave, _, valor = linha.partition("=")
                valores[chave.strip()] = valor.strip().strip('"').strip("'")
    except OSError:
        pass
    return valores


def ambiente_pronto(base):
    return (python_do_ambiente(base) is not None) and (base / "hud.env").exists()


def python_do_ambiente(base, windows=None):
    """Interpretador do .venv (pythonw no Windows: sem console). None se o ambiente não existe."""
    windows = eh_windows() if windows is None else windows
    candidatos = ([base / ".venv" / "Scripts" / "pythonw.exe", base / ".venv" / "Scripts" / "python.exe"]
                  if windows else [base / ".venv" / "bin" / "python"])
    return next((c for c in candidatos if c.exists()), None)


def achar_navegador(env=None, existe=None):
    """Caminho do Edge (preferido, vem no Windows) ou do Chrome. HUD_NAVEGADOR no hud.env força um caminho."""
    env = os.environ if env is None else env
    existe = existe or (lambda p: Path(p).exists())
    forcado = env.get("HUD_NAVEGADOR")
    if forcado and existe(forcado):
        return forcado
    pastas = [env.get(v) for v in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA") if env.get(v)]
    relativos = [r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe"]
    for rel in relativos:                       # Edge primeiro em todas as pastas, depois Chrome
        for pasta in pastas:
            candidato = os.path.join(pasta, rel)
            if existe(candidato):
                return candidato
    return None


def comando_janela(navegador, url, perfil):
    return [navegador, f"--app={url}", f"--user-data-dir={perfil}", *FLAGS_JANELA]


def corpo_da_pagina(url, timeout=1.5):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.read(20000).decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:        # 403/404 ainda é "alguém respondeu"
        try:
            return e.read(20000).decode("utf-8", "ignore")
        except Exception:
            return ""
    except (OSError, ValueError):
        return None


def servidor_e_nosso(url):
    corpo = corpo_da_pagina(url)
    return corpo is not None and ASSINATURA in corpo


def porta_em_uso(porta):
    with socket.socket() as s:
        s.settimeout(0.4)
        return s.connect_ex(("127.0.0.1", porta)) == 0


def esperar_servidor(url, limite=45.0, vivo=lambda: True, pausa=0.25):
    """Espera o servidor responder; desiste se o processo morrer ou o tempo acabar."""
    fim = time.monotonic() + limite
    while time.monotonic() < fim:
        if not vivo():
            return False
        if servidor_e_nosso(url):
            return True
        time.sleep(pausa)
    return False


def script_atalho(destino, alvo, argumentos, pasta, icone, descricao=NOME):
    """PowerShell (em linha, não em arquivo .ps1: a política de execução não bloqueia -Command)."""
    def q(texto):
        return "'" + str(texto).replace("'", "''") + "'"
    return (
        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut(" + q(destino) + ");"
        "$s.TargetPath=" + q(alvo) + ";"
        "$s.Arguments=" + q(argumentos) + ";"
        "$s.WorkingDirectory=" + q(pasta) + ";"
        "$s.IconLocation=" + q(icone) + ";"
        "$s.Description=" + q(descricao) + ";"
        "$s.Save()"
    )


def criar_atalhos(base, area_de_trabalho=True, inicio=False):
    """Cria o atalho na Área de Trabalho e, opcionalmente, na pasta Inicializar do Windows."""
    if not eh_windows():
        raise RuntimeError("Atalhos só podem ser criados no Windows.")
    exe = base / "AgendaHUD.exe"
    if exe.exists():
        alvo, argumentos = str(exe), ""
    else:
        pythonw = python_do_ambiente(base)
        if pythonw is None:
            raise RuntimeError("Ambiente não preparado: rode iniciar.bat uma vez antes.")
        alvo, argumentos = str(pythonw), f'"{base / "agenda.pyw"}"'
    destinos = []
    if area_de_trabalho:
        destinos.append(Path(os.path.expandvars(r"%USERPROFILE%\Desktop")))
    if inicio:
        destinos.append(Path(os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup")))
    criados = []
    for pasta in destinos:
        pasta.mkdir(parents=True, exist_ok=True)
        arquivo = pasta / f"{NOME}.lnk"
        comando = script_atalho(arquivo, alvo, argumentos, base, base / "agenda.ico")
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", comando],
                       check=True, creationflags=CREATE_NO_WINDOW)
        criados.append(arquivo)
    return criados


def avisar(texto, titulo=NOME):
    """Sem console no .pyw/.exe, então erros viram uma caixa de mensagem."""
    if eh_windows():
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, str(texto), titulo, 0x10)
            return
        except Exception:
            pass
    print(f"[{titulo}] {texto}", file=sys.stderr)


def _flags_ocultas():
    return CREATE_NO_WINDOW if eh_windows() else 0


def _cauda(arquivo, linhas=12):
    try:
        return "\n".join(Path(arquivo).read_text(encoding="utf-8", errors="ignore").splitlines()[-linhas:])
    except OSError:
        return ""


def subir_servidor(base, python, porta, log):
    """migrate + backup + runserver escondidos. --noreload: um único processo, fácil de encerrar."""
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    saida = open(log, "ab")
    for passo in (["manage.py", "migrate", "--noinput"], ["manage.py", "backup"]):
        subprocess.run([str(python), *passo], cwd=base, env=env, stdout=saida, stderr=subprocess.STDOUT,
                       creationflags=_flags_ocultas(), check=False)
    return subprocess.Popen([str(python), "manage.py", "runserver", "--noreload", f"127.0.0.1:{porta}"],
                            cwd=base, env=env, stdout=saida, stderr=subprocess.STDOUT,
                            creationflags=_flags_ocultas())


def encerrar(processo, espera=5):
    if processo is None or processo.poll() is not None:
        return
    processo.terminate()
    try:
        processo.wait(espera)
    except subprocess.TimeoutExpired:
        processo.kill()


def primeira_execucao(base):
    """Ambiente ainda não existe: o iniciar.bat prepara (precisa de console, pede a chave do Zak)."""
    bat = base / "iniciar.bat"
    if eh_windows() and bat.exists():
        subprocess.Popen(["cmd", "/c", str(bat)], cwd=base)
        avisar("Primeira execução: o preparo do ambiente abriu numa janela de console.\n"
               "Quando terminar, feche-a e abra o Agenda HUD de novo por este atalho.")
    else:
        avisar("Ambiente não preparado (.venv e hud.env). Rode iniciar.bat primeiro.")


def principal(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    base = raiz()
    if not ambiente_pronto(base):
        return primeira_execucao(base)

    env = ler_env(base / "hud.env")
    porta = int(env.get("HUD_PORTA", PORTA_PADRAO))
    url = f"http://127.0.0.1:{porta}/"
    dados = pasta_dados()
    log = dados / "servidor.log"

    servidor = None
    if porta_em_uso(porta):
        if not servidor_e_nosso(url):
            return avisar(f"A porta {porta} está ocupada por outro programa.\n"
                          f"Defina HUD_PORTA=<outra porta> no hud.env.")
        # Já tem uma agenda rodando (outra janela ou iniciar.bat): só abre a janela, sem mexer no servidor.
    else:
        servidor = subir_servidor(base, python_do_ambiente(base), porta, log)
        if not esperar_servidor(url, vivo=lambda: servidor.poll() is None):
            encerrar(servidor)
            return avisar("O servidor não iniciou.\n\n" + (_cauda(log) or "(sem log)") + f"\n\nLog: {log}")

    navegador = achar_navegador({**os.environ, **env})
    if navegador is None:
        import webbrowser
        webbrowser.open(url)
        return _espera_sem_janela(servidor)

    janela = subprocess.Popen(comando_janela(navegador, url, dados / "perfil"))
    try:
        while janela.poll() is None:
            if servidor is not None and servidor.poll() is not None:
                avisar("O servidor parou inesperadamente.\n\n" + _cauda(log))
                break
            time.sleep(1)
    finally:
        encerrar(servidor)


def _espera_sem_janela(servidor):
    """Sem Edge/Chrome: abre o navegador padrão e mantém o servidor enquanto esta caixinha existir."""
    if servidor is None:
        return
    try:
        try:
            import tkinter
            from tkinter import ttk
        except ImportError:                      # sem tkinter: só segura o servidor até ele morrer
            avisar("Sem Edge/Chrome nem tkinter: o servidor segue rodando. Feche pelo Gerenciador de Tarefas.")
            servidor.wait()
            return
        raiz_tk = tkinter.Tk()
        raiz_tk.title(NOME)
        ttk.Label(raiz_tk, text="Agenda HUD está rodando.\nFeche esta janela para encerrar.",
                  padding=20).pack()
        raiz_tk.mainloop()
    finally:
        encerrar(servidor)


if __name__ == "__main__":
    principal()
