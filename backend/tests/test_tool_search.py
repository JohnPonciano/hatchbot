"""Ferramentas MCP além do limite esperam atrás de search_tools (padrão OpenBot)."""

from app.jobs import SEARCH_SERVER, describe_specs, search_specs, search_tools_spec, split_mcp_tools
from app.providers import ToolSpec


def _spec(i: int) -> ToolSpec:
    return ToolSpec(server=f"Srv {i}", name=f"tool_{i}", description=f"Descrição {i}",
                    read_only=i % 2 == 0)


def test_split_defers_only_beyond_the_limit():
    specs = [_spec(i) for i in range(8)]
    visible, deferred = split_mcp_tools(specs)
    assert visible == specs and deferred == []

    specs = [_spec(i) for i in range(20)]
    visible, deferred = split_mcp_tools(specs)
    assert [spec.name for spec in visible] == [f"tool_{i}" for i in range(8)]
    assert [spec.name for spec in deferred] == [f"tool_{i}" for i in range(8, 20)]
    assert search_tools_spec().server == SEARCH_SERVER


def test_search_matches_words_and_describes_for_the_model():
    deferred = [
        ToolSpec(server="Notas", name="criar_nota", description="Cria uma nota fiscal eletrônica",
                 input_schema={"properties": {"valor": {}, "destinatario": {}}}),
        ToolSpec(server="Chat", name="enviar_mensagem", description="Manda mensagem no canal"),
        ToolSpec(server="Planilhas", name="ler_linha", description="Lê linhas da planilha"),
    ]
    found = search_specs(deferred, "nota fiscal")
    assert [spec.name for spec in found] == ["criar_nota"]
    assert search_specs(deferred, "planilha")[0].name == "ler_linha"
    assert search_specs(deferred, "zzz") == []
    assert [spec.name for spec in search_specs(deferred, "")] == [spec.name for spec in deferred]

    text = describe_specs(found)
    assert 'server="Notas" tool="criar_nota" read_only=False' in text
    assert "valor, destinatario" in text
