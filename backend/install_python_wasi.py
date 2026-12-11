"""Baixa e verifica a distribuição CPython usada pelo sandbox."""

import hashlib
import shutil
import sys
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

URL = (
    "https://github.com/vmware-labs/webassembly-language-runtimes/releases/download/"
    "python/3.12.0%2B20231211-040d5a6/python-3.12.0-wasi-sdk-20.0.tar.gz"
)
CHECKSUM = "6c1cddbb69ae09e87eee2906bdc70539bff5f2969818a6f8457d4e6a6eb67d4d"


def install(destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as scratch:
        archive = Path(scratch) / "python-wasi.tar.gz"
        with urlopen(URL, timeout=60) as download, archive.open("wb") as target:
            shutil.copyfileobj(download, target)
        with archive.open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != CHECKSUM:
                raise SystemExit("Checksum da distribuição Python WASI inválido.")
        with tarfile.open(archive) as bundle:
            bundle.extractall(destination, filter="data")


if __name__ == "__main__":
    install(Path(sys.argv[1]))
