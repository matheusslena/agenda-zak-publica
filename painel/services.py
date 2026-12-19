"""Regras de negócio do painel. Views e testes passam por aqui; nada de lógica nas views."""

import hashlib
import re
from datetime import date, datetime, time, timedelta

from dateutil.rrule import rrulestr
from django.db import IntegrityError, transaction
from django.db.models import F
from django.db.models.functions import Coalesce
from django.utils import timezone

from . import cripto
from .models import (Agenda, Aviso, HistoricoStatus, NotaZak, Pendencia, Playbook, RegistroAlteracao, RegraRecorrente, Status,
                     Tarefa)

# Quanto tempo para trás uma regra é "recuperada" se o painel ficou sem ser aberto.
LIMITE_RETROATIVO_DIAS = 60
ABERTAS = (Status.A_FAZER, Status.EM_ANDAMENTO)


class DadoInvalido(ValueError):
    """Entrada que não faz sentido para o painel."""


class TransicaoInvalida(DadoInvalido):
    """Mudança de estado que quebra uma regra do painel."""


def _plural(n, singular, plural):
    return singular if n == 1 else plural


# ---------------------------------------------------------------- agendas

LIMITE_FALHAS = 5
BLOQUEIO_MINUTOS = 5


def garantir_agendas(dono):
    """Toda conta tem as duas agendas; as senhas são definidas no primeiro acesso a cada uma."""
    return {tipo: Agenda.objects.get_or_create(dono=dono, tipo=tipo)[0] for tipo in Agenda.Tipo.values}


def agenda_padrao(dono):
    """Agenda usada quando o código não diz qual (scripts, testes). As telas sempre dizem."""
    return garantir_agendas(dono)[Agenda.Tipo.TRABALHO]


def _agenda_de(dono, agenda):
    agenda = agenda or agenda_padrao(dono)
    if agenda.dono_id != dono.pk:
        raise DadoInvalido("Agenda de outro usuário.")
    return agenda


def tentar_abrir(agenda, senha):
    """Confere a senha com limite de tentativas. Devolve True/False; levanta DadoInvalido se bloqueada."""
    agora = timezone.now()
    if agenda.bloqueada_ate and agenda.bloqueada_ate > agora:
        minutos = max(int((agenda.bloqueada_ate - agora).total_seconds() // 60) + 1, 1)
        raise DadoInvalido(f"Muitas tentativas. Tente de novo em {minutos} min.")
    if agenda.conferir_senha(senha):
        if agenda.falhas or agenda.bloqueada_ate:
            agenda.falhas, agenda.bloqueada_ate = 0, None
            agenda.save(update_fields=["falhas", "bloqueada_ate"])
        return True
    agenda.falhas += 1
    if agenda.falhas >= LIMITE_FALHAS:
        agenda.falhas = 0
        agenda.bloqueada_ate = agora + timedelta(minutes=BLOQUEIO_MINUTOS)
    agenda.save(update_fields=["falhas", "bloqueada_ate"])
    return False


@transaction.atomic
def configurar_senha(agenda, senha):
    """Primeira senha da agenda, ou upgrade de uma agenda antiga ainda em texto claro.

    Gera a chave de dados, cifra tudo o que a agenda já tem e guarda a chave embrulhada pela senha.
    Devolve a chave, para a agenda já ficar aberta na sessão.
    """
    dek = cripto.nova_dek()
    with cripto.usando({agenda.pk: dek}):
        for modelo in (Tarefa, Pendencia, Playbook, RegraRecorrente, HistoricoStatus):
            campos = [*modelo.CAMPOS_TEXTO, *modelo.CAMPOS_JSON]
            for linha in modelo.objects.filter(agenda=agenda):
                linha.save(update_fields=campos)  # lê em texto claro e grava cifrado
    agenda.definir_senha(senha)
    agenda.chave_salt, agenda.chave_embrulhada = cripto.embrulhar(dek, senha)
    agenda.save()
    return dek


def obter_chave(agenda, senha):
    """Chave de dados de uma agenda cuja senha já foi conferida. Agendas antigas são cifradas aqui, na primeira abertura."""
    if not agenda.cifrada:
        return configurar_senha(agenda, senha)
    return cripto.desembrulhar(agenda.chave_salt, agenda.chave_embrulhada, senha)


@transaction.atomic
def trocar_senha(agenda, atual, nova):
    """Reembrulha a mesma chave com a senha nova: nada precisa ser recifrado."""
    dek = obter_chave(agenda, atual)
    agenda.definir_senha(nova)
    agenda.chave_salt, agenda.chave_embrulhada = cripto.embrulhar(dek, nova)
    agenda.save()


def validar_senha_nova(senha):
    if len(senha) < 8:
        raise DadoInvalido("Use pelo menos 8 caracteres.")


def escopo_ia(agenda, liberadas):
    """Agendas que a IA pode ler agora: a aberta e, só se a outra permitir E estiver aberta, a outra.

    `liberadas` são os ids das agendas desbloqueadas na sessão. Sem a ponte ligada, ou com a outra
    agenda trancada, a IA só vê a agenda em que você está.
    """
    visiveis = [agenda]
    for outra in Agenda.objects.filter(dono=agenda.dono).exclude(pk=agenda.pk):
        if outra.memoria_compartilhada and outra.pk in set(liberadas):
            visiveis.append(outra)
    return visiveis


def historico_completo(agendas, desde=None, ate=None, *, ids=None, com_historico=True):
    """Tudo o que a IA pode consultar das agendas dadas, inclusive o que já passou e o que foi mesclado.

    Nada é apagado do banco: tarefas resolvidas, pendências e a trilha de status continuam aqui mesmo
    depois de saírem do painel de hoje. Só devolve texto de trabalho (sem credenciais nem senhas).
    """
    tarefas = (Tarefa.objects.filter(agenda__in=agendas).annotate(fim=Coalesce("data_fim", "data"))
               .select_related("agenda", "playbook", "mesclada_em").prefetch_related("pendencias")
               .order_by("data", "id"))
    if com_historico:
        tarefas = tarefas.prefetch_related("historico")
    if ids is not None:
        tarefas = tarefas.filter(pk__in=ids)
    if desde:
        tarefas = tarefas.filter(fim__gte=desde)  # uma tarefa de período entra se ainda valia em `desde`
    if ate:
        tarefas = tarefas.filter(data__lte=ate)
    return [{
        "id": t.pk,
        "agenda": t.agenda.slug,
        "titulo": t.titulo,
        "descricao": t.descricao,
        "local": t.local,
        "itens": [{"indice": n, "texto": i["texto"], "feito": bool(i.get("feito"))} for n, i in enumerate(t.itens)],
        "data": t.data,
        "data_fim": t.data_fim,
        "hora": t.hora,
        "status": t.status,
        "procedimento": t.playbook.titulo if t.playbook else None,
        "mesclada_em": t.mesclada_em.titulo if t.mesclada_em else None,
        "passos": [{"indice": p["indice"], "texto": p["texto"], "feito": p["feito"]} for p in t.passos_com_estado],
        "pendencias": [{"id": p.pk, "descricao": p.descricao, "responsavel": p.responsavel, "prazo": p.prazo,
                        "resolvida": p.resolvida_em is not None} for p in t.pendencias.all()],
        "historico": ([{"de": h.de, "para": h.para, "quando": h.quando, "motivo": h.motivo}
                       for h in t.historico.all()] if com_historico else []),
    } for t in tarefas]


# ----------------------------------------------------------------- criação

def _ator(usuario, padrao="Zak"):
    return usuario.get_username() if usuario is not None else padrao


def tocar(tarefa):
    """Marca que mexeram na tarefa agora (base do aviso de tarefa parada). `update()` não passa pela cifra de propósito."""
    agora = timezone.now()
    if tarefa.pk:
        Tarefa.objects.filter(pk=tarefa.pk).update(atividade_em=agora)
    tarefa.atividade_em = agora


def registrar_alteracao(tarefa, acao, usuario=None, detalhes=None, *, ator=None):
    """Anota quem fez o quê e quando. Sem `usuario`, o autor é o Zak (ou `ator`, ex.: "rotina")."""
    tocar(tarefa)
    return RegistroAlteracao.objects.create(
        agenda_id=tarefa.agenda_id, tarefa_id=tarefa.pk, titulo=tarefa.titulo, acao=acao,
        ator=(ator or _ator(usuario))[:150], detalhes=detalhes or [],
    )


def _registrar(tarefa, de, para, usuario=None, motivo=""):
    HistoricoStatus.objects.create(tarefa=tarefa, de=de, para=para, usuario=usuario, motivo=motivo)
    if de:  # a criação já tem o próprio registro
        nomes = dict(Status.choices)
        registrar_alteracao(tarefa, RegistroAlteracao.Acao.STATUS, usuario,
                            [{"campo": "status", "de": nomes.get(de, de), "para": nomes.get(para, para)}])


_VERBO_MODAL = re.compile(r"^(?:eu\s+)?(?:preciso|precisamos|tenho que|temos que|tenho de|quero|vou|devo|preciso de|lembrar de|lembrar que)\s+", re.I)
_PONTO_LISTA = re.compile(r"^\s*(?:[-*•–]+|\d+[.)])\s*")
_INFINITIVO = re.compile(r"^[a-zà-ú]{3,}(?:ar|er|ir|or)$", re.I)
_SEPARADORES = re.compile(r"\s*(?:;|,|\.\s+|\.$|\s+e\s+|\s+ou\s+)\s*", re.I)


def dividir_em_topicos(texto):
    """Quebra um texto corrido em tópicos ("preciso comprar sabonete, pilha e lâmpadas" → 3 itens).

    Heurística simples e previsível, sem IA: linhas, `;`, vírgulas, ponto final e "e". Se o primeiro
    pedaço traz um verbo ("comprar sabonete"), os pedaços sem verbo herdam esse verbo. Devolve [] quando
    o texto é uma frase só (nesse caso ele fica apenas como descrição).
    """
    texto = (texto or "").strip()
    if not texto:
        return []
    linhas = [_PONTO_LISTA.sub("", l).strip() for l in texto.splitlines() if l.strip()]
    pedacos = []
    if len(linhas) > 1:
        pedacos = linhas
    else:
        unica = linhas[0]
        if ":" in unica:  # "No mercado: sabonete, pilha" → a lista vem depois dos dois-pontos
            unica = unica.split(":", 1)[1]
        pedacos = [p.strip() for p in _SEPARADORES.split(unica) if p.strip()]
    if len(pedacos) < 2:
        return []
    verbo = None
    limpos = []
    for p in pedacos:
        p = _VERBO_MODAL.sub("", p).strip()
        primeira = p.split(" ", 1)[0] if p else ""
        if _INFINITIVO.match(primeira) and " " in p:
            verbo = verbo or primeira.lower()
            limpos.append(p)
        else:
            limpos.append(f"{verbo} {p}" if verbo and not _INFINITIVO.match(primeira) else p)
    itens, vistos = [], set()
    for p in limpos:
        p = p.strip(" .-")
        if not p or p.lower() in vistos:
            continue
        vistos.add(p.lower())
        itens.append({"texto": p[:160][0].upper() + p[:160][1:], "feito": False})
    return itens if len(itens) >= 2 else []


def criar_tarefa(dono, titulo, data, *, agenda=None, playbook=None, regra=None, hora=None, descricao="", local="",
                 itens=None, usuario=None, motivo="criada manualmente", data_fim=None):
    agenda = regra.agenda if regra else _agenda_de(dono, agenda)
    if playbook and playbook.agenda_id != agenda.pk:
        raise DadoInvalido("O procedimento é de outra agenda.")
    if data_fim and data_fim < data:
        raise DadoInvalido("A data final não pode ser antes da data inicial.")
    tarefa = Tarefa.objects.create(
        dono=dono,
        agenda=agenda,
        titulo=titulo,
        data=data,
        data_fim=data_fim if data_fim and data_fim != data else None,
        hora=hora,
        descricao=descricao,
        local=(local or "").strip()[:200],
        itens=_normalizar_itens(itens) if itens is not None else dividir_em_topicos(descricao),
        playbook=playbook,
        regra=regra,
        passos=playbook.passos_lista if playbook else [],
    )
    _registrar(tarefa, "", Status.A_FAZER, usuario, motivo)
    registrar_alteracao(tarefa, RegistroAlteracao.Acao.CRIOU, usuario,
                        ator=None if usuario is not None else ("rotina" if regra else "Zak"))
    return tarefa


def _chave(titulo):
    return " ".join((titulo or "").lower().split())


def duplicadas(tarefa):
    """Outras tarefas da mesma agenda com o mesmo título (sem diferenciar maiúsculas) e a mesma data."""
    mesma = Tarefa.objects.filter(agenda_id=tarefa.agenda_id, data=tarefa.data, mesclada_em__isnull=True).exclude(pk=tarefa.pk)
    alvo = _chave(tarefa.titulo)
    return [t for t in mesma if _chave(t.titulo) == alvo]


ROTINAS = {
    "diaria": ("FREQ=DAILY", "todos os dias"),
    "uteis": ("FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR", "de segunda a sexta"),
    "semanal": (None, "toda semana"),  # BYDAY depende da data inicial
}
_DIAS_RRULE = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]


def criar_rotina(dono, agenda, titulo, inicio, tipo, *, fim=None, hora=None, local="", descricao="",
                 playbook=None, usuario=None):
    """Cria uma regra recorrente (diária, dias úteis ou semanal) e já gera a primeira ocorrência que cair em `inicio`."""
    if tipo not in ROTINAS:
        raise DadoInvalido("Repetição desconhecida.")
    if fim and fim < inicio:
        raise DadoInvalido("A repetição não pode terminar antes de começar.")
    if playbook and playbook.agenda_id != agenda.pk:
        raise DadoInvalido("O procedimento é de outra agenda.")
    rrule = ROTINAS[tipo][0] or f"FREQ=WEEKLY;BYDAY={_DIAS_RRULE[inicio.weekday()]}"
    regra = RegraRecorrente.objects.create(
        dono=dono, agenda=agenda, titulo=" ".join(titulo.split())[:200], rrule=rrule, inicio=inicio, fim=fim,
        hora=hora, local=(local or "").strip()[:200], descricao=(descricao or "").strip(), playbook=playbook,
    )
    gerar_do_dia(dono, inicio, agenda)
    return regra


def _normalizar_itens(itens):
    saida = []
    for i in itens or []:
        texto = (i.get("texto") if isinstance(i, dict) else str(i)).strip()
        if texto:
            saida.append({"texto": texto[:160], "feito": bool(isinstance(i, dict) and i.get("feito"))})
    return saida[:60]


@transaction.atomic
def alternar_item(tarefa, indice, usuario=None):
    if not 0 <= indice < len(tarefa.itens):
        raise TransicaoInvalida("Esse item não existe mais.")
    tarefa.itens[indice]["feito"] = not tarefa.itens[indice].get("feito")
    tarefa.save(update_fields=["itens"])
    tocar(tarefa)
    if tarefa.itens[indice]["feito"] and tarefa.status == Status.A_FAZER:
        mudar_status(tarefa, Status.EM_ANDAMENTO, usuario, "primeiro item marcado")
    return tarefa


def _log_itens(tarefa, usuario, campo, de, para):
    registrar_alteracao(tarefa, RegistroAlteracao.Acao.CHECKLIST, usuario, [{"campo": campo, "de": de, "para": para}])


def adicionar_item(tarefa, texto, usuario=None):
    texto = " ".join((texto or "").split())
    if not texto:
        raise DadoInvalido("O item está vazio.")
    if len(tarefa.itens) >= 60:
        raise DadoInvalido("Limite de 60 itens por tarefa.")
    tarefa.itens.append({"texto": texto[:160], "feito": False})
    tarefa.save(update_fields=["itens"])
    _log_itens(tarefa, usuario, "item adicionado", "", texto[:160])
    return tarefa


def remover_item(tarefa, indice, usuario=None):
    if not 0 <= indice < len(tarefa.itens):
        raise TransicaoInvalida("Esse item não existe mais.")
    removido = tarefa.itens.pop(indice)
    tarefa.save(update_fields=["itens"])
    _log_itens(tarefa, usuario, "item removido", removido["texto"], "")
    return tarefa


def editar_item(tarefa, indice, texto, usuario=None):
    """Troca o texto de um item do checklist, mantendo se estava marcado."""
    if not 0 <= indice < len(tarefa.itens):
        raise TransicaoInvalida("Esse item não existe mais.")
    texto = " ".join((texto or "").split())[:160]
    if not texto:
        raise DadoInvalido("O item está vazio.")
    antes = tarefa.itens[indice]["texto"]
    if texto == antes:
        return tarefa
    tarefa.itens[indice]["texto"] = texto
    tarefa.save(update_fields=["itens"])
    _log_itens(tarefa, usuario, "item editado", antes, texto)
    return tarefa


_ROTULOS = {"titulo": "título", "data": "data", "data_fim": "até", "hora": "horário", "local": "local",
            "descricao": "descrição"}


def _mostrar(campo, valor):
    if valor in (None, ""):
        return ""
    if campo in ("data", "data_fim"):
        return f"{valor:%d/%m/%Y}"
    if campo == "hora":
        return f"{valor:%H:%M}"
    return str(valor)


def editar_detalhes(tarefa, *, titulo=None, data=None, data_fim=False, hora=False, local=None, descricao=None,
                    usuario=None):
    """Atualiza título, datas, horário, local e descrição e anota o que mudou.

    `False` = não mexer; `None` = limpar (em data_fim e hora). Se a tarefa ainda não tem tópicos, a nova
    descrição é dividida em tópicos.
    """
    antes = {c: getattr(tarefa, c) for c in _ROTULOS}
    campos = []
    if titulo is not None:
        titulo = " ".join(titulo.split())
        if not titulo:
            raise DadoInvalido("O título não pode ficar vazio.")
        tarefa.titulo = titulo[:200]
        campos.append("titulo")
    if data is not None:
        tarefa.data = data
        campos.append("data")
    if data_fim is not False:
        tarefa.data_fim = data_fim
        campos.append("data_fim")
    if tarefa.data_fim and tarefa.data_fim <= tarefa.data:
        if tarefa.data_fim < tarefa.data:
            raise DadoInvalido("A data final não pode ser antes da data inicial.")
        tarefa.data_fim = None  # mesmo dia: é uma tarefa de um dia só
        if "data_fim" not in campos:
            campos.append("data_fim")
    if hora is not False:
        tarefa.hora = hora
        campos.append("hora")
    if local is not None:
        tarefa.local = local.strip()[:200]
        campos.append("local")
    if descricao is not None:
        tarefa.descricao = descricao.strip()
        campos.append("descricao")
        if not tarefa.itens:
            tarefa.itens = dividir_em_topicos(tarefa.descricao)
            campos.append("itens")
    tarefa.save(update_fields=campos)
    mudancas = [{"campo": _ROTULOS[c], "de": _mostrar(c, antes[c]), "para": _mostrar(c, getattr(tarefa, c))}
                for c in _ROTULOS if antes[c] != getattr(tarefa, c)]
    if mudancas:
        registrar_alteracao(tarefa, RegistroAlteracao.Acao.EDITOU, usuario, mudancas)
    return tarefa


def excluir_tarefa(tarefa, usuario=None):
    """Apaga a tarefa (e, em cascata, pendências e histórico). Tarefas que absorveram outras ficam protegidas.

    O registro de alterações guarda quem excluiu, quando, e o título e a data de então.
    """
    if tarefa.fundidas.exists():
        raise DadoInvalido("Essa tarefa tem outras mescladas nela. Separe-as antes de excluir.")
    titulo = tarefa.titulo
    registrar_alteracao(tarefa, RegistroAlteracao.Acao.EXCLUIU, usuario,
                        [{"campo": "data", "de": _mostrar("data", tarefa.data), "para": ""}])
    tarefa.delete()
    return titulo


def _gerar_instancia(regra, dia):
    try:
        with transaction.atomic():
            return criar_tarefa(
                regra.dono,
                regra.titulo,
                dia,
                playbook=regra.playbook,
                regra=regra,
                hora=regra.hora,
                local=regra.local,
                descricao=regra.descricao,
                motivo="gerada pela regra recorrente",
            )
    except IntegrityError:  # outra aba criou no mesmo instante (restrição regra+dia)
        return None


def gerar_do_dia(dono, dia, agenda=None):
    """Cria as instâncias de tarefas recorrentes que ainda não existem até `dia`.

    Geração preguiçosa: roda quando o painel é aberto, sem cron nem Celery. Cada regra guarda
    `ultima_geracao`, então dias em que o painel não foi aberto são recuperados (até o limite)
    e uma tarefa apagada de propósito não ressuscita.
    """
    criadas = []
    agenda = _agenda_de(dono, agenda)
    regras = RegraRecorrente.objects.filter(agenda=agenda, ativa=True, inicio__lte=dia).select_related("playbook")
    for regra in regras:
        if regra.ultima_geracao and regra.ultima_geracao >= dia:
            continue
        desde = max(regra.inicio, dia - timedelta(days=LIMITE_RETROATIVO_DIAS))
        if regra.ultima_geracao:
            desde = max(desde, regra.ultima_geracao + timedelta(days=1))
        limite = min(dia, regra.fim) if regra.fim else dia
        try:
            ocorrencias = rrulestr(regra.rrule, dtstart=datetime.combine(regra.inicio, time.min)).between(
                datetime.combine(desde, time.min), datetime.combine(limite, time.max), inc=True
            )
        except (ValueError, TypeError):
            continue  # regra quebrada (editada fora do admin): ignora em vez de derrubar o painel
        for ocorrencia in ocorrencias:
            tarefa = _gerar_instancia(regra, ocorrencia.date())
            if tarefa:
                criadas.append(tarefa)
        regra.ultima_geracao = dia
        regra.save(update_fields=["ultima_geracao"])
    return criadas


# ------------------------------------------------------------ estados

@transaction.atomic
def mudar_status(tarefa, novo, usuario=None, motivo=""):
    """Aplica uma mudança de status respeitando as regras de pendências.

    - Concluir com pendências abertas não resolve a tarefa: ela vira PARCIAL.
    - PARCIAL só existe enquanto há pendência aberta.
    """
    if novo not in Status.values:
        raise TransicaoInvalida("Status desconhecido.")
    abertas = tarefa.pendencias.filter(resolvida_em__isnull=True).exists()
    if novo == Status.RESOLVIDA and abertas:
        novo = Status.PARCIAL
        motivo = motivo or "concluída com pendências abertas"
    if novo == Status.PARCIAL and not abertas:
        raise TransicaoInvalida("Sem pendências abertas: conclua a tarefa ou registre uma pendência.")
    if novo == tarefa.status:
        return tarefa
    anterior = tarefa.status
    tarefa.status = novo
    tarefa.concluida_em = timezone.now() if novo == Status.RESOLVIDA else None
    tarefa.save(update_fields=["status", "concluida_em"])
    _registrar(tarefa, anterior, novo, usuario, motivo)
    return tarefa


@transaction.atomic
def adicionar_pendencia(tarefa, descricao, responsavel="", prazo=None, usuario=None):
    pendencia = Pendencia.objects.create(tarefa=tarefa, descricao=descricao, responsavel=responsavel, prazo=prazo)
    tocar(tarefa)
    if tarefa.status == Status.RESOLVIDA:
        mudar_status(tarefa, Status.PARCIAL, usuario, "pendência registrada após a conclusão")
    return pendencia


@transaction.atomic
def resolver_pendencia(pendencia, usuario=None):
    if pendencia.resolvida_em is None:
        pendencia.resolvida_em = timezone.now()
        pendencia.save(update_fields=["resolvida_em"])
    tarefa = pendencia.tarefa
    tocar(tarefa)
    if tarefa.status == Status.PARCIAL and not tarefa.pendencias.filter(resolvida_em__isnull=True).exists():
        mudar_status(tarefa, Status.RESOLVIDA, usuario, "última pendência resolvida")
    return tarefa


@transaction.atomic
def alternar_passo(tarefa, indice, usuario=None):
    if not 0 <= indice < len(tarefa.passos):
        raise TransicaoInvalida("Esse passo não existe mais.")
    feitos = set(tarefa.passos_feitos)
    feitos.symmetric_difference_update({indice})
    tarefa.passos_feitos = sorted(feitos)
    tarefa.save(update_fields=["passos_feitos"])
    tocar(tarefa)
    if indice in feitos and tarefa.status == Status.A_FAZER:
        mudar_status(tarefa, Status.EM_ANDAMENTO, usuario, "primeiro passo marcado")
    return tarefa


# ------------------------------------------------------------- leitura

def painel_do_dia(dono, dia, agenda=None):
    """Quatro blocos disjuntos: atrasadas, hoje, com pendências e resolvidas hoje.

    Para um dia que não é hoje, mostra só o que está marcado para aquela data (sem "atrasadas" de
    outros dias): ver amanhã não mistura o que está pendente hoje.
    """
    agenda = _agenda_de(dono, agenda)
    base = (Tarefa.objects.filter(agenda=agenda, mesclada_em__isnull=True)
            .annotate(fim=Coalesce("data_fim", "data"))
            .select_related("playbook").prefetch_related("pendencias", "fundidas"))
    abertas = base.filter(status__in=ABERTAS)
    ordem = (F("hora").asc(nulls_last=True), "id")
    hoje = timezone.localdate()
    if dia != hoje:
        do_dia = list(base.filter(data__lte=dia, fim__gte=dia).order_by(*ordem))
        em_aberto = [t for t in do_dia if t.status in ABERTAS]
        return {
            "atrasadas": em_aberto if dia < hoje else [],
            "para_hoje": em_aberto if dia > hoje else [],
            "parciais": [t for t in do_dia if t.status == Status.PARCIAL],
            "resolvidas": [t for t in do_dia if t.status == Status.RESOLVIDA],
        }
    return {
        "atrasadas": list(abertas.filter(fim__lt=dia).order_by("data", *ordem)),
        "para_hoje": list(abertas.filter(data__lte=dia, fim__gte=dia).order_by(*ordem)),
        "parciais": list(base.filter(status=Status.PARCIAL).order_by("data", "id")),
        "resolvidas": list(base.filter(status=Status.RESOLVIDA, concluida_em__date=dia).order_by("-concluida_em")),
    }


SEGMENTOS = [
    ("resolvidas", "Resolvidas"),
    ("em_andamento", "Em andamento"),
    ("parciais", "Com pendências"),
    ("atrasadas", "Atrasadas"),
    ("a_fazer", "A fazer"),
]


def resumo(blocos):
    """Números e geometria do anel (circunferência normalizada em 100 via pathLength)."""
    contagens = {
        "resolvidas": len(blocos["resolvidas"]),
        "em_andamento": sum(1 for t in blocos["para_hoje"] if t.status == Status.EM_ANDAMENTO),
        "parciais": len(blocos["parciais"]),
        "atrasadas": len(blocos["atrasadas"]),
        "a_fazer": sum(1 for t in blocos["para_hoje"] if t.status == Status.A_FAZER),
    }
    total = sum(contagens.values())
    folga = 1.2 if sum(1 for n in contagens.values() if n) > 1 else 0
    segmentos, inicio = [], 0.0
    for chave, rotulo in SEGMENTOS:
        n = contagens[chave]
        pct = n / total * 100 if total else 0
        comprimento = max(pct - folga, 0.01) if n else 0
        segmentos.append({
            "chave": chave,
            "rotulo": rotulo,
            "n": n,
            "dash": f"{comprimento:.2f} {100 - comprimento:.2f}",
            "offset": f"{-inicio:.2f}",
        })
        inicio += pct
    percentual = round(contagens["resolvidas"] / total * 100) if total else 0
    return {"total": total, "percentual": percentual, "segmentos": segmentos}


def _rotulo_prazo(dias):
    if dias < 0:
        n = -dias
        return f"venceu há {n} {_plural(n, 'dia', 'dias')}"
    if dias == 0:
        return "vence hoje"
    if dias == 1:
        return "vence amanhã"
    return f"vence em {dias} dias"


def proximos_prazos(blocos, dia, limite=6):
    itens = []
    for lista in (blocos["atrasadas"], blocos["para_hoje"], blocos["parciais"]):
        for tarefa in lista:
            for pendencia in tarefa.pendencias_abertas:
                if pendencia.prazo:
                    dias = (pendencia.prazo - dia).days
                    itens.append({
                        "pendencia": pendencia,
                        "tarefa": tarefa,
                        "rotulo": _rotulo_prazo(dias),
                        "vencida": dias < 0,
                    })
    itens.sort(key=lambda i: i["pendencia"].prazo)
    return itens[:limite]


def dicas_locais(tarefa, dia):
    """Dicas determinísticas, calculadas do estado e do histórico da tarefa (sem IA)."""
    dicas = []
    atraso = (dia - tarefa.prazo_data).days
    if tarefa.status in ABERTAS and atraso > 0:
        dicas.append(("alerta", f"Atrasada há {atraso} {_plural(atraso, 'dia', 'dias')}. "
                                "Comece por ela antes das tarefas de hoje."))
    proximo = tarefa.proximo_passo
    if proximo and tarefa.status != Status.RESOLVIDA:
        dicas.append(("passo", f"Próximo passo: {proximo['texto']}"))
    vencidas = [p for p in tarefa.pendencias_abertas if p.prazo and p.prazo < dia]
    if vencidas:
        quem = sorted({p.responsavel for p in vencidas if p.responsavel})
        cobrar = f" Cobre: {', '.join(quem)}." if quem else ""
        dicas.append(("pendencia", f"{len(vencidas)} {_plural(len(vencidas), 'pendência vencida', 'pendências vencidas')}."
                                   f"{cobrar}"))
    if tarefa.regra_id:
        vezes = (HistoricoStatus.objects
                 .filter(tarefa__regra_id=tarefa.regra_id, para=Status.PARCIAL)
                 .values("tarefa_id").distinct().count())
        if vezes >= 2:
            dicas.append(("pendencia", f"Essa rotina já terminou com pendências {vezes} vezes. "
                                       "Vale definir o responsável de cada pendência assim que ela aparecer."))
    if tarefa.playbook:
        dicas.extend(("dica", texto) for texto in tarefa.playbook.dicas_lista)
    return [{"tipo": tipo, "texto": texto} for tipo, texto in dicas]


# ------------------------------------------------------------- mesclar

def _coerente(tarefa):
    """Aplica a regra do painel: PARCIAL só com pendência aberta; RESOLVIDA não convive com pendência aberta."""
    abertas = tarefa.pendencias.filter(resolvida_em__isnull=True).exists()
    if tarefa.status == Status.PARCIAL and not abertas:
        tarefa.status = Status.RESOLVIDA
        tarefa.concluida_em = tarefa.concluida_em or timezone.now()
    elif tarefa.status == Status.RESOLVIDA and abertas:
        tarefa.status = Status.PARCIAL
        tarefa.concluida_em = None


def _iso(valor):
    return valor.isoformat() if valor else None


@transaction.atomic
def mesclar(origem, destino, usuario=None):
    """Junta `origem` em `destino`, de forma reversível (ver `separar`).

    O destino sobrevive e passa a mostrar a origem como "fundida". A origem some do painel mas
    continua no banco com o necessário para voltar ao que era.

    - Pendências da origem passam para o destino; passos que o destino não tem são acrescentados
      e o que estava feito em qualquer um dos dois continua feito.
    - Fica a data mais antiga (a mais urgente), o primeiro horário e o primeiro procedimento definidos.
    - O status é recalculado pelas mesmas regras do painel (PARCIAL só com pendência aberta).
    """
    if origem.pk == destino.pk:
        raise DadoInvalido("Escolha duas tarefas diferentes.")
    if origem.dono_id != destino.dono_id or origem.agenda_id != destino.agenda_id:
        raise DadoInvalido("Só é possível mesclar tarefas da mesma agenda.")
    if destino.mesclada_em_id:
        raise DadoInvalido("A tarefa de destino já foi mesclada em outra.")
    if origem.mesclada_em_id:
        raise DadoInvalido("Essa tarefa já está mesclada; separe-a antes.")

    passos = list(destino.passos)
    feitos = set(destino.passos_feitos)
    novos, herdados = [], []
    for i, texto in enumerate(origem.passos):
        if texto in passos:
            alvo = passos.index(texto)
        else:
            passos.append(texto)
            novos.append(texto)
            alvo = len(passos) - 1
        if i in origem.passos_feitos and alvo not in feitos:
            feitos.add(alvo)
            if texto not in novos:
                herdados.append(texto)

    antes = {"status": destino.status, "data": _iso(destino.data), "hora": _iso(destino.hora),
             "playbook": destino.playbook_id, "descricao": destino.descricao}
    bloco = "\n".join(x for x in (f"Mesclada de: {origem.titulo}", origem.descricao) if x)

    destino.passos = passos
    destino.passos_feitos = sorted(feitos)
    destino.descricao = "\n\n".join(x for x in (destino.descricao, bloco) if x)
    destino.data = min(destino.data, origem.data)
    destino.hora = destino.hora or origem.hora
    destino.playbook = destino.playbook or origem.playbook

    # Pendências que já vieram de outra tarefa mantêm a origem original (para voltar a ela).
    origem.pendencias.filter(origem__isnull=True).update(tarefa=destino, origem=origem)
    origem.pendencias.exclude(origem__isnull=True).update(tarefa=destino)
    abertas = destino.pendencias.filter(resolvida_em__isnull=True).exists()
    estados = {origem.status, destino.status}
    if estados == {Status.RESOLVIDA}:
        novo_status = Status.PARCIAL if abertas else Status.RESOLVIDA
    elif abertas and Status.PARCIAL in estados:
        novo_status = Status.PARCIAL
    elif estados & {Status.EM_ANDAMENTO, Status.PARCIAL} or feitos:
        novo_status = Status.EM_ANDAMENTO
    else:
        novo_status = Status.A_FAZER
    anterior = destino.status
    destino.status = novo_status
    destino.concluida_em = (destino.concluida_em or timezone.now()) if novo_status == Status.RESOLVIDA else None
    destino.save()
    _registrar(destino, anterior, novo_status, usuario, f"mescla com “{origem.titulo}”"[:160])

    # Tarefas que já estavam fundidas na origem passam a ficar fundidas no destino.
    filhas = list(origem.fundidas.values_list("pk", flat=True))
    Tarefa.objects.filter(pk__in=filhas).update(mesclada_em=destino)
    origem.mesclada_em = destino
    origem.mescla_info = {
        "antes": antes,
        "depois": {"status": novo_status, "data": _iso(destino.data), "hora": _iso(destino.hora),
                   "playbook": destino.playbook_id},
        "bloco": bloco,
        "passos_novos": novos,
        "feitos_herdados": herdados,
        "filhas": filhas,
    }
    origem.save(update_fields=["mesclada_em", "mescla_info"])
    return destino


@transaction.atomic
def separar(fundida, usuario=None, x=None, y=None):
    """Desfaz a mescla: a tarefa volta ao painel, com suas pendências, e o destino ao que era.

    Só desfaz o que a mescla fez e que ainda está como ela deixou (data, horário, procedimento e status
    que o usuário mexeu depois não são sobrescritos). Sem `x`/`y`, o cartão volta onde estava.
    """
    destino = fundida.mesclada_em
    if destino is None:
        raise DadoInvalido("Essa tarefa não está mesclada.")
    info = fundida.mescla_info or {}
    antes, depois = info.get("antes", {}), info.get("depois", {})

    passos, feitos = list(destino.passos), set(destino.passos_feitos)
    for texto in info.get("passos_novos", []):
        if texto in passos:
            idx = len(passos) - 1 - passos[::-1].index(texto)
            passos.pop(idx)
            feitos = {f if f < idx else f - 1 for f in feitos if f != idx}
    for texto in info.get("feitos_herdados", []):
        if texto in passos:
            feitos.discard(passos.index(texto))
    destino.passos, destino.passos_feitos = passos, sorted(feitos)

    bloco = info.get("bloco", "")
    if bloco and bloco in destino.descricao:
        resto = destino.descricao.replace("\n\n" + bloco, "", 1).replace(bloco, "", 1)
        destino.descricao = resto.strip("\n")
    if _iso(destino.data) == depois.get("data") and antes.get("data"):
        destino.data = date.fromisoformat(antes["data"])
    if _iso(destino.hora) == depois.get("hora"):
        destino.hora = time.fromisoformat(antes["hora"]) if antes.get("hora") else None
    if destino.playbook_id == depois.get("playbook"):
        destino.playbook_id = antes.get("playbook")

    destino.pendencias.filter(origem=fundida).update(tarefa=fundida, origem=None)
    if destino.status == depois.get("status") and antes.get("status"):
        anterior = destino.status
        destino.status = antes["status"]
        destino.concluida_em = destino.concluida_em if destino.status == Status.RESOLVIDA else None
        if anterior != destino.status:
            _registrar(destino, anterior, destino.status, usuario, f"“{fundida.titulo}” separada")
    _coerente(destino)
    destino.save()

    Tarefa.objects.filter(pk__in=info.get("filhas", []), mesclada_em=destino).update(mesclada_em=fundida)
    fundida.mesclada_em = None
    fundida.mescla_info = {}
    if x is not None and y is not None:
        fundida.pos_x, fundida.pos_y = _coordenada(x), _coordenada(y)
    _coerente(fundida)
    fundida.save()
    return fundida


# ------------------------------------------------------------------ mesa

# A mesa é um "cérebro": o resumo do dia é o núcleo, no centro, e cada tarefa é um neurônio ao redor.
# Posições são o centro do cartão relativo ao centro do núcleo, então a disposição não depende da
# largura da tela. Passado à esquerda (atrasadas), presente à direita (hoje), o que pede atenção
# em cima (com pendências) e o que já terminou afundando para baixo (resolvidas).
CARTAO_W = 272
CARTAO_H = 184
PASSO_Y = 200
RAIO_NUCLEO = 110
DISTANCIA_LATERAL = 440
COLUNA_X = 300
DISTANCIA_VERTICAL = 290
POR_COLUNA = 4
NUCLEO_Y_MIN = 440
ALTURA_MIN = 560
LARGURA_MIN = 1200
LIMITE_COORD = 6000
RESPONSAVEIS_GENERICOS = {"eu", "eu mesmo", "eu mesma"}

SETORES = (
    ("atrasadas", "Atrasadas", "oeste"),
    ("para_hoje", "Para hoje", "leste"),
    ("parciais", "Com pendências", "norte"),
    ("resolvidas", "Resolvidas hoje", "sul"),
)
ROTULOS = {"oeste": (-190, 0), "leste": (190, 0), "norte": (0, -140), "sul": (0, 140)}


def _posicao_padrao(direcao, indice, total):
    if direcao in ("leste", "oeste"):
        coluna, linha = divmod(indice, POR_COLUNA)
        na_coluna = min(POR_COLUNA, total - coluna * POR_COLUNA)
        sinal = 1 if direcao == "leste" else -1
        return (sinal * (DISTANCIA_LATERAL + coluna * COLUNA_X),
                round((linha - (na_coluna - 1) / 2) * PASSO_Y))
    linha, lado = divmod(indice, 2)
    na_linha = min(2, total - linha * 2)
    sinal = -1 if direcao == "norte" else 1
    x = 0 if na_linha == 1 else (-150 if lado == 0 else 150)
    return x, sinal * (DISTANCIA_VERTICAL + linha * PASSO_Y)


def montar_ligacoes(tarefas):
    """Sinapses entre tarefas relacionadas, em cadeia (A-B, B-C) para não poluir a tela.

    - mesmo procedimento (playbook);
    - aguardam o mesmo responsável em alguma pendência aberta ("eu" não conta).
    """
    pares, usados = [], set()

    def adicionar(grupo, tipo, rotulo):
        grupo = sorted(grupo, key=lambda t: t.pk)
        for a, b in zip(grupo, grupo[1:]):
            if (a.pk, b.pk) in usados:
                continue
            usados.add((a.pk, b.pk))
            pares.append({"a": a.pk, "b": b.pk, "tipo": tipo, "rotulo": rotulo})

    por_playbook = {}
    for tarefa in tarefas:
        if tarefa.playbook_id:
            por_playbook.setdefault(tarefa.playbook_id, []).append(tarefa)
    for grupo in por_playbook.values():
        if len(grupo) > 1:
            adicionar(grupo, "procedimento", f"Mesmo procedimento: {grupo[0].playbook.titulo}")

    por_responsavel, nomes = {}, {}
    for tarefa in tarefas:
        for pendencia in tarefa.pendencias_abertas:
            nome = pendencia.responsavel.strip()
            chave = nome.casefold()
            if not chave or chave in RESPONSAVEIS_GENERICOS:
                continue
            nomes.setdefault(chave, nome)
            grupo = por_responsavel.setdefault(chave, [])
            if tarefa not in grupo:
                grupo.append(tarefa)
    for chave, grupo in por_responsavel.items():
        if len(grupo) > 1:
            adicionar(grupo, "responsavel", f"Aguardam o mesmo responsável: {nomes[chave]}")
    return pares


def montar_mesa(blocos):
    """Dá a cada tarefa uma posição (a salva ou a padrão do setor) e calcula as medidas da mesa.

    A posição é só espacial: mover um cartão não muda o status da tarefa.
    """
    setores, todas = [], []
    for chave, titulo, direcao in SETORES:
        if chave == "resolvidas":   # concluída sai do painel: vive em "Realizadas" (e ainda conta no anel)
            continue
        lista = blocos[chave]
        for indice, tarefa in enumerate(lista):
            if tarefa.pos_x is not None and tarefa.pos_y is not None:
                tarefa.x, tarefa.y = tarefa.pos_x, tarefa.pos_y
            else:
                tarefa.x, tarefa.y = _posicao_padrao(direcao, indice, len(lista))
            todas.append(tarefa)
        lx, ly = ROTULOS[direcao]
        setores.append({"chave": chave, "titulo": titulo, "n": len(lista), "tarefas": lista, "lx": lx, "ly": ly})

    acima = max([RAIO_NUCLEO] + [CARTAO_H / 2 - t.y for t in todas])
    abaixo = max([RAIO_NUCLEO] + [t.y + CARTAO_H / 2 for t in todas])
    lateral = max([RAIO_NUCLEO] + [abs(t.x) + CARTAO_W / 2 for t in todas])
    nucleo_y = max(NUCLEO_Y_MIN, round(acima) + 50)
    for tarefa in todas:
        tarefa.esq = tarefa.x - CARTAO_W // 2
        tarefa.rel = tarefa.y - CARTAO_H // 2
        tarefa.topo = nucleo_y + tarefa.rel
    for setor in setores:
        setor["topo"] = nucleo_y + setor["ly"]
    return {
        "setores": setores,
        "todas": todas,
        "ligacoes": montar_ligacoes(todas),
        "nucleo_y": nucleo_y,
        "altura": max(round(nucleo_y + abaixo) + 80, ALTURA_MIN),
        "largura": max(round(lateral * 2) + 80, LARGURA_MIN),
    }


def _coordenada(valor):
    try:
        numero = int(round(float(valor)))
    except (TypeError, ValueError, OverflowError):
        raise DadoInvalido("Posição inválida.") from None
    return min(max(numero, -LIMITE_COORD), LIMITE_COORD)


def posicionar(tarefa, x, y):
    tarefa.pos_x, tarefa.pos_y = _coordenada(x), _coordenada(y)
    tarefa.save(update_fields=["pos_x", "pos_y"])
    return tarefa


def reorganizar(dono, agenda=None):
    """Devolve todos os cartões da agenda às posições padrão dos setores."""
    return Tarefa.objects.filter(agenda=_agenda_de(dono, agenda)).update(pos_x=None, pos_y=None)


# ----------------------------------------------------------------- memória do Zak

def instrucoes_zak(agenda):
    n = NotaZak.objects.filter(agenda=agenda, tipo=NotaZak.Tipo.INSTRUCOES).first()
    return n.texto if n else ""


def salvar_instrucoes(agenda, texto):
    texto = (texto or "").strip()
    if len(texto) > NotaZak.MAX_INSTRUCOES:
        raise DadoInvalido(f"As instruções passam de {NotaZak.MAX_INSTRUCOES} caracteres.")
    n = NotaZak.objects.filter(agenda=agenda, tipo=NotaZak.Tipo.INSTRUCOES).first()
    if not texto:
        if n:
            n.delete()
        return
    if n:
        n.texto = texto
        n.save()
    else:
        NotaZak.objects.create(agenda=agenda, tipo=NotaZak.Tipo.INSTRUCOES, texto=texto)


def notas_zak(agenda):
    return list(NotaZak.objects.filter(agenda=agenda, tipo=NotaZak.Tipo.NOTA))


def adicionar_nota(agenda, texto, origem="voce"):
    texto = " ".join((texto or "").split())
    if not texto:
        raise DadoInvalido("A nota está vazia.")
    if len(texto) > NotaZak.MAX_NOTA:
        raise DadoInvalido(f"Notas têm no máximo {NotaZak.MAX_NOTA} caracteres.")
    existentes = notas_zak(agenda)
    if len(existentes) >= NotaZak.MAX_NOTAS:
        raise DadoInvalido(f"Limite de {NotaZak.MAX_NOTAS} notas: apague alguma em Ajustes.")
    if any(n.texto.lower() == texto.lower() for n in existentes):
        raise DadoInvalido("Essa nota já existe.")
    return NotaZak.objects.create(agenda=agenda, tipo=NotaZak.Tipo.NOTA, texto=texto, origem=origem)


LIMITE_PERIODO_DIAS = 62


def tarefas_do_periodo(dono, agenda, de, ate):
    """Agenda de um intervalo, dia a dia. Tarefas de período aparecem em cada dia que cobrem.

    As rotinas são geradas até `ate` para a consulta já mostrar as ocorrências futuras.
    """
    if ate < de:
        raise DadoInvalido("A data final não pode ser antes da inicial.")
    if (ate - de).days + 1 > LIMITE_PERIODO_DIAS:
        raise DadoInvalido(f"Escolha no máximo {LIMITE_PERIODO_DIAS} dias de uma vez.")
    agenda = _agenda_de(dono, agenda)
    gerar_do_dia(dono, ate, agenda)
    tarefas = list(Tarefa.objects.filter(agenda=agenda, mesclada_em__isnull=True)
                   .annotate(fim=Coalesce("data_fim", "data")).filter(data__lte=ate, fim__gte=de)
                   .select_related("playbook").prefetch_related("pendencias")
                   .order_by(F("hora").asc(nulls_last=True), "id"))
    dias, dia = [], de
    while dia <= ate:
        dias.append({"data": dia, "tarefas": [t for t in tarefas if t.data <= dia <= t.fim]})
        dia += timedelta(days=1)
    nomes = dict(Status.choices)
    contagem = {}
    for t in tarefas:
        contagem[t.status] = contagem.get(t.status, 0) + 1
    return {
        "dias": dias,
        "total": len(tarefas),
        "contagem": [{"chave": k, "rotulo": nomes[k], "n": contagem[k]} for k in nomes if k in contagem],
        "vencidas": sum(1 for t in tarefas if t.venceu),
    }


def registros(agenda, *, tarefa_id=None, limite=300):
    """Registro de alterações da agenda, do mais recente para o mais antigo."""
    consulta = RegistroAlteracao.objects.filter(agenda=agenda)
    if tarefa_id:
        consulta = consulta.filter(tarefa_id=tarefa_id)
    return list(consulta[:limite])


# ------------------------------------------------------------------ avisos do Zak

HORARIO_AVISOS = (7, 22)   # fora disso só avisos de prazo (os outros esperam amanhã)
LIMITE_JUNTOS = 3          # mais que isso do mesmo tipo vira um aviso só
JANELA_VENCEU_H = 6        # depois do horário, só avisa que venceu durante estas horas


def _aviso(tipo, chave, titulo, corpo, tarefa):
    return {"tipo": tipo, "chave": chave, "titulo": titulo, "corpo": corpo, "tarefa": tarefa.pk if tarefa else None,
            "data": (tarefa.data if tarefa else timezone.localdate()).isoformat()}


def _falta_pouco(t):
    """O único detalhe que falta para fechar a tarefa, ou None. Tópicos, passos do procedimento ou pendências."""
    if len(t.itens) >= 2 and t.itens_feitos == len(t.itens) - 1:
        return next(i["texto"] for i in t.itens if not i.get("feito"))
    if len(t.passos) >= 2 and len(set(t.passos_feitos) & set(range(len(t.passos)))) == len(t.passos) - 1 and t.proximo_passo:
        return t.proximo_passo["texto"]
    abertas = t.pendencias_abertas
    if t.status == Status.PARCIAL and len(abertas) == 1:
        return abertas[0].descricao
    return None


def _juntar(tipo, itens, hoje, titulo, verbo):
    """Poucos avisos do mesmo tipo saem separados; muitos viram um só (para não encher a tela)."""
    if len(itens) <= LIMITE_JUNTOS:
        return [i[0] for i in itens]
    nomes = ", ".join(f"“{i[1].titulo}”" for i in itens[:LIMITE_JUNTOS])
    return [_aviso(tipo, f"{tipo}-grupo:{hoje}", titulo.format(n=len(itens)),
                   f"{nomes} e mais {len(itens) - LIMITE_JUNTOS} {verbo}", None)]


def avisos_pendentes(agenda, agora=None, *, marcar=True):
    """Avisos que o Zak deve mostrar agora, sem repetir o que já foi entregue. Só regras, sem chamar a IA.

    - prazo: falta pouco para o horário de vencimento (ou venceu há pouco); sem horário, avisa à tarde no dia.
    - falta só um detalhe: um tópico, passo ou pendência para fechar.
    - atrasada: passou de dia (no máximo uma vez por dia).
    - parada: sem andamento há `avisos_parada_dias` dias (no máximo uma vez por dia).
    Cada tarefa gera no máximo um aviso por consulta (prioridade nessa ordem). Fora do horário de silêncio
    só saem os de prazo. Precisa da agenda aberta: os títulos são cifrados com a senha dela.
    """
    if not agenda.avisos_ativos:
        return []
    agora = timezone.localtime(agora or timezone.now())
    hoje = agora.date()
    dia = HORARIO_AVISOS[0] <= agora.hour < HORARIO_AVISOS[1]
    ja = set(Aviso.objects.filter(agenda=agenda).values_list("chave", flat=True))
    tarefas = (Tarefa.objects.filter(agenda=agenda, mesclada_em__isnull=True, data__lte=hoje + timedelta(days=1),
                                     status__in=ABERTAS + (Status.PARCIAL,)).prefetch_related("pendencias"))
    prazo, hoje_todo, falta, atrasadas, paradas = [], [], [], [], []
    for t in tarefas:
        local = f" ({t.local})" if t.local else ""
        achou = None
        # 1) prazo
        fim = t.prazo_data
        if t.hora:
            due = timezone.make_aware(datetime.combine(fim, t.hora), agora.tzinfo)
            falta_min = (due - agora).total_seconds() / 60
            if 0 < falta_min <= agenda.avisos_antecedencia_min:
                n = max(round(falta_min), 1)
                achou = _aviso("prazo", f"prazo:{t.pk}:{due:%Y%m%d%H%M}", f"Zak · vence em {n} min",
                               f"“{t.titulo}” vence às {t.hora:%H:%M}{local}.", t)
            elif -JANELA_VENCEU_H * 60 <= falta_min <= 0:
                achou = _aviso("prazo", f"venceu:{t.pk}:{due:%Y%m%d%H%M}", "Zak · o prazo passou",
                               f"“{t.titulo}” venceu às {t.hora:%H:%M} e ainda está aberta.", t)
        elif fim == hoje and agora.hour >= 14 and dia:
            achou = _aviso("prazo", f"hoje:{t.pk}:{hoje}", "Zak · vence hoje",
                           f"“{t.titulo}” vence hoje{local} e ainda está aberta.", t)
        if achou and achou["chave"] not in ja:
            (hoje_todo if achou["chave"].startswith("hoje:") else prazo).append((achou, t))
            continue
        if not dia:
            continue
        # 2) falta só um detalhe
        resta = _falta_pouco(t)
        if resta:
            h = hashlib.md5(resta.encode()).hexdigest()[:8]
            a = _aviso("falta", f"falta:{t.pk}:{h}", "Zak · falta só um detalhe", f"“{t.titulo}”: falta só “{resta}”.", t)
            if a["chave"] not in ja:
                falta.append((a, t))
                continue
        # 3) atrasada
        if fim < hoje:
            dias = (hoje - fim).days
            a = _aviso("atrasada", f"atrasada:{t.pk}:{hoje}", "Zak · tarefa atrasada",
                       f"“{t.titulo}” está atrasada há {dias} {_plural(dias, 'dia', 'dias')}.", t)
            if a["chave"] not in ja:
                atrasadas.append((a, t))
                continue
        # 4) parada
        ultima = timezone.localtime(t.atividade_em or t.criada_em)
        parado = (agora - ultima).days
        if t.data <= hoje and parado >= agenda.avisos_parada_dias:
            a = _aviso("parada", f"parada:{t.pk}:{hoje}", "Zak · tarefa parada",
                       f"“{t.titulo}” está sem andamento há {parado} {_plural(parado, 'dia', 'dias')}.", t)
            if a["chave"] not in ja:
                paradas.append((a, t))
    todos = prazo + hoje_todo + falta + atrasadas + paradas
    saida = (
        [i[0] for i in prazo]
        + _juntar("prazo", hoje_todo, hoje, "Zak · {n} tarefas vencem hoje", "que vencem hoje.")
        + [i[0] for i in falta]
        + _juntar("atrasada", atrasadas, hoje, "Zak · {n} tarefas atrasadas", "atrasadas.")
        + _juntar("parada", paradas, hoje, "Zak · {n} tarefas paradas", "paradas.")
    )
    if marcar and todos:
        Aviso.objects.bulk_create([Aviso(agenda=agenda, chave=i[0]["chave"]) for i in todos], ignore_conflicts=True)
        Aviso.objects.filter(agenda=agenda, criado_em__lt=agora - timedelta(days=45)).delete()
    return saida


def proximos_dias(dono, agenda, hoje, dias=7, por_dia=3):
    """Tarefas em aberto marcadas para depois de hoje, agrupadas por data (para a lista "Próximos dias")."""
    agenda = _agenda_de(dono, agenda)
    futuras = (Tarefa.objects.filter(agenda=agenda, mesclada_em__isnull=True, status__in=ABERTAS + (Status.PARCIAL,),
                                     data__gt=hoje).order_by("data", F("hora").asc(nulls_last=True), "id"))
    grupos = []
    for t in futuras:
        if not grupos or grupos[-1]["data"] != t.data:
            if len(grupos) >= dias:
                break
            grupos.append({"data": t.data, "titulos": [], "total": 0})
        grupos[-1]["total"] += 1
        if len(grupos[-1]["titulos"]) < por_dia:
            grupos[-1]["titulos"].append(t.titulo)
    for g in grupos:
        g["extra"] = g["total"] - len(g["titulos"])
    return grupos


# ------------------------------------------------------------------ realizadas (histórico de concluídas)

def realizadas(agenda, de, ate, busca=""):
    """Tarefas concluídas entre duas datas (pelo dia da conclusão), agrupadas por dia, a mais recente primeiro.

    Quem concluiu vem do registro de alterações. A busca roda em Python (os textos são cifrados no banco).
    """
    if ate < de:
        raise DadoInvalido("A data final é anterior à inicial.")
    tarefas = list(Tarefa.objects.filter(agenda=agenda, status=Status.RESOLVIDA, mesclada_em__isnull=True,
                                         concluida_em__date__gte=de, concluida_em__date__lte=ate)
                   .select_related("playbook").prefetch_related("pendencias").order_by("-concluida_em"))
    termo = (busca or "").strip().lower()
    if termo:
        tarefas = [t for t in tarefas if termo in " ".join(
            [t.titulo, t.local or "", t.descricao or "", *[i.get("texto", "") for i in t.itens]]).lower()]
    quem = {}
    for r in RegistroAlteracao.objects.filter(agenda=agenda, acao=RegistroAlteracao.Acao.STATUS,
                                              tarefa_id__in=[t.pk for t in tarefas]):   # mais recente primeiro
        if any((m.get("para") == "Resolvida") for m in (r.detalhes or [])):
            quem.setdefault(r.tarefa_id, r.ator)
    grupos, atual = [], None
    for t in tarefas:
        t.concluida_por = quem.get(t.pk, "")
        t.concluida_local = timezone.localtime(t.concluida_em)
        dia = t.concluida_local.date()
        if atual is None or atual["dia"] != dia:
            atual = {"dia": dia, "tarefas": []}
            grupos.append(atual)
        atual["tarefas"].append(t)
    return {"grupos": grupos, "total": len(tarefas)}
