#!/usr/bin/env python3
"""Catraca do CI: o que já passou do limite não pode piorar, e o que é novo nasce no limite.

    python .github/ratchet.py            confere (é o que o CI roda)
    python .github/ratchet.py --update   grava os tetos menores depois de uma limpeza
"""

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASELINE = Path(__file__).with_name("ratchet.json")
MAX_LINES = 800
# Folga para um hotfix pequeno em arquivo grande não travar o deploy.
SLACK = 50
CONFLICT = re.compile(r"^(<{7} |>{7} )", re.MULTILINE)
# Resíduo parcial: nenhuma linha de CSS começa com esses sinais.
CSS_RESIDUE = re.compile(r"^[<>=]", re.MULTILINE)


def measure() -> tuple[dict[str, dict[str, int]], list[str]]:
    files = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT, capture_output=True, text=True, check=True,
    ).stdout.split("\0")
    counts: dict[str, dict[str, int]] = {"linhas": {}, "useEffect": {}}
    conflicts = []
    for name in sorted(filter(None, files)):
        path = ROOT / name
        if not path.is_file() or path.suffix not in {".py", ".ts", ".tsx", ".css", ".sql", ".yml", ".yaml", ".md"}:
            continue
        text = path.read_text(encoding="utf-8")
        if CONFLICT.search(text) or path.suffix == ".css" and CSS_RESIDUE.search(text):
            conflicts.append(name)
        if name.startswith(("backend/app/", "frontend/src/", "browser/", "workstation/")) and "/tests/" not in name:
            lines = text.count("\n")
            if lines > MAX_LINES:
                counts["linhas"][name] = lines
            if effects := text.count("useEffect("):
                counts["useEffect"][name] = effects
    return counts, conflicts


def main() -> None:
    counts, conflicts = measure()
    baseline = json.loads(BASELINE.read_text()) if BASELINE.exists() else None
    if "--update" in sys.argv:
        counts["linhas"] = {name: -(-lines // SLACK) * SLACK for name, lines in counts["linhas"].items()}
        if baseline:
            # Só desce: subir um teto é decisão de gente, editando o ratchet.json no PR.
            counts = {
                rule: {name: min(value, baseline[rule].get(name, value)) for name, value in found.items()
                       if name in baseline[rule]}
                for rule, found in counts.items()
            }
        BASELINE.write_text(json.dumps(counts, indent=2, ensure_ascii=False) + "\n")
        return
    assert baseline is not None, "Falta .github/ratchet.json"
    errors = [f"{name}: sobrou marcador de conflito do git." for name in conflicts]
    for name, lines in counts["linhas"].items():
        limit = baseline["linhas"].get(name, MAX_LINES)
        if lines > limit:
            errors.append(
                f"{name}: {lines} linhas, teto {limit}. Ponha o código novo em um módulo próprio "
                "(rotas novas: um APIRouter em arquivo separado)."
            )
    for name, effects in counts["useEffect"].items():
        limit = baseline["useEffect"].get(name, 0)
        if effects > limit:
            errors.append(
                f"{name}: {effects} useEffect, teto {limit}. Calcule no render, trate no evento ou use key "
                "para reiniciar estado. Para assinar algo externo, use useSyncExternalStore."
            )
    if errors:
        sys.exit("\n".join(errors))
    print("Catraca ok.")


if __name__ == "__main__":
    main()
