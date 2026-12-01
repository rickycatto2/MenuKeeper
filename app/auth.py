"""One household password for every change; reading stays open.

The password lives in HOUSEHOLD_PASSWORD. With it empty the app behaves as v1
did: anyone who can reach it may save. With it set, every non-GET request needs
a signed cookie issued by POST /api/session, or the X-Edit-Password header for
scripts and Shortcuts.

The cookie is stateless: expiry plus an HMAC keyed by the password, so changing
the password invalidates every device at once and there is no second secret to
manage.
"""
import hashlib
import hmac
import os
import time

COOKIE = 'mk_edit'
LIFETIME = 30 * 24 * 60 * 60
HEADER = 'x-edit-password'
ATTEMPTS = 10
WINDOW = 10 * 60

_failures = {}


def password():
    return os.environ.get('HOUSEHOLD_PASSWORD', '').strip()


def locked():
    return bool(password())


def _key():
    return hashlib.sha256(('menukeeper-edit:' + password()).encode()).digest()


def _sign(expiry):
    return hmac.new(_key(), str(expiry).encode(), hashlib.sha256).hexdigest()


def issue():
    expiry = int(time.time()) + LIFETIME
    return f'{expiry}.{_sign(expiry)}'


def valid(token):
    if not token or '.' not in token:
        return False
    expiry, signature = token.split('.', 1)
    if not expiry.isdigit() or int(expiry) < time.time():
        return False
    return hmac.compare_digest(signature, _sign(expiry))


def header_ok(value):
    return bool(value) and hmac.compare_digest(value.encode(), password().encode())


def correct(value):
    return hmac.compare_digest((value or '').encode(), password().encode())


def cookie(request, value, max_age=LIFETIME):
    secure = request.url.scheme == 'https' or request.headers.get('x-forwarded-proto', '').lower() == 'https'
    return {'key': COOKIE, 'value': value, 'max_age': max_age, 'httponly': True,
            'samesite': 'lax', 'secure': secure, 'path': '/'}


def _recent(host):
    now = time.time()
    kept = [stamp for stamp in _failures.get(host, []) if now - stamp < WINDOW]
    if kept:
        _failures[host] = kept
    else:
        _failures.pop(host, None)
    return kept


def throttled(host):
    return len(_recent(host)) >= ATTEMPTS


def failed(host):
    _failures[host] = _recent(host) + [time.time()]


def clear(host):
    _failures.pop(host, None)


def reset():
    """Test hook: forget every recorded failure."""
    _failures.clear()