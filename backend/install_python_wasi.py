"""Baixa e verifica a distribuição CPython usada pelo sandbox."""

import argparse
import hashlib
import importlib.util
import shutil
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

URL = (
    "https://github.com/vmware-labs/webassembly-language-runtimes/releases/download/"
    "python/3.12.0%2B20231211-040d5a6/python-3.12.0-wasi-sdk-20.0.tar.gz"
)
CHECKSUM = "6c1cddbb69ae09e87eee2906bdc70539bff5f2969818a6f8457d4e6a6eb67d4d"
PACKAGES = ("openpyxl", "et_xmlfile", "pypdf", "defusedxml")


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


def install_packages(destination: Path) -> None:
    packages = destination / "packages"
    packages.mkdir(parents=True, exist_ok=True)
    for name in PACKAGES:
        module = importlib.util.find_spec(name)
        if module is None or module.origin is None:
            raise SystemExit(f"Pacote do sandbox indisponível: {name}.")
        shutil.copytree(Path(module.origin).parent, packages / name, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("destination", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--runtime-only", action="store_true")
    mode.add_argument("--packages-only", action="store_true")
    args = parser.parse_args()
    if not args.packages_only:
        install(args.destination)
    if not args.runtime_only:
        install_packages(args.destination)
