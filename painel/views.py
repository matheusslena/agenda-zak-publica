import secrets
from datetime import date, timedelta
from functools import wraps
from urllib.parse import quote

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from . import acesso, emails, ia, integracoes, services
from .forms import DetalhesForm, PendenciaForm, ProcedimentoForm, RotinaForm, TarefaForm, primeiro_erro
from .models import (Agenda, Conexao, NotaZak, Pendencia, Playbook, RegraRecorrente, RemetenteConfiavel, Status,
                     SugestaoEmail, Tarefa)


def _saudacao():
    hora = timezone.localtime().hour
    if 5 <= hora < 12:
        return "Bom dia"
    if 12 <= hora < 18:
        return "Boa tarde"
    return "Boa noite"


# ------------------------------------------------------------------ cadeado

def _agenda(usuario, slug):
    if slug not in Agenda.Tipo.values:
        raise Http404
    services.garantir_agendas(usuario)
    return Agenda.objects.get(dono=usuario, tipo=slug)


def agenda_view(func):
    """Rotas /agenda/<slug>/...: exige login, senha definida e agenda aberta (cadeado com prazo)."""

    @wraps(func)
    @login_required
    def envolvida(request, slug, *args, **kwargs):
        agenda = _agenda(request.user, slug)
        if not agenda.tem_senha:
            return redirect("agenda_senha", slug=slug)
        if not acesso.liberada(request.session, agenda):
            if request.headers.get("X-HUD"):
                return HttpResponse(status=403)  # o JS recarrega e cai na tela da senha
            return redirect(f"{reverse('agenda_abrir', args=[slug])}?next={quote(request.get_full_path())}")
        request.agenda = agenda
        request.session["ultima_agenda"] = slug
        return func(request, agenda, *args, **kwargs)

    return envolvida


def _tarefa(request, pk):
    """Tarefa do usuário cuja agenda está aberta; senão 403 (o JS recarrega e pede a senha)."""
    tarefa = get_object_or_404(Tarefa.objects.select_related("agenda"), pk=pk, dono=request.user)
    if not acesso.liberada(request.session, tarefa.agenda):
        raise PermissionDenied
    request.agenda = tarefa.agenda
    return tarefa


def _proximo(request, padrao):
    alvo = request.POST.get("next") or request.GET.get("next") or ""
    ok = url_has_allowed_host_and_scheme(alvo, allowed_hosts={request.get_host()}, require_https=request.is_secure())
    return alvo if ok and alvo else padrao


def _dia(request):
    """Dia que está na tela: ?data=AAAA-MM-DD (página) ou cabeçalho X-HUD-Dia (fragmentos); senão, hoje."""
    bruto = request.GET.get("data") or request.headers.get("X-HUD-Dia") or ""
    try:
        return date.fromisoformat(bruto)
    except ValueError:
        return timezone.localdate()


def _contexto(usuario, agenda, erro=None, aviso=None, dia=None):
    hoje = timezone.localdate()
    dia = dia or hoje
    if dia == hoje:
        services.gerar_do_dia(usuario, hoje, agenda)
    blocos = services.painel_do_dia(usuario, dia, agenda)
    for lista in blocos.values():
        for tarefa in lista:
            tarefa.atraso = max((hoje - tarefa.prazo_data).days, 0) if tarefa.status in services.ABERTAS else 0
            tarefa.dicas = services.dicas_locais(tarefa, hoje)
            tarefa.fundidas_lista = list(tarefa.fundidas.all())
            tarefa.fundidas_extra = max(len(tarefa.fundidas_lista) - 2, 0)
            # Sinais correm pelas sinapses das tarefas que pedem atenção.
            tarefa.fluxo = tarefa.atraso > 0 or tarefa.status in (Status.EM_ANDAMENTO, Status.PARCIAL)
    mesa = services.montar_mesa(blocos)
    return {
        "hoje": hoje,
        "dia": dia,
        "dia_anterior": dia - timedelta(days=1),
        "dia_proximo": dia + timedelta(days=1),
        "agenda": agenda,
        "proximos": services.proximos_dias(usuario, agenda, hoje),
        **blocos,
        "setores": mesa["setores"],
        "todas": mesa["todas"],
        "ligacoes": mesa["ligacoes"],
        "nucleo_y": mesa["nucleo_y"],
        "mesa_altura": mesa["altura"],
        "mesa_largura": mesa["largura"],
        "resumo": services.resumo(blocos),
        "prazos": services.proximos_prazos(blocos, hoje),
        "form_tarefa": TarefaForm(agenda=agenda),
        "erro": erro,
        "aviso": aviso,
    }


def _responder(request, erro=None, aviso=None, status=200):
    """Com JS (cabeçalho X-HUD) devolve só o painel; sem JS volta para a página com uma mensagem."""
    agenda = request.agenda
    if request.headers.get("X-HUD"):
        return render(request, "painel/_painel.html", _contexto(request.user, agenda, erro, aviso, _dia(request)), status=status)
    if erro:
        messages.error(request, erro)
    if aviso:
        messages.info(request, aviso)
    return redirect("dia", slug=agenda.slug)


@login_required
def raiz(request):
    services.garantir_agendas(request.user)
    slug = request.session.get("ultima_agenda")
    return redirect("dia", slug=slug if slug in Agenda.Tipo.values else Agenda.Tipo.TRABALHO)


@agenda_view
def dia(request, agenda):
    contexto = _contexto(request.user, agenda, dia=_dia(request))
    contexto.update({
        "saudacao": _saudacao(),
        "nome": request.user.first_name or request.user.get_username(),
        "agendas": list(Agenda.objects.filter(dono=request.user)),
        "abertas": acesso.abertas(request.session),
        "tem_conexao": agenda.conexoes.exists(),
        "n_sugestoes": agenda.sugestoes.filter(estado=SugestaoEmail.Estado.PENDENTE).count(),
    })
    return render(request, "painel/dia.html", contexto)


# ---------------------------------------------------- senha, abrir, trancar

@login_required
def agenda_abrir(request, slug):
    agenda = _agenda(request.user, slug)
    if not agenda.tem_senha:
        return redirect("agenda_senha", slug=slug)
    destino = _proximo(request, reverse("dia", args=[slug]))
    erro = None
    if request.method == "POST":
        try:
            senha = request.POST.get("senha", "")
            if services.tentar_abrir(agenda, senha):
                acesso.liberar(request.session, agenda, services.obter_chave(agenda, senha))
                return redirect(destino)
            erro = "Senha incorreta."
        except services.DadoInvalido as e:
            erro = str(e)
    return render(request, "painel/abrir.html", {"agenda": agenda, "erro": erro, "next": destino},
                  status=401 if erro else 200)


@login_required
def agenda_senha(request, slug):
    """Primeira senha da agenda, ou troca (exige a agenda aberta e a senha atual)."""
    agenda = _agenda(request.user, slug)
    troca = agenda.tem_senha
    if troca and not acesso.liberada(request.session, agenda):
        return redirect(f"{reverse('agenda_abrir', args=[slug])}?next={quote(request.path)}")
    erro = None
    if request.method == "POST":
        nova, repete = request.POST.get("nova", ""), request.POST.get("repete", "")
        try:
            if troca and not services.tentar_abrir(agenda, request.POST.get("atual", "")):
                erro = "A senha atual está incorreta."
            elif nova != repete:
                erro = "As senhas não são iguais."
            else:
                services.validar_senha_nova(nova)
                if troca:
                    services.trocar_senha(agenda, request.POST.get("atual", ""), nova)
                    acesso.liberar(request.session, agenda)
                else:
                    acesso.liberar(request.session, agenda, services.configurar_senha(agenda, nova))
                messages.info(request, "Senha da agenda definida.")
                return redirect("dia", slug=slug)
        except services.DadoInvalido as e:
            erro = str(e)
    return render(request, "painel/senha.html", {"agenda": agenda, "troca": troca, "erro": erro},
                  status=422 if erro else 200)


@login_required
@require_POST
def agenda_trancar(request, slug):
    agenda = _agenda(request.user, slug)
    acesso.trancar(request.session, agenda)
    return redirect("agenda_abrir", slug=slug)


def _inteiro(bruto, padrao, minimo, maximo):
    try:
        return min(max(int(bruto), minimo), maximo)
    except (TypeError, ValueError):
        return padrao


@agenda_view
def agenda_ajustes(request, agenda):
    if request.method == "POST":
        agenda.memoria_compartilhada = request.POST.get("memoria_compartilhada") == "on"
        agenda.ia_modo = "pedir" if request.POST.get("ia_modo") == "pedir" else "livre"
        agenda.avisos_ativos = request.POST.get("avisos_ativos") == "on"
        agenda.avisos_parada_dias = _inteiro(request.POST.get("avisos_parada_dias"), agenda.avisos_parada_dias, 1, 60)
        agenda.avisos_antecedencia_min = _inteiro(request.POST.get("avisos_antecedencia_min"),
                                                  agenda.avisos_antecedencia_min, 5, 720)
        agenda.save(update_fields=["memoria_compartilhada", "ia_modo", "avisos_ativos", "avisos_parada_dias",
                                   "avisos_antecedencia_min"])
        messages.info(request, "Ajustes salvos.")
        return redirect("agenda_ajustes", slug=agenda.slug)
    outra = Agenda.objects.filter(dono=request.user).exclude(pk=agenda.pk).first()
    return render(request, "painel/ajustes.html", {
        "agenda": agenda, "outra": outra, "trava_minutos": settings.HUD_TRAVA_MINUTOS,
        "instrucoes": services.instrucoes_zak(agenda), "notas": services.notas_zak(agenda),
        "max_instrucoes": NotaZak.MAX_INSTRUCOES, "max_nota": NotaZak.MAX_NOTA,
        "provedores": [{"id": v, "nome": nome, "configurado": integracoes.configurado(v),
                        "conexao": next((c for c in agenda.conexoes.all() if c.provedor == v), None)}
                       for v, nome in Conexao.Provedor.choices],
        "remetentes": list(agenda.remetentes.all()),
        "n_sugestoes": agenda.sugestoes.filter(estado=SugestaoEmail.Estado.PENDENTE).count(),
    })


@agenda_view
@require_POST
def zak_ensino(request, agenda):
    """Instruções fixas e notas do Zak (Ajustes). Tudo cifrado com a chave da agenda."""
    acao = request.POST.get("acao")
    try:
        if acao == "instrucoes":
            services.salvar_instrucoes(agenda, request.POST.get("instrucoes", ""))
            messages.info(request, "Instruções do Zak salvas.")
        elif acao == "nota_nova":
            services.adicionar_nota(agenda, request.POST.get("nota", ""))
            messages.info(request, "Nota adicionada.")
        elif acao == "nota_apagar":
            nota = get_object_or_404(NotaZak, pk=request.POST.get("id") or 0, agenda=agenda, tipo=NotaZak.Tipo.NOTA)
            nota.delete()
            messages.info(request, "Nota apagada.")
    except services.DadoInvalido as erro:
        messages.error(request, str(erro))
    return redirect("agenda_ajustes", slug=agenda.slug)


# ------------------------------------------------------------------ tarefas

@agenda_view
@require_POST
def tarefa_nova(request, agenda):
    form = TarefaForm(request.POST, agenda=agenda)
    if not form.is_valid():
        return _responder(request, primeiro_erro(form), status=422)
    dados = form.cleaned_data
    visto = _dia(request)
    alvo = dados["data"] or visto
    try:
        if dados["repetir"]:
            regra = services.criar_rotina(
                request.user, agenda, dados["titulo"], alvo, dados["repetir"], fim=dados["repetir_ate"],
                hora=dados["hora"], local=dados["local"], descricao=dados["descricao"],
                playbook=dados["playbook"], usuario=request.user,
            )
            quando = f" até {regra.fim:%d/%m}" if regra.fim else ""
            return _responder(request, aviso=f"Rotina criada ({services.ROTINAS[dados['repetir']][1]}{quando}). "
                                             "As próximas ocorrências aparecem no dia de cada uma.")
        tarefa = services.criar_tarefa(
            request.user, dados["titulo"], alvo, agenda=agenda, playbook=dados["playbook"], hora=dados["hora"],
            local=dados["local"], descricao=dados["descricao"], usuario=request.user, data_fim=dados["data_fim"],
        )
    except services.DadoInvalido as erro:
        return _responder(request, str(erro), status=422)
    avisos = []
    if services.duplicadas(tarefa):
        avisos.append(f"Atenção: já existia uma tarefa “{tarefa.titulo}” em {alvo:%d/%m}. Criei mesmo assim; "
                      "se foi engano, exclua uma delas.")
    if alvo != visto:  # criada fora do dia que está na tela: diz onde ela foi parar
        avisos.append(f"Tarefa criada para {alvo:%d/%m}. Ela aparece nesse dia.")
    elif tarefa.itens:
        avisos.append(f"Dividi a descrição em {len(tarefa.itens)} tópicos.")
    return _responder(request, aviso=" ".join(avisos) or None)


@login_required
@require_POST
def tarefa_editar(request, pk):
    tarefa = _tarefa(request, pk)
    form = DetalhesForm(request.POST)
    if not form.is_valid():
        return _responder(request, primeiro_erro(form), status=422)
    d = form.cleaned_data
    try:
        services.editar_detalhes(tarefa, titulo=d["titulo"] or None, data=d["data"], data_fim=d["data_fim"],
                                 hora=d["hora"], local=d["local"], descricao=d["descricao"], usuario=request.user)
    except services.DadoInvalido as erro:
        return _responder(request, str(erro), status=422)
    aviso = "Tarefa salva."
    if services.duplicadas(tarefa):
        aviso += f" Atenção: já existe outra tarefa “{tarefa.titulo}” em {tarefa.data:%d/%m}."
    return _responder(request, aviso=aviso)


@login_required
@require_POST
def tarefa_excluir(request, pk):
    tarefa = _tarefa(request, pk)
    try:
        titulo = services.excluir_tarefa(tarefa, request.user)
    except services.DadoInvalido as erro:
        return _responder(request, str(erro), status=422)
    return _responder(request, aviso=f"Tarefa “{titulo}” excluída.")


def _item(request, pk, indice, acao):
    tarefa = _tarefa(request, pk)
    try:
        acao(tarefa, indice)
    except (services.TransicaoInvalida, services.DadoInvalido) as erro:
        return _responder(request, str(erro), status=422)
    return _responder(request)


@login_required
@require_POST
def item_alternar(request, pk, indice):
    return _item(request, pk, indice, lambda t, i: services.alternar_item(t, i, request.user))


@login_required
@require_POST
def item_remover(request, pk, indice):
    return _item(request, pk, indice, lambda t, i: services.remover_item(t, i, request.user))


@login_required
@require_POST
def item_adicionar(request, pk):
    return _item(request, pk, request.POST.get("texto", ""),
                 lambda t, texto: services.adicionar_item(t, texto, request.user))


@login_required
@require_POST
def item_editar(request, pk, indice):
    return _item(request, pk, indice, lambda t, i: services.editar_item(t, i, request.POST.get("texto", ""), request.user))


@login_required
@require_POST
def tarefa_status(request, pk):
    tarefa = _tarefa(request, pk)
    pedido = request.POST.get("status", "")
    try:
        services.mudar_status(tarefa, pedido, request.user)
    except services.TransicaoInvalida as erro:
        return _responder(request, str(erro), status=422)
    aviso = None
    if pedido == Status.RESOLVIDA and tarefa.status == Status.PARCIAL:
        aviso = f"“{tarefa.titulo}” ainda tem pendências abertas e foi para Com pendências."
    return _responder(request, aviso=aviso)


@login_required
@require_POST
def passo_alternar(request, pk, indice):
    tarefa = _tarefa(request, pk)
    try:
        services.alternar_passo(tarefa, indice, request.user)
    except services.TransicaoInvalida as erro:
        return _responder(request, str(erro), status=422)
    return _responder(request)


@login_required
@require_POST
def pendencia_nova(request, pk):
    tarefa = _tarefa(request, pk)
    form = PendenciaForm(request.POST)
    if not form.is_valid():
        return _responder(request, primeiro_erro(form), status=422)
    services.adicionar_pendencia(tarefa, usuario=request.user, **form.cleaned_data)
    return _responder(request)


@login_required
@require_POST
def pendencia_resolver(request, pk):
    pendencia = get_object_or_404(Pendencia.objects.select_related("tarefa__agenda"), pk=pk, tarefa__dono=request.user)
    _tarefa(request, pendencia.tarefa_id)
    services.resolver_pendencia(pendencia, request.user)
    return _responder(request)


@login_required
@require_POST
def tarefa_posicao(request, pk):
    tarefa = _tarefa(request, pk)
    try:
        services.posicionar(tarefa, request.POST.get("x"), request.POST.get("y"))
    except services.DadoInvalido as erro:
        return HttpResponse(str(erro), status=422, content_type="text/plain; charset=utf-8")
    return HttpResponse(status=204)


@login_required
@require_POST
def tarefa_mesclar(request, pk):
    origem = _tarefa(request, pk)
    try:
        alvo_id = int(request.POST.get("alvo", ""))
    except ValueError:
        return _responder(request, "Escolha a tarefa de destino.", status=422)
    destino = get_object_or_404(Tarefa, pk=alvo_id, dono=request.user)
    try:
        services.mesclar(origem, destino, request.user)
    except services.DadoInvalido as erro:
        return _responder(request, str(erro), status=422)
    return _responder(request)


@login_required
@require_POST
def tarefa_separar(request, pk):
    fundida = _tarefa(request, pk)
    try:
        services.separar(fundida, request.user, request.POST.get("x"), request.POST.get("y"))
    except services.DadoInvalido as erro:
        return _responder(request, str(erro), status=422)
    return _responder(request)


@agenda_view
@require_POST
def reorganizar(request, agenda):
    services.reorganizar(request.user, agenda)
    return _responder(request)


# ------------------------------------------------ procedimentos e rotinas

@agenda_view
def procedimentos(request, agenda):
    return render(request, "painel/procedimentos.html", {
        "agenda": agenda,
        "procedimentos": list(Playbook.objects.filter(agenda=agenda)),
        "rotinas": list(RegraRecorrente.objects.filter(agenda=agenda).select_related("playbook")),
    })


def _formulario(request, agenda, Form, titulo, obj=None, form_kwargs=None):
    """Tela única de criar/editar; devolve (resposta, dados válidos ou None)."""
    inicial = None
    if obj is not None:
        inicial = {c: getattr(obj, c) for c in Form.base_fields}
    form = Form(request.POST or None, initial=inicial, **(form_kwargs or {}))
    if request.method == "POST" and form.is_valid():
        return None, form.cleaned_data
    status = 422 if request.method == "POST" else 200
    return render(request, "painel/formulario.html", {"agenda": agenda, "form": form, "titulo": titulo}, status=status), None


@agenda_view
def procedimento_form(request, agenda, pk=None):
    obj = get_object_or_404(Playbook, pk=pk, agenda=agenda) if pk else None
    resposta, dados = _formulario(request, agenda, ProcedimentoForm, "Editar procedimento" if obj else "Novo procedimento", obj)
    if resposta:
        return resposta
    obj = obj or Playbook(dono=request.user, agenda=agenda)
    for campo, valor in dados.items():
        setattr(obj, campo, valor)
    obj.save()
    return redirect("procedimentos", slug=agenda.slug)


@agenda_view
def rotina_form(request, agenda, pk=None):
    obj = get_object_or_404(RegraRecorrente, pk=pk, agenda=agenda) if pk else None
    resposta, dados = _formulario(request, agenda, RotinaForm, "Editar rotina" if obj else "Nova rotina", obj, {"agenda": agenda})
    if resposta:
        return resposta
    obj = obj or RegraRecorrente(dono=request.user, agenda=agenda)
    for campo, valor in dados.items():
        setattr(obj, campo, valor)
    obj.save()
    return redirect("procedimentos", slug=agenda.slug)


@agenda_view
@require_POST
def procedimento_excluir(request, agenda, pk):
    get_object_or_404(Playbook, pk=pk, agenda=agenda).delete()  # as tarefas já criadas guardam a própria cópia dos passos
    return redirect("procedimentos", slug=agenda.slug)


@agenda_view
@require_POST
def rotina_excluir(request, agenda, pk):
    get_object_or_404(RegraRecorrente, pk=pk, agenda=agenda).delete()  # as tarefas já geradas continuam
    return redirect("procedimentos", slug=agenda.slug)


# ------------------------------------------------------------------ IA

def _ia_ctx(request, agenda):
    escopo = services.escopo_ia(agenda, acesso.abertas(request.session))
    return ia.Contexto(agenda, escopo, request.user)


def _ia_fragmento(request, agenda, conversa, erro=None, mudou=False, status=200):
    resposta = render(request, "painel/_ia.html", {
        "agenda": agenda, "conversa": conversa, "mensagens": ia.mensagens_na_tela(conversa),
        "pendente": ia.pendente(conversa), "ia_ativa": ia.disponivel(), "erro": erro,
    }, status=status)
    if mudou:
        resposta["X-Painel-Mudou"] = "1"
    return resposta


@agenda_view
def ia_painel(request, agenda):
    return _ia_fragmento(request, agenda, ia.conversa_atual(agenda))


@agenda_view
@require_POST
def ia_enviar(request, agenda):
    conversa = ia.conversa_atual(agenda)
    try:
        mudou = ia.enviar_mensagem(conversa, request.POST.get("texto", ""), _ia_ctx(request, agenda))
    except ia.IAIndisponivel as erro:
        return _ia_fragmento(request, agenda, conversa, str(erro), status=422)
    return _ia_fragmento(request, agenda, conversa, mudou=mudou)


@agenda_view
@require_POST
def ia_decidir(request, agenda):
    conversa = ia.conversa_atual(agenda)
    try:
        mudou = ia.decidir(conversa, request.POST.get("decisao") == "sim", _ia_ctx(request, agenda))
    except ia.IAIndisponivel as erro:
        return _ia_fragmento(request, agenda, conversa, str(erro), status=422)
    return _ia_fragmento(request, agenda, conversa, mudou=mudou)


@agenda_view
@require_POST
def ia_nova(request, agenda):
    return _ia_fragmento(request, agenda, ia.nova_conversa(agenda))


@agenda_view
def painel_fragmento(request, agenda):
    return render(request, "painel/_painel.html", _contexto(request.user, agenda, dia=_dia(request)))


# ----------------------------------------------------------- período e registro

def _semana(hoje):
    inicio = hoje - timedelta(days=hoje.weekday())
    return inicio, inicio + timedelta(days=6)


def _data_ou(valor, padrao):
    try:
        return date.fromisoformat(valor)
    except (TypeError, ValueError):
        return padrao


@agenda_view
def periodo(request, agenda):
    hoje = timezone.localdate()
    ini, fim = _semana(hoje)
    de = _data_ou(request.GET.get("de"), ini)
    ate = _data_ou(request.GET.get("ate"), fim)
    erro, dados = None, None
    try:
        dados = services.tarefas_do_periodo(request.user, agenda, de, ate)
    except services.DadoInvalido as e:
        erro = str(e)
    dias = (ate - de).days + 1 if ate >= de else 7
    atalhos = {
        "esta": _semana(hoje),
        "proxima": _semana(hoje + timedelta(days=7)),
        "sete": (hoje, hoje + timedelta(days=6)),
        "mes": (hoje.replace(day=1), (hoje.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)),
    }
    return render(request, "painel/periodo.html", {
        "agenda": agenda, "hoje": hoje, "de": de, "ate": ate, "erro": erro, "dados": dados,
        "anterior": (de - timedelta(days=dias), de - timedelta(days=1)),
        "seguinte": (ate + timedelta(days=1), ate + timedelta(days=dias)),
        "atalhos": atalhos,
    })


@agenda_view
def realizadas(request, agenda):
    hoje = timezone.localdate()
    de = _data_ou(request.GET.get("de"), hoje - timedelta(days=30))
    ate = _data_ou(request.GET.get("ate"), hoje)
    busca = request.GET.get("q", "")[:80]
    erro, dados = None, None
    try:
        dados = services.realizadas(agenda, de, ate, busca)
    except services.DadoInvalido as e:
        erro = str(e)
    return render(request, "painel/realizadas.html", {
        "agenda": agenda, "hoje": hoje, "de": de, "ate": ate, "q": busca, "erro": erro, "dados": dados,
        "mais_antigas": (de - timedelta(days=90), de - timedelta(days=1)),
    })


@login_required
@require_POST
def tarefa_reabrir(request, pk):
    """Devolve uma tarefa concluída ao painel (a fazer). Usado pela página Realizadas."""
    tarefa = _tarefa(request, pk)
    try:
        services.mudar_status(tarefa, Status.A_FAZER, request.user, "reaberta")
        messages.info(request, f"“{tarefa.titulo}” voltou para o painel.")
    except services.TransicaoInvalida as erro:
        messages.error(request, str(erro))
    voltar = request.POST.get("voltar", "")
    if voltar and url_has_allowed_host_and_scheme(voltar, allowed_hosts=None):
        return redirect(voltar)
    return redirect("dia", slug=tarefa.agenda.slug)


@agenda_view
def registro(request, agenda):
    tarefa_id = request.GET.get("tarefa")
    tarefa_id = int(tarefa_id) if tarefa_id and tarefa_id.isdigit() else None
    return render(request, "painel/registro.html", {
        "agenda": agenda, "itens": services.registros(agenda, tarefa_id=tarefa_id), "tarefa_id": tarefa_id,
    })


@agenda_view
@require_POST
def avisos(request, agenda):
    """Avisos novos do Zak para esta agenda (o navegador consulta a cada minuto e mostra como notificação)."""
    return JsonResponse({"avisos": [
        {k: a[k] for k in ("tipo", "chave", "titulo", "corpo", "tarefa", "data")} for a in services.avisos_pendentes(agenda)
    ]})


# ------------------------------------------------------------------ conexões de e-mail/Drive

def _voltar_ajustes(agenda):
    return redirect("agenda_ajustes", slug=agenda.slug)


@agenda_view
@require_POST
def conexao_iniciar(request, agenda, provedor):
    if provedor not in Conexao.Provedor.values:
        raise Http404
    try:
        verificador, desafio = integracoes.novo_pkce()
        estado = secrets.token_urlsafe(24)
        destino = integracoes.url_autorizacao(provedor, request.build_absolute_uri(reverse("conexao_retorno")), estado, desafio)
    except integracoes.Erro as erro:
        messages.error(request, str(erro))
        return _voltar_ajustes(agenda)
    request.session["oauth"] = {"estado": estado, "verificador": verificador, "agenda": agenda.slug, "provedor": provedor}
    return redirect(destino)


@login_required
def conexao_retorno(request):
    """Volta do Google/Microsoft com ?code=...; confere o `state` da sessão (anti-CSRF) antes de trocar o código."""
    pendente = request.session.pop("oauth", None)
    if not pendente or not secrets.compare_digest(str(request.GET.get("state", "")), pendente["estado"]):
        messages.error(request, "A conexão expirou ou veio de outro lugar. Tente de novo.")
        return redirect("raiz")
    agenda = _agenda(request.user, pendente["agenda"])
    if not acesso.liberada(request.session, agenda):
        return redirect(f"{reverse('agenda_abrir', args=[agenda.slug])}?next={quote(reverse('agenda_ajustes', args=[agenda.slug]))}")
    if request.GET.get("error") or not request.GET.get("code"):
        messages.error(request, "A autorização foi negada ou cancelada no provedor.")
        return _voltar_ajustes(agenda)
    try:
        tokens = integracoes.trocar_codigo(pendente["provedor"], request.GET["code"],
                                           request.build_absolute_uri(reverse("conexao_retorno")), pendente["verificador"])
        conta = integracoes.descobrir_conta(pendente["provedor"], tokens["access_token"])
    except integracoes.Erro as erro:
        messages.error(request, str(erro))
        return _voltar_ajustes(agenda)
    conexao, _ = Conexao.objects.get_or_create(agenda=agenda, provedor=pendente["provedor"])
    conexao.conta, conexao.ultima_sync = conta, None
    conexao.refresh_token, conexao.access_token, conexao.expira_em = tokens["refresh_token"], tokens["access_token"], tokens["expira_em"]
    conexao.save()
    messages.info(request, f"Conectado: {conta or conexao.get_provedor_display()}. O Zak só tem acesso de leitura.")
    return _voltar_ajustes(agenda)


@agenda_view
@require_POST
def conexao_remover(request, agenda, provedor):
    Conexao.objects.filter(agenda=agenda, provedor=provedor).delete()
    messages.info(request, "Conexão removida deste app. Para revogar também no provedor, remova o acesso "
                           "em myaccount.google.com/permissions (Google) ou myapps.microsoft.com (Microsoft).")
    return _voltar_ajustes(agenda)


@agenda_view
@require_POST
def conexao_ajustar(request, agenda, provedor):
    conexao = get_object_or_404(Conexao, agenda=agenda, provedor=provedor)
    conexao.auto_criar = request.POST.get("auto_criar") == "on"
    conexao.save(update_fields=["auto_criar"])
    messages.info(request, "Preferência salva.")
    return _voltar_ajustes(agenda)


@agenda_view
@require_POST
def remetente_adicionar(request, agenda):
    padrao = request.POST.get("padrao", "").strip().lower()[:200]
    valido = padrao.startswith("@") and "." in padrao[1:] or ("@" in padrao[1:] and "." in padrao.rsplit("@", 1)[-1])
    if not valido or " " in padrao:
        messages.error(request, "Use um endereço (ana@empresa.com) ou um domínio (@empresa.com).")
    elif any(r.padrao.lower() == padrao for r in agenda.remetentes.all()):
        messages.info(request, "Esse remetente já está na lista.")
    else:
        RemetenteConfiavel.objects.create(agenda=agenda, padrao=padrao)
        messages.info(request, f"{padrao} agora pode criar tarefas por e-mail (se o e-mail for autêntico).")
    return _voltar_ajustes(agenda)


@agenda_view
@require_POST
def remetente_remover(request, agenda, pk):
    get_object_or_404(RemetenteConfiavel, pk=pk, agenda=agenda).delete()
    return _voltar_ajustes(agenda)


@agenda_view
@require_POST
def emails_sincronizar(request, agenda):
    """Lê os e-mails novos. Com X-HUD (o navegador, em segundo plano) responde JSON; do botão, volta aos Ajustes."""
    forcar = request.POST.get("forcar") == "1"
    resultado = {"criadas": [], "sugestoes": 0, "erro": None}
    for conexao in agenda.conexoes.all():
        try:
            r = emails.sincronizar(conexao, forcar=forcar)
        except integracoes.Erro as erro:
            resultado["erro"] = str(erro)
            continue
        resultado["criadas"] += r["criadas"]
        resultado["sugestoes"] += r["sugestoes"]
    if request.headers.get("X-HUD"):
        return JsonResponse(resultado)
    if resultado["erro"]:
        messages.error(request, resultado["erro"])
    messages.info(request, f"Verificação feita: {len(resultado['criadas'])} tarefa(s) criada(s), {resultado['sugestoes']} sugestão(ões).")
    return _voltar_ajustes(agenda)


@agenda_view
def sugestoes(request, agenda):
    return render(request, "painel/sugestoes.html", {
        "agenda": agenda, "pendentes": agenda.sugestoes.filter(estado=SugestaoEmail.Estado.PENDENTE),
        "recentes": agenda.sugestoes.exclude(estado=SugestaoEmail.Estado.PENDENTE)[:15]})


@agenda_view
@require_POST
def sugestao_decidir(request, agenda, pk):
    sugestao = get_object_or_404(SugestaoEmail, pk=pk, agenda=agenda)
    try:
        if request.POST.get("decisao") == "sim":
            t = emails.aprovar(sugestao, request.user)
            messages.info(request, f"Tarefa “{t.titulo}” criada.")
        else:
            emails.recusar(sugestao)
    except services.DadoInvalido as erro:
        messages.error(request, str(erro))
    return redirect("sugestoes", slug=agenda.slug)
