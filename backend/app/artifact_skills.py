"""Direção de arte por formato, aplicada ao pedido de escrita do arquivo."""

SLIDES = """
Monte uma narrativa para o público e a decisão do pedido. A capa tem um título de até
45 caracteres e uma linha de contexto. Use slides estruturados quando possível: cover,
statement, cards, steps, table e chart. Um slide = uma conclusão. Prefira gráfico nativo
para comparar números reais e tabela nativa para dados exatos; não transforme linhas
de tabela em texto corrido. Varie as composições e quebre assuntos densos em mais slides.
Preserve unidades, período e origem dos dados. Termine com uma decisão ou próximo passo.
Evite títulos genéricos, decoração em caracteres, numeração manual e parágrafos longos.
"""
DOCUMENT = """
Abra com a resposta ou recomendação principal. Use um único título, seções curtas e
hierarquia consistente. Compare alternativas em tabelas estreitas com cabeçalhos e
unidades. Dê destaque em negrito apenas ao que muda a decisão. Separe observações,
premissas e fontes e revise a leitura de cada seção fora de contexto.
"""
SHEET = """
Use nomes de abas descritivos e cabeçalhos curtos com unidades. Cada linha representa
um registro e cada coluna tem um tipo consistente. Evite títulos decorativos na grade.
Preserve identificadores como texto, diferencie ausência de valor de zero e confira totais.
"""


def design_skill(fmt: str) -> str:
    if fmt == "pptx":
        return SLIDES
    if fmt in ("xlsx", "csv"):
        return SHEET
    return DOCUMENT
