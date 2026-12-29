"""O que o chat mostra sobre cada etapa: durante o trabalho e depois dele."""

from typing import Any

from .providers import Builtin, InstallMcp, MakeFile, OpenSkill, ReadPage, UseTool

# O que aparece no chat enquanto o bot trabalha numa etapa.
STEP_LABELS = {
    "web_search": "Pesquisando na internet…",
    "web_ler_pagina": "Lendo a página…",
    "code_interpreter": "Rodando código…",
    "deep_research": "Investigando e montando o relatório…",
    "x_search": "Buscando publicações no X…",
    "generate_image": "Gerando imagem…",
    "edit_image": "Editando imagem…",
    "generate_video": "Gerando vídeo…",
    "web_search_image": "Buscando imagens…",
    "image_search": "Procurando imagens parecidas…",
    "open_skill": "Escolhendo a habilidade…",
    "make_file": "Montando o arquivo…",
    "use_tool": "Usando ferramenta…",
    "remember": "Guardando na memória…",
    "forget": "Atualizando a memória…",
    "browse": "Abrindo o navegador…",
    "check": "Conferindo os leads…",
    "subagents": "Subagentes trabalhando…",
    "think": "Pensando…",
}

# Texto do cartão quando a etapa termina.
BUILTIN_LABELS = {
    "web_search": "Pesquisei na internet.",
    "web_ler_pagina": "Li a página.",
    "code_interpreter": "Rodei código para isso.",
    "web_search_image": "Separei algumas imagens.",
    "image_search": "Procurei imagens parecidas com a sua foto.",
    "deep_research": "Concluí a pesquisa.",
    "x_search": "Pesquisei publicações no X.",
    "generate_image": "Gerei a imagem.",
    "edit_image": "Editei a imagem.",
    "generate_video": "Gerei o vídeo.",
    "subagents": "Dividi a pesquisa entre subagentes.",
}


def step_label(decision: Any) -> str | None:
    if isinstance(decision, ReadPage):
        return STEP_LABELS["web_ler_pagina"]
    if isinstance(decision, Builtin):
        return STEP_LABELS[decision.tool]
    if isinstance(decision, OpenSkill):
        return STEP_LABELS["open_skill"]
    if isinstance(decision, MakeFile):
        return STEP_LABELS["make_file"]
    if isinstance(decision, UseTool):
        return f"Usando {decision.tool}…"
    if isinstance(decision, InstallMcp):
        return f"Instalando o servidor MCP {decision.name}…"
    return None
