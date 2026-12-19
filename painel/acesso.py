"""Cadeado de sessão das agendas: abrir com a senha, renovar a cada uso, trancar por inatividade.

Ao abrir, a chave de dados da agenda (ver cripto.py) entra na sessão selada pelo servidor; ao trancar ou expirar, sai.
"""
import time

from django.conf import settings

from . import cripto

CHAVE = "agendas_abertas"      # {id: instante do último uso}
CHAVES = "agendas_chaves"      # {id: chave de dados selada}


def _tempo():
    return time.time()


def _limite():
    return getattr(settings, "HUD_TRAVA_MINUTOS", 15) * 60


def abertas(sessao):
    """Ids das agendas abertas e ainda dentro do prazo (limpa as vencidas, com a chave junto)."""
    agora = _tempo()
    mapa = sessao.get(CHAVE, {})
    vivas = {k: v for k, v in mapa.items() if agora - v < _limite()}
    if vivas != mapa:
        sessao[CHAVE] = vivas
        sessao[CHAVES] = {k: v for k, v in sessao.get(CHAVES, {}).items() if k in vivas}
    return {int(k) for k in vivas}


def chaves(sessao):
    """{id_da_agenda: chave} das agendas abertas: é o que o middleware coloca em uso na requisição."""
    vivas = abertas(sessao)
    saida = {}
    for k, token in sessao.get(CHAVES, {}).items():
        dek = cripto.abrir_selo(token) if int(k) in vivas else None
        if dek:
            saida[int(k)] = dek
    return saida


def liberada(sessao, agenda, renovar=True):
    if agenda.pk not in abertas(sessao):
        return False
    if agenda.cifrada and str(agenda.pk) not in sessao.get(CHAVES, {}):
        return False  # sessão anterior à criptografia: pede a senha de novo para obter a chave
    if renovar:
        sessao[CHAVE] = {**sessao.get(CHAVE, {}), str(agenda.pk): _tempo()}
    return True


def liberar(sessao, agenda, dek=None):
    sessao[CHAVE] = {**sessao.get(CHAVE, {}), str(agenda.pk): _tempo()}
    if dek is not None:
        sessao[CHAVES] = {**sessao.get(CHAVES, {}), str(agenda.pk): cripto.selar(dek)}
    sessao.cycle_key()  # novo id de sessão ao mudar o nível de acesso


def trancar(sessao, agenda=None):
    if agenda is None:
        sessao[CHAVE], sessao[CHAVES] = {}, {}
        return
    for nome in (CHAVE, CHAVES):
        mapa = dict(sessao.get(nome, {}))
        mapa.pop(str(agenda.pk), None)
        sessao[nome] = mapa
