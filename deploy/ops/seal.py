"""Streaming authenticated backups. Only the recovery public key belongs on the host."""

import base64
import hashlib
import json
import os
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

MAGIC = b"PORTURUN-BACKUP-1\n"
CHUNK = 1024 * 1024


def oaep():
    return padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None)


def generate(private_path, public_path):
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    private = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption())
    with open(private_path, "xb") as target:
        os.chmod(private_path, 0o600)
        target.write(private)
    Path(public_path).write_bytes(key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))


def digest(path):
    result = hashlib.sha256()
    with open(path, "rb") as source:
        while chunk := source.read(CHUNK):
            result.update(chunk)
    return result.hexdigest()


def encrypt(source_path, destination_path, public_path, key_id=""):
    public = serialization.load_pem_public_key(Path(public_path).read_bytes())
    key, nonce = os.urandom(32), os.urandom(12)
    header = MAGIC + json.dumps({
        "key": base64.b64encode(public.encrypt(key, oaep())).decode(),
        "nonce": base64.b64encode(nonce).decode(),
        "key_id": key_id,
    }, sort_keys=True).encode() + b"\n"
    cipher = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
    cipher.authenticate_additional_data(header)
    with open(source_path, "rb") as source, open(destination_path, "xb") as target:
        os.chmod(destination_path, 0o600)
        target.write(header)
        while chunk := source.read(CHUNK):
            target.write(cipher.update(chunk))
        target.write(cipher.finalize())
        target.write(cipher.tag)


def decrypt(source_path, destination_path, private_path):
    """Publish plaintext only after GCM authentication succeeds; remove partial output on error."""
    temporary = str(destination_path) + ".partial"
    if Path(destination_path).exists() or Path(temporary).exists():
        raise FileExistsError("Recovery output already exists")
    try:
        with open(source_path, "rb") as source:
            if source.readline() != MAGIC:
                raise ValueError("Unsupported backup format")
            encoded = source.readline(4097)
            if len(encoded) > 4096 or not encoded.endswith(b"\n"):
                raise ValueError("Invalid backup header")
            header = json.loads(encoded)
            wrapped = base64.b64decode(header["key"], validate=True)
            if str(private_path) == "kms":
                import boto3
                from botocore.config import Config
                key_id = header["key_id"]
                parts = key_id.split(":")
                if len(parts) != 6 or parts[2] != "kms" or not parts[5].startswith("key/"):
                    raise ValueError("Invalid recovery key")
                kms = boto3.client("kms", region_name=parts[3],
                                   config=Config(connect_timeout=5, read_timeout=10,
                                                 retries={"max_attempts": 2, "mode": "standard"}))
                key = kms.decrypt(KeyId=key_id, CiphertextBlob=wrapped,
                                  EncryptionAlgorithm="RSAES_OAEP_SHA_256")["Plaintext"]
            else:
                private = serialization.load_pem_private_key(Path(private_path).read_bytes(), password=None)
                key = private.decrypt(wrapped, oaep())
            nonce = base64.b64decode(header["nonce"], validate=True)
            beginning = source.tell()
            source.seek(-16, 2)
            ending, tag = source.tell(), source.read(16)
            if ending < beginning:
                raise ValueError("Truncated backup")
            source.seek(beginning)
            cipher = Cipher(algorithms.AES(key), modes.GCM(nonce, tag)).decryptor()
            cipher.authenticate_additional_data(MAGIC + encoded)
            with open(temporary, "xb") as target:
                os.chmod(temporary, 0o600)
                remaining = ending - beginning
                while remaining:
                    chunk = source.read(min(CHUNK, remaining))
                    if not chunk:
                        raise ValueError("Truncated backup")
                    target.write(cipher.update(chunk))
                    remaining -= len(chunk)
                target.write(cipher.finalize())
        os.rename(temporary, destination_path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
