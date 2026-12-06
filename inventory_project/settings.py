
import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------------------
# Environment variables
# ---------------------------------------------------------------------------
# Secret or server-specific values come from environment variables, never
# from this file. For convenience they can also be put in a file named
# ".env" next to manage.py (see ".env.example"). A real environment
# variable always wins over the .env file. Never share or commit .env.

def _read_env_file(path):
    if not path.exists():
        return
    for line in path.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_read_env_file(BASE_DIR / '.env')


def env_bool(name, default=False):
    value = os.environ.get(name)
    if value is None or value.strip() == '':
        return default
    return value.strip().lower() in ('1', 'true', 'yes', 'on')


def env_int(name, default):
    value = os.environ.get(name, '').strip()
    return int(value) if value else default


def env_list(name, default=()):
    value = os.environ.get(name, '').strip()
    if not value:
        return list(default)
    return [item.strip() for item in value.split(',') if item.strip()]


# ---------------------------------------------------------------------------
# Core security settings
# ---------------------------------------------------------------------------

# DEBUG shows detailed error pages. It must be OFF on a real server.
# It is OFF unless DJANGO_DEBUG=True is set (your local .env sets it).
DEBUG = env_bool('DJANGO_DEBUG', default=False)

# The secret key signs logins and forms. In production it MUST come from
# the DJANGO_SECRET_KEY environment variable and must be long and random.
SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY', '')
if not SECRET_KEY:
    if DEBUG:
        # Public placeholder for local development only (your real local key is
        # in .env). It is never used when DEBUG is off.
        SECRET_KEY = 'django-insecure-local-development-only-not-secret'
    else:
        raise ImproperlyConfigured(
            'DJANGO_SECRET_KEY is not set. Set it as an environment variable '
            '(or in .env) before running with DJANGO_DEBUG=False.'
        )

# Website names this app may be served under, e.g. "shop.example.com".
ALLOWED_HOSTS = env_list('DJANGO_ALLOWED_HOSTS', ['127.0.0.1', 'localhost'])

# Full https:// addresses allowed to send forms (needed behind some proxies),
# e.g. "https://shop.example.com".
CSRF_TRUSTED_ORIGINS = env_list('DJANGO_CSRF_TRUSTED_ORIGINS')

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',

    'accounts',
    'products',
    'inventory',
    'sales',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    # Every page needs login, except pages marked as public (like the login page)
    'django.contrib.auth.middleware.LoginRequiredMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'inventory_project.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'accounts.context_processors.user_role',
            ],
        },
    },
]

WSGI_APPLICATION = 'inventory_project.wsgi.application'

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        # Normally db.sqlite3. Set DJANGO_DB_PATH to use another file,
        # e.g. a copy for safe browser testing.
        'NAME': BASE_DIR / os.environ.get('DJANGO_DB_PATH', 'db.sqlite3'),
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]

LANGUAGE_CODE = 'en-us'

TIME_ZONE = 'Asia/Kolkata'

USE_I18N = True

USE_TZ = True

STATIC_URL = 'static/'

STATICFILES_DIRS = [
    BASE_DIR / 'static',
]

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Login / Logout

LOGIN_URL = 'login'

LOGIN_REDIRECT_URL = 'product_dashboard'

LOGOUT_REDIRECT_URL = 'login'

# Sales / Invoices
# Edit these with your real business details. They appear on every invoice.

BUSINESS_DETAILS = {
    'name': 'Inventory Management',
    'address': 'Your business address',
    'phone': 'Phone: +91 00000 00000',
    'email': 'Email: sales@example.com',
    'tax_id': '',   # e.g. your GSTIN; leave empty to hide it
    'footer': 'Thank you for your business!',
}

# Tax added to every sale, in percent (e.g. 18 for 18% GST).
# 0 means no tax is added.
SALES_TAX_RATE = 0

# Font used in invoice PDFs. It must contain English, ₹ and the Indian
# scripts you need. "Nirmala UI" comes with Windows 10/11. On a Linux
# server, point these at e.g. NotoSansDevanagari-Regular.ttf / -Bold.ttf.
# 'index' picks the face inside a .ttc collection file (0 = regular, 1 = bold).
_WINDOWS_FONTS = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts'

INVOICE_PDF_FONTS = {
    'regular': {'path': os.environ.get('INVOICE_PDF_FONT', _WINDOWS_FONTS / 'Nirmala.ttc'), 'index': 0},
    'bold': {'path': os.environ.get('INVOICE_PDF_FONT_BOLD', _WINDOWS_FONTS / 'Nirmala.ttc'), 'index': 1},
}


# ---------------------------------------------------------------------------
# Cookies, sessions and CSRF (apply everywhere)
# ---------------------------------------------------------------------------

SESSION_COOKIE_HTTPONLY = True          # JavaScript cannot read the login cookie
SESSION_COOKIE_SAMESITE = 'Lax'         # other websites cannot send it with their forms
CSRF_COOKIE_SAMESITE = 'Lax'
# Log users out after this many seconds (default 12 hours).
SESSION_COOKIE_AGE = env_int('DJANGO_SESSION_COOKIE_AGE', 60 * 60 * 12)

X_FRAME_OPTIONS = 'DENY'                # no other site may show these pages in a frame
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = 'same-origin'

# Where "python manage.py collectstatic" copies CSS/JS for a real web server.
STATIC_ROOT = BASE_DIR / 'staticfiles'


# ---------------------------------------------------------------------------
# HTTPS (only when DEBUG is off, i.e. on a real server)
# ---------------------------------------------------------------------------

if not DEBUG:
    # Send all http:// visits to https://
    SECURE_SSL_REDIRECT = env_bool('DJANGO_SECURE_SSL_REDIRECT', True)
    # Cookies are only sent over https
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    # HSTS: browsers remember to use https only. Start small (1 hour);
    # after you confirm https works everywhere, raise to 31536000 (1 year).
    SECURE_HSTS_SECONDS = env_int('DJANGO_SECURE_HSTS_SECONDS', 3600)
    SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool('DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS', False)
    SECURE_HSTS_PRELOAD = env_bool('DJANGO_SECURE_HSTS_PRELOAD', False)
    # Only if a proxy (nginx, a hosting platform) handles https in front of Django
    # and sets the X-Forwarded-Proto header. Wrongly enabling it is a security hole.
    if env_bool('DJANGO_BEHIND_HTTPS_PROXY', False):
        SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')


# ---------------------------------------------------------------------------
# Login attempt limits (see accounts/ratelimit.py)
# ---------------------------------------------------------------------------

AUTHENTICATION_BACKENDS = [
    # Django's normal username/password check, plus the attempt limits below.
    # Also protects the /admin/ login page.
    'accounts.backends.RateLimitedModelBackend',
]

LOGIN_RATE_LIMIT = {
    # Wrong passwords allowed for one username from one computer (IP address)
    'attempts_per_user': env_int('LOGIN_ATTEMPTS_PER_USER', 5),
    # Wrong passwords allowed from one IP address, for any usernames
    'attempts_per_ip': env_int('LOGIN_ATTEMPTS_PER_IP', 20),
    # How long (seconds) the counting lasts and the lock stays
    'window_seconds': env_int('LOGIN_LOCKOUT_SECONDS', 15 * 60),
    'cache': 'login_attempts',
}

CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
    },
    # Counts failed logins. Memory cache = fine for one server process.
    # With several processes/servers use a shared cache (database or Redis).
    'login_attempts': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        'LOCATION': 'login-attempts',
    },
}
