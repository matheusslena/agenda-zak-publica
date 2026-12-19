from . import acesso, cripto


class ChavesMiddleware:
    """Coloca em uso, durante a requisição, as chaves das agendas abertas na sessão (e só nela)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        sessao = getattr(request, "session", None)
        chaves = acesso.chaves(sessao) if sessao is not None and request.user.is_authenticated else {}
        with cripto.usando(chaves):
            return self.get_response(request)
