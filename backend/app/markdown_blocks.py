"""O markdown que os bots escrevem, em blocos, para virar Word, PDF, planilha e slides."""

import re
from collections.abc import Iterator
from typing import Any

TABLE_ROW = re.compile(r"^\s*\|(.*)\|\s*$")
TABLE_RULE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
BULLET = re.compile(r"^(\s*)[-*•]\s+(.*)$")
NUMBERED = re.compile(r"^(\s*)\d{1,3}[.)]\s+(.*)$")
BOLD = re.compile(r"\*\*(.+?)\*\*")
LINK = re.compile(r"(?<!!)\[([^\]\n]+)\]\((https?://[^\s)]+)\)")
CHECKBOX = re.compile(r"^\[([ xX])\]\s+")
FENCE = re.compile(r"^\s*(```+|~~~+)")


def inline(text: str) -> str:
    """Link vira "nome (endereço)" e tarefa vira caixinha: fora do chat, a sintaxe do markdown sobra."""
    text = LINK.sub(lambda link: link[1] if link[1] == link[2] else f"{link[1]} ({link[2]})", text)
    return CHECKBOX.sub(lambda box: "☐ " if box[1] == " " else "☑ ", text)


def blocks(text: str) -> Iterator[tuple[str, Any]]:
    """O markdown do bot em blocos: ("heading", (nível, texto)), ("bullet", (nível, texto)),
    ("number", (nível, texto)), ("table", linhas), ("text", parágrafo), ("quote", parágrafo), ("code", trecho) e ("break", None)."""
    lines = text.replace("\r\n", "\n").split("\n")
    index = 0
    paragraph: list[str] = []

    def flush() -> Iterator[tuple[str, Any]]:
        if paragraph:
            yield "text", inline(" ".join(part.strip() for part in paragraph))
            paragraph.clear()

    while index < len(lines):
        line = lines[index]
        if fence := FENCE.match(line):
            yield from flush()
            code: list[str] = []
            index += 1
            while index < len(lines) and not lines[index].strip().startswith(fence[1]):
                code.append(lines[index])
                index += 1
            index += 1
            if code:
                yield "code", "\n".join(code)
            continue
        if TABLE_ROW.match(line):
            yield from flush()
            rows: list[list[str]] = []
            while index < len(lines) and TABLE_ROW.match(lines[index]):
                if not TABLE_RULE.match(lines[index]):
                    inner = TABLE_ROW.match(lines[index])
                    assert inner is not None
                    rows.append([inline(cell.strip()) for cell in inner.group(1).split("|")])
                index += 1
            if rows:
                yield "table", rows
            continue
        stripped = line.strip()
        heading = HEADING.match(stripped)
        bullet = BULLET.match(line)
        numbered = NUMBERED.match(line)
        if not stripped:
            yield from flush()
        elif stripped in ("---", "***", "___"):
            yield from flush()
            yield "break", None
        elif stripped.startswith("> ") and not paragraph:
            yield "quote", inline(stripped[2:].strip())
        elif heading:
            yield from flush()
            yield "heading", (len(heading.group(1)), inline(heading.group(2).strip()))
        elif bullet:
            yield from flush()
            yield "bullet", (min(len(bullet.group(1)) // 2, 3), inline(bullet.group(2).strip()))
        elif numbered:
            yield from flush()
            yield "number", (min(len(numbered.group(1)) // 2, 3), inline(numbered.group(2).strip()))
        else:
            paragraph.append(line)
        index += 1
    yield from flush()


def plain(text: str) -> str:
    return BOLD.sub(r"\1", text)
