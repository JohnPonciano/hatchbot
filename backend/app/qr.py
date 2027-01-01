"""QR code em SVG, pronto para <img>."""

from functools import lru_cache

import segno


@lru_cache(maxsize=256)
def image(text: str) -> str:
    return segno.make(text, error="m", micro=False).svg_data_uri(scale=4, border=2, light="#fff")
