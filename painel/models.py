from datetime import date, datetime

from dateutil.rrule import rrulestr
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.contrib.auth.hashers import check_password, make_password
from django.utils import timezone

from .cripto import Cifrado


class Status(models.TextChoices):
    A_FAZER = "a_fazer", "A fazer"
    EM_ANDAMENTO = "em_andamento", "Em andamento"
    PARCIAL = "parcial", "Com pendências"
    RESOLVIDA = "resolvida", "Resolvida"


def _linhas(texto):
    return [linha.strip() for linha in texto.splitlines() if linha.strip()]


def validar_rrule(texto):
    """Aceita regras no formato RFC 5545, ex.: FREQ=WEEKLY;BYDAY=FR."""
    try:
        rrulestr(texto, dtstart=datetime(2000, 1, 1))
    except (ValueError, TypeError) as erro:
        raise ValidationError(f"Regra de recorrência inválida: {erro}") from erro


class Agenda(models.Model):
    """Espaço separado (Trabalho ou Pessoal) com cadeado próprio.

    A senha é um controle de acesso no app: ela não criptografa o banco. Tarefas, procedimentos e
    rotinas pertencem a uma agenda, e nada de uma agenda aparece na outra.
    """

    class Tipo(models.TextChoices):
        TRABALHO = "trabalho", "Trabalho"
        PESSOAL = "pessoal", "Pessoal"

    dono = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="agendas")
    tipo = models.CharField(max_length=16, choices=Tipo.choices)
    senha_hash = models.CharField(max_length=256, blank=True)
    # Memória da IA: com isto ligado, a IA pode ler ESTA agenda enquanto você trabalha na outra
    # (e só se esta agenda estiver aberta). Desligado = a IA só enxerga a agenda aberta.
    memoria_compartilhada = models.BooleanField(default=False)
    # Como a IA age: "livre" cria/atualiza sozinha (tudo fica no histórico); "pedir" mostra cada ação antes.
    # Mesclar e separar sempre pedem aprovação, em qualquer modo.
    ia_modo = models.CharField(max_length=8, default="livre", choices=[("livre", "Livre"), ("pedir", "Pedir antes")])
    # Avisos do Zak no navegador (tarefa parada, prazo chegando, falta só um detalhe). Ver services.avisos_pendentes.
    avisos_ativos = models.BooleanField(default=True)
    avisos_parada_dias = models.PositiveSmallIntegerField(default=3)       # dias sem andamento até avisar
    avisos_antecedencia_min = models.PositiveSmallIntegerField(default=60)  # quanto antes do horário de vencimento
    # Chave de dados da agenda, embrulhada pela senha (ver cripto.py). Vazia = agenda ainda em texto claro.
    chave_salt = models.CharField(max_length=64, blank=True)
    chave_embrulhada = models.TextField(blank=True)
    falhas = models.PositiveSmallIntegerField(default=0)
    bloqueada_ate = models.DateTimeField(null=True, blank=True)
    criada_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
        constraints = [models.UniqueConstraint(fields=["dono", "tipo"], name="uma_agenda_por_tipo")]

    def __str__(self):
        return f"{self.get_tipo_display()} ({self.dono})"

    @property
    def slug(self):
        return self.tipo

    @property
    def nome(self):
        return self.get_tipo_display()

    @property
    def cifrada(self):
        return bool(self.chave_embrulhada)

    @property
    def tem_senha(self):
        return bool(self.senha_hash)

    def definir_senha(self, senha):
        self.senha_hash = make_password(senha)
        self.falhas = 0
        self.bloqueada_ate = None

    def conferir_senha(self, senha):
        return self.tem_senha and check_password(senha, self.senha_hash)


class Playbook(Cifrado, models.Model):
    """Procedimento reutilizável: passos (checklist) e dicas fixas."""

    dono = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="playbooks")
    agenda = models.ForeignKey(Agenda, on_delete=models.CASCADE, related_name="playbooks")
    CAMPOS_TEXTO = ("titulo", "resumo", "passos", "dicas")

    titulo = models.TextField()
    resumo = models.TextField(blank=True)
    passos = models.TextField(help_text="Um passo por linha.")
    dicas = models.TextField(blank=True, help_text="Uma dica por linha.")

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return self.titulo

    @property
    def passos_lista(self):
        return _linhas(self.passos)

    @property
    def dicas_lista(self):
        return _linhas(self.dicas)


class RegraRecorrente(Cifrado, models.Model):
    """Modelo de tarefa que se repete. As instâncias nascem quando o painel é aberto."""

    CAMPOS_TEXTO = ("titulo", "local", "descricao")

    dono = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="regras")
    agenda = models.ForeignKey(Agenda, on_delete=models.CASCADE, related_name="regras")
    titulo = models.TextField()
    playbook = models.ForeignKey(Playbook, null=True, blank=True, on_delete=models.SET_NULL, related_name="regras")
    rrule = models.CharField(
        "recorrência",
        max_length=200,
        validators=[validar_rrule],
        help_text="Formato RFC 5545. Ex.: FREQ=WEEKLY;BYDAY=FR ou FREQ=MONTHLY;BYMONTHDAY=1",
    )
    inicio = models.DateField(default=timezone.localdate)
    fim = models.DateField("repetir até", null=True, blank=True)
    hora = models.TimeField(null=True, blank=True)
    local = models.TextField(blank=True)
    descricao = models.TextField(blank=True)
    ativa = models.BooleanField(default=True)
    ultima_geracao = models.DateField(null=True, blank=True, editable=False)

    class Meta:
        ordering = ["id"]
        verbose_name = "regra recorrente"
        verbose_name_plural = "regras recorrentes"

    def __str__(self):
        return self.titulo


class Tarefa(Cifrado, models.Model):
    CAMPOS_TEXTO = ("titulo", "descricao", "local")
    CAMPOS_JSON = ("passos", "mescla_info", "itens")
    VAZIOS = {"passos": [], "mescla_info": {}, "itens": []}

    dono = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="tarefas")
    agenda = models.ForeignKey(Agenda, on_delete=models.CASCADE, related_name="tarefas")
    titulo = models.TextField()
    descricao = models.TextField(blank=True)
    local = models.TextField(blank=True)
    # Tópicos livres da tarefa (ex.: lista de compras): [{"texto": str, "feito": bool}]. Independem do procedimento.
    itens = models.JSONField(default=list, blank=True)
    data = models.DateField(db_index=True)
    # Tarefa de período: aparece em todos os dias de `data` até `data_fim`. Nula = só no dia `data`.
    data_fim = models.DateField(null=True, blank=True)
    # Horário de vencimento: vale no último dia da tarefa (`data_fim`, ou `data` se for de um dia só).
    hora = models.TimeField(null=True, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.A_FAZER)
    playbook = models.ForeignKey(Playbook, null=True, blank=True, on_delete=models.SET_NULL, related_name="tarefas")
    regra = models.ForeignKey(RegraRecorrente, null=True, blank=True, on_delete=models.SET_NULL, related_name="tarefas")
    # Cópia dos passos do playbook no momento da criação: editar o playbook
    # depois não bagunça o progresso de tarefas já em andamento.
    passos = models.JSONField(default=list, blank=True)
    passos_feitos = models.JSONField(default=list, blank=True)
    # Posição do cartão na mesa (pixels). Nula = ainda na posição padrão da faixa.
    pos_x = models.IntegerField(null=True, blank=True)
    pos_y = models.IntegerField(null=True, blank=True)
    # Mesclagem reversível: a tarefa mesclada some do painel e fica guardada aqui até ser separada.
    mesclada_em = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="fundidas")
    mescla_info = models.JSONField(default=dict, blank=True)
    criada_em = models.DateTimeField(auto_now_add=True)
    # Última vez que alguém mexeu na tarefa (status, checklist, pendência, edição). Base do aviso de "parada".
    atividade_em = models.DateTimeField(null=True, blank=True)
    concluida_em = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["data", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["regra", "data"],
                condition=Q(regra__isnull=False),
                name="tarefa_unica_por_regra_e_dia",
            )
        ]
        indexes = [models.Index(fields=["agenda", "status", "data"])]

    def __str__(self):
        return f"{self.titulo} ({self.data:%d/%m})"

    @property
    def prazo_data(self):
        """Último dia da tarefa (o dia do vencimento)."""
        return self.data_fim or self.data

    @property
    def prazo_texto(self):
        quando = f"{self.prazo_data:%d/%m}"
        return f"{quando} às {self.hora:%H:%M}" if self.hora else f"{quando} (dia todo)"

    @property
    def venceu(self):
        """Em aberto e já passou do vencimento (leva o horário em conta no próprio dia do prazo)."""
        if self.status == Status.RESOLVIDA:
            return False
        agora = timezone.localtime()
        if self.prazo_data < agora.date():
            return True
        return bool(self.prazo_data == agora.date() and self.hora and self.hora < agora.time())

    @property
    def pendencias_abertas(self):
        abertas = [p for p in self.pendencias.all() if p.resolvida_em is None]
        return sorted(abertas, key=lambda p: (p.prazo is None, p.prazo or date.max, p.pk))

    @property
    def pendencias_resolvidas(self):
        return [p for p in self.pendencias.all() if p.resolvida_em is not None]

    @property
    def passos_com_estado(self):
        feitos = set(self.passos_feitos)
        return [{"indice": i, "texto": t, "feito": i in feitos} for i, t in enumerate(self.passos)]

    @property
    def proximo_passo(self):
        for passo in self.passos_com_estado:
            if not passo["feito"]:
                return passo
        return None

    @property
    def itens_feitos(self):
        return sum(1 for i in self.itens if i.get("feito"))

    @property
    def resumo_itens(self):
        return f"{self.itens_feitos}/{len(self.itens)}" if self.itens else ""

    @property
    def percentual_itens(self):
        return round(self.itens_feitos / len(self.itens) * 100) if self.itens else 0

    @property
    def percentual_passos(self):
        total = len(self.passos)
        if not total:
            return 0
        return round(len(set(self.passos_feitos) & set(range(total))) / total * 100)

    @property
    def resumo_passos(self):
        total = len(self.passos)
        if not total:
            return ""
        feitos = len(set(self.passos_feitos) & set(range(total)))
        return f"{feitos}/{total}"


class Pendencia(Cifrado, models.Model):
    """Item que ficou faltando numa tarefa, com responsável e prazo próprios."""

    CAMPOS_TEXTO = ("descricao", "responsavel")

    tarefa = models.ForeignKey(Tarefa, on_delete=models.CASCADE, related_name="pendencias")
    agenda = models.ForeignKey(Agenda, on_delete=models.CASCADE, related_name="+")  # cópia de tarefa.agenda
    descricao = models.TextField()
    responsavel = models.TextField(blank=True)
    prazo = models.DateField(null=True, blank=True)
    criada_em = models.DateTimeField(auto_now_add=True)
    resolvida_em = models.DateTimeField(null=True, blank=True)
    # Tarefa de onde veio, se foi movida por uma mesclagem (permite devolver ao separar).
    origem = models.ForeignKey(Tarefa, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    def __str__(self):
        return self.descricao


class HistoricoStatus(Cifrado, models.Model):
    """Trilha de auditoria das mudanças de status (quem, quando, por quê)."""

    CAMPOS_TEXTO = ("motivo",)

    tarefa = models.ForeignKey(Tarefa, on_delete=models.CASCADE, related_name="historico")
    agenda = models.ForeignKey(Agenda, on_delete=models.CASCADE, related_name="+")  # cópia de tarefa.agenda
    de = models.CharField(max_length=16, blank=True)
    para = models.CharField(max_length=16)
    quando = models.DateTimeField(auto_now_add=True)
    motivo = models.TextField(blank=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["quando", "id"]
        verbose_name_plural = "histórico de status"


class Conversa(Cifrado, models.Model):
    """Conversa com a IA dentro de uma agenda. Estado e mensagens ficam cifrados com a chave da agenda."""

    CAMPOS_TEXTO = ()
    CAMPOS_JSON = ("estado",)
    VAZIOS = {"estado": {}}

    agenda = models.ForeignKey(Agenda, on_delete=models.CASCADE, related_name="conversas")
    criada_em = models.DateTimeField(auto_now_add=True)
    atualizada_em = models.DateTimeField(auto_now=True)
    encerrada = models.BooleanField(default=False)
    # {"pendente": {...}} aprovação à espera do seu sim/não; {"mapa": {...}} códigos da máscara de dados.
    estado = models.TextField(default=dict)

    class Meta:
        ordering = ["-id"]


class MensagemIA(Cifrado, models.Model):
    """Uma mensagem do histórico enviado à API (`conteudo`) e a versão mostrada na tela (`exibicao`)."""

    CAMPOS_TEXTO = ()
    CAMPOS_JSON = ("conteudo", "exibicao")
    VAZIOS = {"conteudo": [], "exibicao": {}}

    conversa = models.ForeignKey(Conversa, on_delete=models.CASCADE, related_name="mensagens")
    agenda = models.ForeignKey(Agenda, on_delete=models.CASCADE, related_name="+")
    papel = models.CharField(max_length=12)  # user | assistant
    conteudo = models.TextField(default=list)
    exibicao = models.TextField(default=dict)
    tokens_entrada = models.PositiveIntegerField(default=0)
    tokens_saida = models.PositiveIntegerField(default=0)
    criada_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]


class NotaZak(Cifrado, models.Model):
    """O que o Zak "sabe" sobre esta agenda: as instruções fixas (uma por agenda) e notas curtas.

    Não é treino do modelo: é texto que vai no prompt. Cifrado com a chave da agenda e visível/editável em Ajustes.
    """

    CAMPOS_TEXTO = ("texto",)

    class Tipo(models.TextChoices):
        INSTRUCOES = "instrucoes", "Instruções"
        NOTA = "nota", "Nota"

    agenda = models.ForeignKey(Agenda, on_delete=models.CASCADE, related_name="notas_zak")
    tipo = models.CharField(max_length=12, choices=Tipo.choices, default=Tipo.NOTA)
    texto = models.TextField()
    origem = models.CharField(max_length=8, default="voce")  # voce | zak (o Zak propôs e você aprovou)
    criada_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]

    MAX_INSTRUCOES = 2000
    MAX_NOTA = 300
    MAX_NOTAS = 40


class RegistroAlteracao(Cifrado, models.Model):
    """Quem mexeu em quê e quando. Sobrevive à exclusão da tarefa (guarda o id e o título de então)."""

    CAMPOS_TEXTO = ("titulo",)
    CAMPOS_JSON = ("detalhes",)
    VAZIOS = {"detalhes": []}

    class Acao(models.TextChoices):
        CRIOU = "criou", "Criou"
        EDITOU = "editou", "Editou"
        CHECKLIST = "checklist", "Mexeu no checklist"
        STATUS = "status", "Mudou o status"
        EXCLUIU = "excluiu", "Excluiu"

    agenda = models.ForeignKey(Agenda, on_delete=models.CASCADE, related_name="+")
    tarefa_id = models.PositiveIntegerField(null=True, blank=True, db_index=True)  # sem FK: continua após excluir
    titulo = models.TextField()
    acao = models.CharField(max_length=12, choices=Acao.choices)
    ator = models.CharField(max_length=150)  # nome do usuário, "Zak" ou "rotina"
    detalhes = models.JSONField(default=list, blank=True)  # [{"campo": str, "de": str, "para": str}]
    quando = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]
        indexes = [models.Index(fields=["agenda", "-id"])]
        verbose_name_plural = "registro de alterações"


class Aviso(models.Model):
    """Aviso do Zak já entregue (só a chave, sem texto): impede repetir o mesmo aviso a cada consulta."""

    agenda = models.ForeignKey(Agenda, on_delete=models.CASCADE, related_name="+")
    chave = models.CharField(max_length=80)
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["agenda", "chave"], name="aviso_unico")]


# ------------------------------------------------------------------ e-mail e Drive (leitura)

class Conexao(Cifrado, models.Model):
    """Conta de e-mail/Drive ligada a uma agenda (OAuth). Os tokens ficam cifrados com a chave da agenda:
    com a agenda trancada ninguém, nem o servidor, consegue usá-los."""

    CAMPOS_TEXTO = ("conta", "refresh_token", "access_token")

    class Provedor(models.TextChoices):
        GOOGLE = "google", "Google (Gmail e Drive)"
        MICROSOFT = "microsoft", "Microsoft (Outlook / webmail)"

    agenda = models.ForeignKey(Agenda, on_delete=models.CASCADE, related_name="conexoes")
    provedor = models.CharField(max_length=12, choices=Provedor.choices)
    conta = models.TextField(blank=True)             # endereço conectado, só para exibir
    refresh_token = models.TextField(blank=True)
    access_token = models.TextField(blank=True)
    expira_em = models.DateTimeField(null=True, blank=True)
    ultima_sync = models.DateTimeField(null=True, blank=True)
    auto_criar = models.BooleanField(default=True)   # remetentes da lista criam tarefa sozinhos
    criada_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["agenda", "provedor"], name="uma_conexao_por_provedor")]


class RemetenteConfiavel(Cifrado, models.Model):
    """Quem pode criar tarefas por e-mail sem aprovação: um endereço (ana@x.com) ou um domínio (@x.com)."""

    CAMPOS_TEXTO = ("padrao",)

    agenda = models.ForeignKey(Agenda, on_delete=models.CASCADE, related_name="remetentes")
    padrao = models.TextField()
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]


class EmailVisto(models.Model):
    """E-mails já processados (só um hash do id): cada mensagem é lida e interpretada uma única vez."""

    agenda = models.ForeignKey(Agenda, on_delete=models.CASCADE, related_name="+")
    chave = models.CharField(max_length=64)
    interpretado = models.BooleanField(default=False)  # gastou uma chamada à IA
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["agenda", "chave"], name="email_visto_unico")]


class SugestaoEmail(Cifrado, models.Model):
    """Tarefa que a IA entendeu de um e-mail mas que espera o seu OK (remetente fora da lista ou sem autenticação)."""

    CAMPOS_TEXTO = ("remetente", "assunto", "titulo", "descricao", "local")
    CAMPOS_JSON = ("itens",)
    VAZIOS = {"itens": []}

    class Estado(models.TextChoices):
        PENDENTE = "pendente", "Pendente"
        APROVADA = "aprovada", "Aprovada"
        RECUSADA = "recusada", "Recusada"

    agenda = models.ForeignKey(Agenda, on_delete=models.CASCADE, related_name="sugestoes")
    remetente = models.TextField()
    assunto = models.TextField(blank=True)
    titulo = models.TextField()
    descricao = models.TextField(blank=True)
    local = models.TextField(blank=True)
    itens = models.JSONField(default=list, blank=True)
    data = models.DateField()
    hora = models.TimeField(null=True, blank=True)
    motivo = models.CharField(max_length=60, blank=True)   # por que não foi criada sozinha
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.PENDENTE)
    criada_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]
