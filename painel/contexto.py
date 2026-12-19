from pathlib import Path

_STATIC = Path(__file__).resolve().parent / "static"


def versao_estatica(request):
    """Número que muda quando CSS/JS mudam: vai na URL (?v=) e força o navegador a baixar de novo.

    Calculado a cada requisição (poucos arquivos): em desenvolvimento, editar um arquivo já basta.
    """
    try:
        v = max(int(p.stat().st_mtime) for p in _STATIC.rglob("*") if p.is_file())
    except (OSError, ValueError):
        v = 0
    return {"versao_estatica": v}
