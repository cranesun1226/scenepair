import base64
import hashlib
import hmac

from cryptography.fernet import Fernet
from django.conf import settings


def _fernet():
    material = settings.BILLING_ENCRYPTION_KEY
    if not material and settings.DEBUG:
        material = f"billing-test:{settings.SECRET_KEY}"
    if not material:
        raise ValueError("BILLING_ENCRYPTION_KEY_REQUIRED")
    key = base64.urlsafe_b64encode(hashlib.sha256(material.encode()).digest())
    return Fernet(key)


def encrypt_payment_key(value):
    return _fernet().encrypt(value.encode()).decode()


def decrypt_payment_key(value):
    return _fernet().decrypt(value.encode()).decode()


def payment_key_hash(value):
    return hmac.new(settings.SECRET_KEY.encode(), f"billing:{value}".encode(), hashlib.sha256).hexdigest()
