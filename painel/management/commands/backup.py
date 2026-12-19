"""Cópia consistente do banco (mesmo com o servidor rodando), guardando as mais recentes."""
import sqlite3
from datetime import datetime

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection


class Command(BaseCommand):
    help = "Copia o banco SQLite para a pasta backups/ e mantém só as cópias mais recentes."

    def add_arguments(self, parser):
        parser.add_argument("--pasta", default=str(settings.BASE_DIR / "backups"))
        parser.add_argument("--manter", type=int, default=30)

    def handle(self, *args, pasta, manter, **opcoes):
        banco = connection.settings_dict
        if "sqlite3" not in banco["ENGINE"]:
            raise CommandError("O backup embutido só cobre SQLite.")
        from pathlib import Path
        destino = Path(pasta)
        destino.mkdir(parents=True, exist_ok=True)
        arquivo = destino / f"db-{datetime.now():%Y%m%d-%H%M%S}.sqlite3"
        connection.ensure_connection()
        origem = connection.connection  # a própria conexão do Django (não fechamos)
        copia = sqlite3.connect(str(arquivo))
        try:
            origem.backup(copia)  # API de backup do SQLite: consistente mesmo com escritas em andamento
        finally:
            copia.close()
        antigos = sorted(destino.glob("db-*.sqlite3"))[:-manter] if manter > 0 else []
        for velho in antigos:
            velho.unlink()
        self.stdout.write(f"Backup salvo em {arquivo} ({len(antigos)} antigo(s) removido(s)).")
