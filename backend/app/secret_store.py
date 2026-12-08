import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from cryptography.fernet import Fernet, InvalidToken

from .providers import ProviderError


def key_path() -> Path:
    return Path(os.getenv("DOT_INTEGRATIONS_KEY_FILE", ".dot-secrets/integrations.key"))


def initialize_key() -> None:
    path = key_path()
    if path.exists():
        return
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        temporary_path = Path(temp.name)
        temp.write(Fernet.generate_key())
    try:
        path.hardlink_to(temporary_path)
    except FileExistsError:
        # A concurrent bootstrap already initialized the volume.
        pass
    finally:
        temporary_path.unlink(missing_ok=True)


def cipher() -> Fernet:
    try:
        return Fernet(key_path().read_bytes().strip())
    except (OSError, ValueError) as exc:
        raise ProviderError(
            "O cofre de chaves está indisponível. Verifique o serviço bootstrap."
        ) from exc


def encrypt_key(scope: str, key: str) -> str:
    return cipher().encrypt(f"{scope}:{key}".encode()).decode("ascii")


def decrypt_key(scope: str, encrypted_key: str) -> str:
    try:
        decrypted = cipher().decrypt(encrypted_key.encode("ascii")).decode()
    except (InvalidToken, UnicodeError) as exc:
        raise ProviderError("A chave salva não pôde ser lida. Cadastre-a novamente.") from exc
    prefix = f"{scope}:"
    if not decrypted.startswith(prefix):
        raise ProviderError("A chave salva não pôde ser lida. Cadastre-a novamente.")
    return decrypted.removeprefix(prefix)
