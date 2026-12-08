import hashlib
import hmac
import os
import secrets


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    return f"{salt}:{password_key(password, salt)}"


def password_key(password: str, salt: str) -> str:
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()


def verify_password(password: str, stored: str) -> bool:
    salt, digest = stored.split(":", 1)
    return hmac.compare_digest(password_key(password, salt), digest)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def demo_mode() -> bool:
    return os.getenv("DOT_DEMO_MODE", "1") == "1"
