"""
Login attempt limits (protection against password guessing).

Two counters, both reset automatically after LOGIN_RATE_LIMIT['window_seconds']:

1. Wrong passwords for ONE username from ONE IP address (default 5).
   Counting per IP + username means an attacker elsewhere cannot lock a
   real user out of their own account.
2. Wrong passwords from ONE IP address for ANY username (default 20).
   Stops one computer from trying many usernames.

While locked, the password is not even checked, so guessing is useless.
A successful login clears counter 1.
"""

import hashlib

from django.conf import settings
from django.core.cache import caches

DEFAULTS = {'attempts_per_user': 5, 'attempts_per_ip': 20, 'window_seconds': 900, 'cache': 'default'}


def config():
    return {**DEFAULTS, **getattr(settings, 'LOGIN_RATE_LIMIT', {})}


def _cache():
    return caches[config()['cache']]


def client_ip(request):
    # REMOTE_ADDR is the address that connected to the server. The
    # X-Forwarded-For header is NOT used: anyone can fake it.
    return request.META.get('REMOTE_ADDR') or 'unknown'


def _keys(request, username):
    ip = client_ip(request)
    name = hashlib.sha256(str(username or '').strip().lower().encode()).hexdigest()[:32]
    return f'login-fail:user:{ip}:{name}', f'login-fail:ip:{ip}'


def is_locked(request, username):
    if request is None:
        return False
    cfg = config()
    user_key, ip_key = _keys(request, username)
    counts = _cache().get_many([user_key, ip_key])
    return (counts.get(user_key, 0) >= cfg['attempts_per_user']
            or counts.get(ip_key, 0) >= cfg['attempts_per_ip'])


def record_failure(request, username):
    if request is None:
        return
    cache, window = _cache(), config()['window_seconds']
    for key in _keys(request, username):
        # add() starts the counter (and its timer) only if it does not exist yet
        cache.add(key, 0, timeout=window)
        try:
            cache.incr(key)
        except ValueError:          # expired between add() and incr()
            cache.set(key, 1, timeout=window)


def reset(request, username):
    if request is None:
        return
    user_key, _ = _keys(request, username)
    _cache().delete(user_key)


def lockout_minutes():
    return max(1, round(config()['window_seconds'] / 60))
