"""Criptografia dos textos de cada agenda.

Desenho (envelope):
- Cada agenda tem uma chave de dados (DEK, Fernet/AES + HMAC) aleatória. Os textos vão para o banco cifrados com ela.
- A DEK fica guardada "embrulhada" por uma chave derivada da SENHA da agenda (scrypt). Trocar a senha só reembrulha a DEK.
- Com a agenda aberta, a DEK vive na sessão selada com uma chave do servidor (HUD_SECRET_KEY): o banco sozinho
  (arquivo de backup, vazamento do SQL) não tem como abrir nada. Sem a senha ou sem a agenda aberta, os textos são ilegíveis.
- Datas, status, posições e contagens NÃO são cifrados (as telas e as consultas precisam deles).
- Não há recuperação: esquecer a senha perde os textos daquela agenda.
"""
import base64
import contextlib
import hashlib
import json
import os
import threading

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings

PREFIXO = "enc1:"
TRANCADO = "[trancado]"
_SCRYPT = {"n": 2 ** 14, "r": 8, "p": 1, "dklen": 32}


class ChaveInvalida(Exception):
    """Senha incorreta para a chave embrulhada."""


class AgendaTrancada(Exception):
    """Tentativa de gravar texto de uma agenda cifrada sem a chave dela."""


# ------------------------------------------------------------------ chaves em uso (por requisição)

_local = threading.local()


def _pilha():
    if not hasattr(_local, "pilha"):
        _local.pilha = [{}]
    return _local.pilha


def chaves_atuais():
    return _pilha()[-1]


@contextlib.contextmanager
def usando(chaves):
    """Chaves ({agenda_id: dek}) valem dentro do bloco, somadas às que já estavam valendo."""
    pilha = _pilha()
    pilha.append({**pilha[-1], **chaves})
    try:
        yield
    finally:
        pilha.pop()


def manter(agenda_id, dek):
    """Deixa a chave valendo até `limpar()` (scripts e testes; as requisições usam o middleware)."""
    chaves_atuais()[agenda_id] = dek


def limpar():
    _local.pilha = [{}]


# ------------------------------------------------------------------ chave de dados e senha

def _fernet(chave):
    return Fernet(chave)


def nova_dek():
    return Fernet.generate_key()


def _kek(senha, sal):
    bruto = hashlib.scrypt(senha.encode(), salt=sal, **_SCRYPT, maxmem=64 * 1024 * 1024)
    return base64.urlsafe_b64encode(bruto)


def embrulhar(dek, senha):
    """Devolve (sal, dek_embrulhada) em texto, para guardar na agenda."""
    sal = os.urandom(16)
    token = _fernet(_kek(senha, sal)).encrypt(dek)
    return base64.b64encode(sal).decode(), token.decode()


def desembrulhar(sal_b64, embrulhada, senha):
    try:
        return _fernet(_kek(senha, base64.b64decode(sal_b64))).decrypt(embrulhada.encode())
    except InvalidToken:
        raise ChaveInvalida from None


# ------------------------------------------------------------------ chave na sessão (selada pelo servidor)

def _selo():
    base = hashlib.sha256(("hud-selo:" + settings.SECRET_KEY).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(base))


def selar(dek):
    return _selo().encrypt(dek).decode()


def abrir_selo(token):
    try:
        return _selo().decrypt(token.encode())
    except InvalidToken:
        return None


# ------------------------------------------------------------------ texto de campo

def cifrar(texto, dek):
    return PREFIXO + _fernet(dek).encrypt(texto.encode()).decode()


def descifrar(valor, dek):
    return _fernet(dek).decrypt(valor[len(PREFIXO):].encode()).decode()


def valor_cifrado(valor):
    return isinstance(valor, str) and valor.startswith(PREFIXO)


class Cifrado:
    """Mistura para modelos com `agenda_id`: cifra `CAMPOS_TEXTO` e `CAMPOS_JSON` ao gravar e decifra ao ler.

    - Sem a chave da agenda, a leitura devolve "[trancado]" e gravar o objeto levanta AgendaTrancada
      (para um placeholder nunca sobrescrever o texto de verdade).
    - O objeto em memória fica sempre em texto claro; só o que vai para o banco é cifrado.
    - Atenção: `QuerySet.update()` e filtros SQL não passam por aqui; não use campos cifrados neles.
    """

    CAMPOS_TEXTO = ()
    CAMPOS_JSON = ()
    VAZIOS = {"passos": [], "mescla_info": {}}  # valor exibido de um campo JSON ilegível

    @classmethod
    def from_db(cls, db, field_names, values):
        obj = super().from_db(db, field_names, values)
        obj._trancado = False
        dek = chaves_atuais().get(obj.__dict__.get("agenda_id"))
        for nome in (*cls.CAMPOS_TEXTO, *cls.CAMPOS_JSON):
            valor = obj.__dict__.get(nome)
            if not valor_cifrado(valor):
                continue  # linha antiga em texto claro (agenda ainda não cifrada) ou campo adiado
            texto = None
            if dek is not None:
                try:
                    texto = descifrar(valor, dek)
                except InvalidToken:
                    pass
            if texto is None:
                obj._trancado = True
                ilegivel = cls.VAZIOS.get(nome, {}) if nome in cls.CAMPOS_JSON else TRANCADO
                obj.__dict__[nome] = type(ilegivel)() if nome in cls.CAMPOS_JSON else ilegivel
                continue
            obj.__dict__[nome] = json.loads(texto) if nome in cls.CAMPOS_JSON else texto
        return obj

    def save(self, *args, **kwargs):
        if getattr(self, "_trancado", False):
            raise AgendaTrancada("Objeto lido sem a chave da agenda; não pode ser gravado.")
        if not self.agenda_id:
            self._preencher_agenda()
        dek = chaves_atuais().get(self.agenda_id)
        if dek is None:
            from .models import Agenda  # import tardio: models importa este módulo
            if Agenda.objects.filter(pk=self.agenda_id).exclude(chave_embrulhada="").exists():
                raise AgendaTrancada("Agenda cifrada sem a chave: abra a agenda para gravar.")
            return super().save(*args, **kwargs)  # agenda ainda sem senha: texto claro até a senha existir
        guardado = {}
        try:
            for nome in self.CAMPOS_TEXTO:
                guardado[nome] = getattr(self, nome)
                setattr(self, nome, cifrar(guardado[nome] or "", dek))
            for nome in self.CAMPOS_JSON:
                guardado[nome] = getattr(self, nome)
                setattr(self, nome, cifrar(json.dumps(guardado[nome]), dek))
            super().save(*args, **kwargs)
        finally:
            for nome, valor in guardado.items():
                setattr(self, nome, valor)

    def _preencher_agenda(self):
        """Pendências e histórico herdam a agenda da tarefa; os demais modelos recebem `agenda` na criação."""
        self.agenda_id = self.tarefa.agenda_id
