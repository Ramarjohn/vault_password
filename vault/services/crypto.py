import base64
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from cryptography.fernet import Fernet, InvalidToken


def _get_key() -> bytes:
    key = settings.VAULT_ENCRYPTION_KEY
    if not key:
        raise ImproperlyConfigured('VAULT_ENCRYPTION_KEY is not set.')
    if isinstance(key, str):
        key_bytes = key.encode('utf-8')
    else:
        key_bytes = key
    try:
        base64.urlsafe_b64decode(key_bytes)
    except Exception as exc:
        raise ImproperlyConfigured('VAULT_ENCRYPTION_KEY must be a valid Fernet key.') from exc
    return key_bytes


def get_fernet() -> Fernet:
    return Fernet(_get_key())


def encrypt(plaintext: str) -> str:
    if plaintext is None:
        raise ValueError('Password must not be null.')
    token = get_fernet().encrypt(plaintext.encode('utf-8'))
    return token.decode('utf-8')


def decrypt(token: str) -> str:
    if not token:
        raise ValueError('Encrypted password missing.')
    try:
        value = get_fernet().decrypt(token.encode('utf-8'))
    except InvalidToken as exc:
        raise ValueError('Invalid encryption token.') from exc
    return value.decode('utf-8')
