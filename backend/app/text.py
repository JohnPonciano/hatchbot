"""Texto comparável: sem acento e em minúsculas."""

import unicodedata


def normalize(value: str) -> str:
    return "".join(
        char for char in unicodedata.normalize("NFKD", value.casefold()) if not unicodedata.combining(char)
    )
