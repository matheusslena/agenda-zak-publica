"""Ponto de entrada do Agenda HUD (duplo clique, atalho ou AgendaHUD.exe).

Carrega lancador.py do disco, não de dentro do .exe: assim atualizar o projeto (copiar por cima)
atualiza também o comportamento do .exe, sem precisar reconstruí-lo.
"""
import importlib.util
import sys
from pathlib import Path

# Módulos que o lancador.py usa: listados aqui para o PyInstaller embutir a biblioteca padrão necessária.
import ctypes, json, os, socket, subprocess, time, urllib.error, urllib.request, webbrowser  # noqa: E401,F401
try:  # opcional: só serve à caixinha de "rodando" quando não há Edge/Chrome
    import tkinter, tkinter.ttk  # noqa: F401
except ImportError:
    pass


def _pasta():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def _carregar():
    caminho = _pasta() / "lancador.py"
    spec = importlib.util.spec_from_file_location("lancador", caminho)
    modulo = importlib.util.module_from_spec(spec)
    sys.modules["lancador"] = modulo
    spec.loader.exec_module(modulo)
    return modulo


if __name__ == "__main__":
    _carregar().principal()
