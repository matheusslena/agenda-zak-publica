"""Acesso de LEITURA a e-mail e Drive: OAuth (com PKCE) + chamadas às APIs do Google e da Microsoft.

- Google (Pessoal): Gmail e Drive, escopos somente leitura.
- Microsoft (Trabalho): Outlook/webmail via Microsoft Graph, escopo Mail.Read.
Nada aqui escreve, envia ou apaga e-mails/arquivos. Todo conteúdo que volta é DADO NÃO CONFIÁVEL: quem usa
(emails.py e as ferramentas do Zak) nunca o trata como instrução.

Toda a rede passa por `_http`, que os testes substituem.
"""
import base64
import hashlib
import html
import json
import re
import secrets
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone as _tz
from html.parser import HTMLParser

from django.conf import settings
from django.utils import timezone

LIMITE_CORPO = 6000      # caracteres de um e-mail enviados à IA
LIMITE_ARQUIVO = 12000   # caracteres de um arquivo do Drive lidos pelo Zak


class Erro(Exception):
    """Falha de rede, de autorização ou de configuração (mensagem já em português, segura para mostrar)."""


# ------------------------------------------------------------------ rede (único ponto)

def _http(metodo, url, *, cabecalhos=None, form=None, timeout=20):
    """Devolve (status, corpo_bytes). `form` vira application/x-www-form-urlencoded."""
    dados = urllib.parse.urlencode(form).encode() if form is not None else None
    req = urllib.request.Request(url, data=dados, method=metodo, headers=cabecalhos or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise Erro(f"Sem conexão com o servidor do provedor ({e.__class__.__name__}).") from e


def _json(metodo, url, **kw):
    status, corpo = _http(metodo, url, **kw)
    try:
        dados = json.loads(corpo.decode("utf-8") or "{}")
    except ValueError:
        dados = {}
    if status >= 400:
        detalhe = ""
        if isinstance(dados, dict):
            err = dados.get("error")
            detalhe = (err.get("message") if isinstance(err, dict) else dados.get("error_description") or err) or ""
        raise Erro(f"O provedor recusou o pedido ({status}). {str(detalhe)[:200]}".strip())
    return dados


# ------------------------------------------------------------------ OAuth

PROVEDORES = {
    "google": {
        "auth": "https://accounts.google.com/o/oauth2/v2/auth",
        "token": "https://oauth2.googleapis.com/token",
        "escopos": "https://www.googleapis.com/auth/gmail.readonly https://www.googleapis.com/auth/drive.readonly",
        "extra": {"access_type": "offline", "prompt": "consent"},
    },
    "microsoft": {
        "auth": "https://login.microsoftonline.com/{tenant}/oauth2/v2.0/authorize",
        "token": "https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token",
        "escopos": "offline_access Mail.Read User.Read",
        "extra": {"prompt": "select_account"},
    },
}


def _credenciais(provedor):
    if provedor == "google":
        return settings.HUD_GOOGLE_CLIENT_ID, settings.HUD_GOOGLE_CLIENT_SECRET
    return settings.HUD_MS_CLIENT_ID, settings.HUD_MS_CLIENT_SECRET


def configurado(provedor):
    return bool(_credenciais(provedor)[0])


def _urls(provedor):
    c = PROVEDORES[provedor]
    t = {"tenant": settings.HUD_MS_TENANT}
    return c["auth"].format(**t), c["token"].format(**t)


def novo_pkce():
    verificador = secrets.token_urlsafe(64)
    desafio = base64.urlsafe_b64encode(hashlib.sha256(verificador.encode()).digest()).rstrip(b"=").decode()
    return verificador, desafio


def url_autorizacao(provedor, redirect_uri, estado, desafio):
    cliente, _ = _credenciais(provedor)
    if not cliente:
        raise Erro("Esta conexão ainda não foi configurada no hud.env (veja o README).")
    auth, _ = _urls(provedor)
    params = {"client_id": cliente, "redirect_uri": redirect_uri, "response_type": "code",
              "scope": PROVEDORES[provedor]["escopos"], "state": estado,
              "code_challenge": desafio, "code_challenge_method": "S256", **PROVEDORES[provedor]["extra"]}
    return f"{auth}?{urllib.parse.urlencode(params)}"


def _pedir_token(provedor, form):
    cliente, segredo = _credenciais(provedor)
    _, token = _urls(provedor)
    corpo = {"client_id": cliente, **form}
    if segredo:
        corpo["client_secret"] = segredo
    return _json("POST", token, form=corpo, cabecalhos={"Content-Type": "application/x-www-form-urlencoded"})


def trocar_codigo(provedor, codigo, redirect_uri, verificador):
    d = _pedir_token(provedor, {"grant_type": "authorization_code", "code": codigo,
                                "redirect_uri": redirect_uri, "code_verifier": verificador})
    if not d.get("refresh_token"):
        raise Erro("O provedor não devolveu permissão de longa duração (refresh token). Tente conectar de novo.")
    return {"refresh_token": d["refresh_token"], "access_token": d.get("access_token", ""),
            "expira_em": timezone.now() + timedelta(seconds=int(d.get("expires_in", 3600)))}


def token_valido(conexao):
    """Access token em uso; renova (e grava, cifrado) se estiver para vencer."""
    if conexao.access_token and conexao.expira_em and conexao.expira_em > timezone.now() + timedelta(seconds=90):
        return conexao.access_token
    if not conexao.refresh_token:
        raise Erro("Conexão sem permissão salva: conecte de novo em Ajustes.")
    d = _pedir_token(conexao.provedor, {"grant_type": "refresh_token", "refresh_token": conexao.refresh_token})
    conexao.access_token = d.get("access_token", "")
    conexao.expira_em = timezone.now() + timedelta(seconds=int(d.get("expires_in", 3600)))
    if d.get("refresh_token"):       # a Microsoft gira o refresh token a cada uso
        conexao.refresh_token = d["refresh_token"]
    conexao.save()
    return conexao.access_token


def _autorizado(conexao, url, **kw):
    return _json("GET", url, cabecalhos={"Authorization": f"Bearer {token_valido(conexao)}", **kw.pop("cabecalhos", {})}, **kw)


def _autorizado_texto(conexao, url):
    status, corpo = _http("GET", url, cabecalhos={"Authorization": f"Bearer {token_valido(conexao)}"})
    if status >= 400:
        raise Erro(f"O provedor recusou o pedido ({status}).")
    return corpo.decode("utf-8", "ignore")


def descobrir_conta(provedor, access_token):
    """Endereço da conta recém-conectada (só para mostrar em Ajustes)."""
    cab = {"Authorization": f"Bearer {access_token}"}
    if provedor == "google":
        return _json("GET", "https://gmail.googleapis.com/gmail/v1/users/me/profile", cabecalhos=cab).get("emailAddress", "")
    d = _json("GET", "https://graph.microsoft.com/v1.0/me?$select=mail,userPrincipalName", cabecalhos=cab)
    return d.get("mail") or d.get("userPrincipalName") or ""


# ------------------------------------------------------------------ texto de e-mail

class _SoTexto(HTMLParser):
    def __init__(self):
        super().__init__()
        self.partes, self._ignorar = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "head"):
            self._ignorar += 1
        elif tag in ("br", "p", "div", "li", "tr", "h1", "h2", "h3"):
            self.partes.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "head"):
            self._ignorar = max(self._ignorar - 1, 0)

    def handle_data(self, dado):
        if not self._ignorar:
            self.partes.append(dado)


def html_para_texto(fonte):
    p = _SoTexto()
    try:
        p.feed(fonte or "")
    except Exception:  # HTML quebrado: cai para remoção bruta de tags
        return html.unescape(re.sub(r"<[^>]+>", " ", fonte or ""))
    return "".join(p.partes)


def limpar_corpo(texto):
    texto = re.sub(r"[ \t]+", " ", texto or "")
    texto = re.sub(r"\n\s*\n\s*\n+", "\n\n", texto).strip()
    return texto[:LIMITE_CORPO]


def autenticado(valores_auth_results):
    """O e-mail passou nas verificações do servidor de origem? Aceita DMARC ok, ou DKIM e SPF ok."""
    texto = " ".join(valores_auth_results).lower()
    return "dmarc=pass" in texto or ("dkim=pass" in texto and "spf=pass" in texto)


def endereco(valor):
    """'Ana <ana@x.com>' → ('ana@x.com', 'Ana')."""
    m = re.search(r"([\w.+'-]+@[\w-]+(?:\.[\w-]+)+)", valor or "")
    nome = re.sub(r"[<>\"]", "", (valor or "").split("<")[0]).strip() if "<" in (valor or "") else ""
    return (m.group(1).lower() if m else ""), nome


# ------------------------------------------------------------------ Gmail

GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"


def _b64(dado):
    return base64.urlsafe_b64decode(dado + "=" * (-len(dado) % 4)).decode("utf-8", "ignore")


def _corpo_gmail(parte):
    """Texto simples preferido; se só houver HTML, converte."""
    mime = parte.get("mimeType", "")
    dado = (parte.get("body") or {}).get("data")
    if mime == "text/plain" and dado:
        return _b64(dado)
    for filha in parte.get("parts") or []:
        t = _corpo_gmail(filha)
        if t:
            return t
    if mime == "text/html" and dado:
        return html_para_texto(_b64(dado))
    return ""


def _msg_gmail(d):
    cab = {h["name"].lower(): h["value"] for h in (d.get("payload") or {}).get("headers", [])}
    autenticacao = [h["value"] for h in (d.get("payload") or {}).get("headers", [])
                    if h["name"].lower() == "authentication-results"]
    de, nome = endereco(cab.get("from", ""))
    return {"id": d["id"], "de": de, "de_nome": nome, "assunto": cab.get("subject", "(sem assunto)"),
            "data": cab.get("date", ""), "autenticado": autenticado(autenticacao),
            "corpo": limpar_corpo(_corpo_gmail(d.get("payload") or {}) or d.get("snippet", "")),
            "rotulos": d.get("labelIds", [])}


def gmail_recentes(conexao, desde, limite=25):
    dias = max((timezone.now() - desde).days + 1, 1)
    q = f"in:inbox -category:promotions -category:social -category:forums newer_than:{dias}d"
    lista = _autorizado(conexao, f"{GMAIL}/messages?" + urllib.parse.urlencode({"q": q, "maxResults": limite}))
    mensagens = []
    for item in lista.get("messages", []):
        m = _msg_gmail(_autorizado(conexao, f"{GMAIL}/messages/{item['id']}?format=full"))
        if "SENT" not in m["rotulos"]:
            mensagens.append(m)
    return mensagens


def gmail_buscar(conexao, texto, limite=10):
    lista = _autorizado(conexao, f"{GMAIL}/messages?" + urllib.parse.urlencode({"q": texto, "maxResults": limite}))
    achados = []
    for item in lista.get("messages", []):
        m = _msg_gmail(_autorizado(conexao, f"{GMAIL}/messages/{item['id']}?format=full"))
        achados.append({k: m[k] for k in ("id", "de", "de_nome", "assunto", "data")} | {"trecho": m["corpo"][:200]})
    return achados


def gmail_ler(conexao, id_):
    m = _msg_gmail(_autorizado(conexao, f"{GMAIL}/messages/{urllib.parse.quote(str(id_), safe='')}?format=full"))
    return {k: m[k] for k in ("id", "de", "de_nome", "assunto", "data", "corpo")}


# ------------------------------------------------------------------ Microsoft Graph (Outlook / webmail)

GRAPH = "https://graph.microsoft.com/v1.0/me"
_TEXTO = {"Prefer": 'outlook.body-content-type="text"'}


def _msg_graph(d):
    de, nome = endereco(((d.get("from") or {}).get("emailAddress") or {}).get("address", ""))
    nome = nome or ((d.get("from") or {}).get("emailAddress") or {}).get("name", "")
    cab = [h.get("value", "") for h in d.get("internetMessageHeaders") or [] if h.get("name", "").lower() == "authentication-results"]
    corpo = (d.get("body") or {}).get("content", "")
    if (d.get("body") or {}).get("contentType", "").lower() == "html":
        corpo = html_para_texto(corpo)
    return {"id": d["id"], "de": de, "de_nome": nome, "assunto": d.get("subject") or "(sem assunto)",
            "data": d.get("receivedDateTime", ""), "autenticado": autenticado(cab), "corpo": limpar_corpo(corpo)}


def graph_recentes(conexao, desde, limite=25):
    iso = desde.astimezone(_tz.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    params = {"$top": limite, "$orderby": "receivedDateTime desc", "$filter": f"receivedDateTime ge {iso}",
              "$select": "id,subject,from,receivedDateTime,body,internetMessageHeaders"}
    d = _autorizado(conexao, f"{GRAPH}/mailFolders/inbox/messages?" + urllib.parse.urlencode(params), cabecalhos=_TEXTO)
    return [_msg_graph(m) for m in d.get("value", [])]


def graph_buscar(conexao, texto, limite=10):
    params = {"$top": limite, "$search": '"' + texto.replace('"', " ") + '"',
              "$select": "id,subject,from,receivedDateTime,bodyPreview"}
    d = _autorizado(conexao, f"{GRAPH}/messages?" + urllib.parse.urlencode(params), cabecalhos=_TEXTO)
    achados = []
    for m in d.get("value", []):
        de, nome = endereco(((m.get("from") or {}).get("emailAddress") or {}).get("address", ""))
        achados.append({"id": m["id"], "de": de, "de_nome": nome, "assunto": m.get("subject") or "(sem assunto)",
                        "data": m.get("receivedDateTime", ""), "trecho": (m.get("bodyPreview") or "")[:200]})
    return achados


def graph_ler(conexao, id_):
    d = _autorizado(conexao, f"{GRAPH}/messages/{urllib.parse.quote(str(id_), safe='')}?"
                    + urllib.parse.urlencode({"$select": "id,subject,from,receivedDateTime,body"}), cabecalhos=_TEXTO)
    m = _msg_graph(d)
    return {k: m[k] for k in ("id", "de", "de_nome", "assunto", "data", "corpo")}


# ------------------------------------------------------------------ interface comum de e-mail

def emails_recentes(conexao, desde, limite=25):
    return (gmail_recentes if conexao.provedor == "google" else graph_recentes)(conexao, desde, limite)


def emails_buscar(conexao, texto, limite=10):
    return (gmail_buscar if conexao.provedor == "google" else graph_buscar)(conexao, texto, limite)


def email_ler(conexao, id_):
    return (gmail_ler if conexao.provedor == "google" else graph_ler)(conexao, id_)


# ------------------------------------------------------------------ Drive (somente Google, somente leitura)

DRIVE = "https://www.googleapis.com/drive/v3/files"
_EXPORTA = {"application/vnd.google-apps.document": "text/plain",
            "application/vnd.google-apps.spreadsheet": "text/csv",
            "application/vnd.google-apps.presentation": "text/plain"}


def drive_buscar(conexao, texto, limite=10):
    if conexao.provedor != "google":
        raise Erro("O Drive só está disponível na conexão do Google.")
    termo = texto.replace("\\", " ").replace("'", " ")
    params = {"q": f"fullText contains '{termo}' and trashed=false", "pageSize": limite,
              "orderBy": "modifiedTime desc", "fields": "files(id,name,mimeType,modifiedTime,webViewLink)"}
    return _autorizado(conexao, f"{DRIVE}?" + urllib.parse.urlencode(params)).get("files", [])


def drive_ler(conexao, id_):
    if conexao.provedor != "google":
        raise Erro("O Drive só está disponível na conexão do Google.")
    ident = urllib.parse.quote(str(id_), safe="")
    meta = _autorizado(conexao, f"{DRIVE}/{ident}?" + urllib.parse.urlencode({"fields": "id,name,mimeType,size"}))
    mime = meta.get("mimeType", "")
    if mime in _EXPORTA:
        url = f"{DRIVE}/{ident}/export?" + urllib.parse.urlencode({"mimeType": _EXPORTA[mime]})
    elif mime.startswith("text/") or mime in ("application/json", "application/xml"):
        if int(meta.get("size", 0) or 0) > 2_000_000:
            raise Erro("Arquivo grande demais para ler.")
        url = f"{DRIVE}/{ident}?alt=media"
    else:
        raise Erro(f"Tipo de arquivo não suportado para leitura ({mime or 'desconhecido'}).")
    texto = _autorizado_texto(conexao, url)
    return {"id": meta["id"], "nome": meta.get("name", ""), "tipo": mime, "conteudo": texto[:LIMITE_ARQUIVO],
            "truncado": len(texto) > LIMITE_ARQUIVO}
