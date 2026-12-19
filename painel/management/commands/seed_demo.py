from datetime import time, timedelta
from functools import partial

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.utils import timezone

from painel import cripto, services
from painel.models import Playbook, RegraRecorrente, Status, Tarefa

DIAS = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]


class Command(BaseCommand):
    help = "Cria um usuário de demonstração com playbooks, regras e tarefas de exemplo."

    def add_arguments(self, parser):
        parser.add_argument("--usuario", default="demo")
        parser.add_argument("--senha", default="demo12345", help="Só para uso local.")
        parser.add_argument("--senha-agenda", default="agenda12345", help="Senha das duas agendas (só para uso local).")

    def handle(self, *args, usuario, senha, senha_agenda, **opcoes):
        User = get_user_model()
        dono, criado = User.objects.get_or_create(username=usuario, defaults={"first_name": usuario.capitalize()})
        if criado:
            dono.set_password(senha)
            dono.save()
        if Tarefa.objects.filter(dono=dono).exists():
            self.stdout.write(f"Usuário '{usuario}' já tem tarefas; nada foi criado.")
            return

        agendas = services.garantir_agendas(dono)
        chaves = {}
        for agenda in agendas.values():
            chaves[agenda.pk] = (services.obter_chave(agenda, senha_agenda) if agenda.tem_senha
                                 else services.configurar_senha(agenda, senha_agenda))
        # Tudo o que o seed cria vai cifrado, como no uso normal.
        with cripto.usando(chaves):
            self._criar(dono, agendas["trabalho"], agendas["pessoal"])
        self.stdout.write(self.style.SUCCESS(
            f"Dados de demonstração criados para '{usuario}'"
            + (f" (usuário {usuario}, senha {senha}; senha das duas agendas: {senha_agenda})." if criado else ".")
        ))

    def _criar(self, dono, trabalho, pessoal):
        criar_trabalho = partial(services.criar_tarefa, agenda=trabalho)
        hoje = timezone.localdate()

        inventario = Playbook.objects.create(
            dono=dono, agenda=trabalho,
            titulo="Inventário do almoxarifado",
            resumo="Conferir o material guardado e registrar as diferenças.",
            passos="\n".join([
                "Separar a lista de itens",
                "Contar o que está nas prateleiras",
                "Comparar com o registro anterior",
                "Anotar as diferenças",
                "Atualizar a lista geral",
            ]),
            dicas="Registre cada diferença como pendência, com o nome de quem vai verificar.",
        )
        atendimento = Playbook.objects.create(
            dono=dono, agenda=trabalho,
            titulo="Retorno semanal a clientes",
            resumo="Responder quem entrou em contato durante a semana.",
            passos="\n".join([
                "Listar os contatos sem resposta",
                "Responder os mais antigos primeiro",
                "Registrar o que ficou combinado",
                "Agendar o próximo retorno",
            ]),
            dicas="Mensagens curtas e com um próximo passo claro costumam ter mais resposta.",
        )
        relatorio = Playbook.objects.create(
            dono=dono, agenda=trabalho,
            titulo="Relatório do período",
            resumo="Juntar os números do período e enviar o resumo.",
            passos="\n".join([
                "Definir o período",
                "Reunir os lançamentos",
                "Conferir os totais",
                "Enviar o resumo",
            ]),
            dicas="Confira se todos os lançamentos do período já entraram antes de fechar.",
        )

        # Rotinas: a de retorno cai em hoje para mostrar a geração automática.
        RegraRecorrente.objects.create(
            dono=dono, agenda=trabalho, titulo="Fazer o inventário", playbook=inventario,
            rrule="FREQ=WEEKLY;BYDAY=FR", hora=time(14, 0), inicio=hoje,
        )
        RegraRecorrente.objects.create(
            dono=dono, agenda=trabalho, titulo="Retornar os contatos da semana", playbook=atendimento,
            rrule=f"FREQ=WEEKLY;BYDAY={DIAS[hoje.weekday()]}", inicio=hoje,
        )

        # Atrasada, sem pendências.
        criar_trabalho(dono, "Responder os e-mails parados", hoje - timedelta(days=2),
                              playbook=None, motivo="exemplo")

        # Concluída com pendências abertas: vira "Com pendências" pela regra do painel.
        conferencia = criar_trabalho(dono, "Fazer o inventário", hoje - timedelta(days=3),
                                            playbook=inventario, hora=time(14, 0), motivo="exemplo")
        conferencia.passos_feitos = [0, 1, 2]
        conferencia.save(update_fields=["passos_feitos"])
        services.mudar_status(conferencia, Status.EM_ANDAMENTO, motivo="exemplo")
        services.adicionar_pendencia(conferencia, "Confirmar a contagem do depósito",
                                     "Equipe do depósito", hoje - timedelta(days=1))
        services.adicionar_pendencia(conferencia, "Revisar as diferenças", "Eu", hoje + timedelta(days=1))
        feita = services.adicionar_pendencia(conferencia, "Pedir a lista atualizada",
                                             "Ana", hoje - timedelta(days=2))
        services.resolver_pendencia(feita)
        services.mudar_status(conferencia, Status.RESOLVIDA, motivo="exemplo")

        # Hoje: uma a fazer, uma em andamento e uma já resolvida.
        criar_trabalho(dono, "Fechar o relatório do período", hoje,
                              playbook=relatorio, motivo="exemplo")
        andamento = criar_trabalho(dono, "Atualizar a lista geral", hoje, motivo="exemplo")
        services.mudar_status(andamento, Status.EM_ANDAMENTO, motivo="exemplo")
        pronta = criar_trabalho(dono, "Enviar o resumo da semana passada", hoje, motivo="exemplo")
        services.mudar_status(pronta, Status.RESOLVIDA, motivo="exemplo")

        # Tarefas que se relacionam, para as sinapses aparecerem: mesmo procedimento (retorno)
        # e mesmo responsável (equipe do depósito).
        criar_trabalho(dono, "Revisar quem não respondeu", hoje, playbook=atendimento, motivo="exemplo")
        recontagem = criar_trabalho(dono, "Pedir recontagem ao depósito", hoje, motivo="exemplo")
        services.adicionar_pendencia(recontagem, "Aguardar a resposta", "Equipe do depósito", hoje + timedelta(days=2))

        # Agenda pessoal: bem separada do trabalho.
        RegraRecorrente.objects.create(
            dono=dono, agenda=pessoal, titulo="Tomar a vitamina", rrule="FREQ=DAILY", hora=time(8, 0), inicio=hoje,
        )
        services.criar_tarefa(dono, agenda=pessoal, titulo="Marcar o dentista", data=hoje - timedelta(days=1), motivo="exemplo")
        services.criar_tarefa(dono, agenda=pessoal, titulo="Treino de pernas", data=hoje, motivo="exemplo")
        mercado = services.criar_tarefa(dono, agenda=pessoal, titulo="Compras do mês", data=hoje, motivo="exemplo")
        services.adicionar_pendencia(mercado, "Comprar o presente da Sônia", "Eu", hoje + timedelta(days=3))
        services.mudar_status(mercado, Status.RESOLVIDA, motivo="exemplo")
