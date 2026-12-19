import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _carregar_env(caminho):
    """Lê hud.env (linhas CHAVE=valor) sem sobrescrever variáveis já definidas no ambiente."""
    if not caminho.exists():
        return
    for linha in caminho.read_text(encoding="utf-8-sig").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        chave, valor = linha.split("=", 1)
        valor = valor.strip().strip('"').strip("'")
        if valor:  # linha em branco (ex.: chave da API ainda não colada) não conta como definida
            os.environ.setdefault(chave.strip(), valor)


_carregar_env(BASE_DIR / "hud.env")

# Em produção: defina HUD_SECRET_KEY, HUD_DEBUG=0 e HUD_ALLOWED_HOSTS.
SECRET_KEY = os.environ.get("HUD_SECRET_KEY", "dev-inseguro-troque-em-producao")
DEBUG = os.environ.get("HUD_DEBUG", "1") == "1"
ALLOWED_HOSTS = os.environ.get("HUD_ALLOWED_HOSTS", "localhost,127.0.0.1,testserver").split(",")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "painel",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "painel.middleware.ChavesMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "hud.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "painel.contexto.versao_estatica",
            ],
        },
    },
]

WSGI_APPLICATION = "hud.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
]

LANGUAGE_CODE = "pt-br"
TIME_ZONE = "America/Sao_Paulo"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "raiz"

# Minutos sem usar até uma agenda trancar sozinha.
HUD_TRAVA_MINUTOS = int(os.environ.get("HUD_TRAVA_MINUTOS", "15"))
LOGOUT_REDIRECT_URL = "login"

# ---- IA (opcional). Sem a chave, o chat mostra como configurar e o resto do app funciona normalmente.
HUD_ANTHROPIC_API_KEY = os.environ.get("HUD_ANTHROPIC_API_KEY", "")
HUD_IA_MODELO = os.environ.get("HUD_IA_MODELO", "claude-haiku-5-5")
HUD_IA_MAX_PASSOS = int(os.environ.get("HUD_IA_MAX_PASSOS", "6"))      # voltas de ferramenta por mensagem
HUD_IA_MAX_TOKENS = int(os.environ.get("HUD_IA_MAX_TOKENS", "1500"))   # resposta máxima por chamada
HUD_IA_LIMITE_DIARIO = int(os.environ.get("HUD_IA_LIMITE_DIARIO", "150"))  # chamadas à API por dia e por usuário

# Conexões de e-mail/Drive (somente leitura). Cada uma só liga depois que você cria o app no Google/Azure (veja o README).
HUD_GOOGLE_CLIENT_ID = os.environ.get("HUD_GOOGLE_CLIENT_ID", "")
HUD_GOOGLE_CLIENT_SECRET = os.environ.get("HUD_GOOGLE_CLIENT_SECRET", "")
HUD_MS_CLIENT_ID = os.environ.get("HUD_MS_CLIENT_ID", "")
HUD_MS_CLIENT_SECRET = os.environ.get("HUD_MS_CLIENT_SECRET", "")   # opcional (app "público" com PKCE não usa)
HUD_MS_TENANT = os.environ.get("HUD_MS_TENANT", "organizations")     # ou o ID/domínio do diretório da empresa
HUD_EMAIL_LIMITE_DIARIO = int(os.environ.get("HUD_EMAIL_LIMITE_DIARIO", "40"))  # e-mails interpretados pela IA por dia
