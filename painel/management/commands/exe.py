"""Gera AgendaHUD.exe (um lançador fino) com PyInstaller. Rode no Windows onde o app será usado."""
import shutil
import subprocess
import sys
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

import lancador


def comando_pyinstaller(base, python=sys.executable):
    return [python, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--noconsole",
            "--name", "AgendaHUD", "--icon", str(base / "agenda.ico"),
            "--distpath", str(base / "dist"), "--workpath", str(base / "build"),
            "--specpath", str(base / "build"), str(base / "agenda.pyw")]


class Command(BaseCommand):
    help = "Empacota o lançador em AgendaHUD.exe (o app em si continua sendo os arquivos da pasta)."

    def handle(self, *args, **opcoes):
        base = lancador.raiz()
        if subprocess.run([sys.executable, "-m", "PyInstaller", "--version"],
                          capture_output=True).returncode != 0:
            raise CommandError("PyInstaller não instalado. Rode: .venv\\Scripts\\python.exe -m pip install pyinstaller")
        self.stdout.write("Gerando AgendaHUD.exe (alguns minutos)...")
        if subprocess.run(comando_pyinstaller(base)).returncode != 0:
            raise CommandError("PyInstaller falhou; veja a saída acima.")
        origem = base / "dist" / ("AgendaHUD.exe" if sys.platform == "win32" else "AgendaHUD")
        destino = base / ("AgendaHUD.exe" if sys.platform == "win32" else "AgendaHUD")
        shutil.copy2(origem, destino)
        shutil.rmtree(base / "build", ignore_errors=True)
        shutil.rmtree(base / "dist", ignore_errors=True)
        self.stdout.write(self.style.SUCCESS(f"Pronto: {destino}\nAgora rode 'manage.py atalho' para apontar o atalho para ele."))
