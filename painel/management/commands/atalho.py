"""Cria o atalho "Agenda HUD" (janela própria) na Área de Trabalho."""
from django.core.management.base import BaseCommand, CommandError

import lancador


class Command(BaseCommand):
    help = "Cria o atalho do Agenda HUD na Área de Trabalho (e, com --inicio, na inicialização do Windows)."

    def add_arguments(self, parser):
        parser.add_argument("--inicio", action="store_true",
                            help="também abre o Agenda HUD automaticamente ao entrar no Windows")
        parser.add_argument("--sem-desktop", action="store_true", help="não criar na Área de Trabalho")

    def handle(self, *args, inicio, sem_desktop, **opcoes):
        try:
            criados = lancador.criar_atalhos(lancador.raiz(), area_de_trabalho=not sem_desktop, inicio=inicio)
        except (RuntimeError, OSError) as erro:
            raise CommandError(str(erro))
        for c in criados:
            self.stdout.write(self.style.SUCCESS(f"Atalho criado: {c}"))
