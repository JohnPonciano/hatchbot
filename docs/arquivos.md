# Prévia e criação de arquivos

Clique no anexo enviado, recebido ou já carregado no campo de mensagem. A prévia abre à direita e ocupa a tela toda no celular. Use Expandir, Baixar ou Esc para fechar. No computador, feche a prévia para voltar a digitar no chat.

O navegador usa [Silurus](https://www.npmjs.com/package/@silurus/ooxml) para PPTX, DOCX, XLSX, CSV e TSV e [PDF.js](https://mozilla.github.io/pdf.js/) para PDF. Os módulos são carregados sob demanda. O arquivo vem do endpoint autenticado de anexos. Não há conversor externo. A prévia pode apresentar diferenças de fonte, fórmulas e diagramação. Markdown e HTML abrem como texto. Para formatos sem visualizador, use o download.

O Nginx permite WebAssembly e workers locais e autoriza por hash o estilo do visualizador de planilhas. Ao atualizar o Silurus, teste com a política de produção e revise esse hash.

## Direção de arte

O gerador usa instruções originais por tipo de arquivo em backend/app/artifact_skills.py e estilos editáveis em backend/app/office.py. A referência pública [PPTX da Anthropic](https://github.com/anthropics/skills/tree/main/skills/pptx) foi consultada durante a pesquisa. Nenhuma skill externa precisa ser instalada.

Para testar, peça ao bot “Crie uma apresentação de quatro slides sobre fotografia ao amanhecer. Inclua uma capa, três momentos de luz, uma técnica de composição e uma sequência de quatro fotos.” Abra o PPTX, confira os quatro layouts, expanda e baixe o original. O modelo organiza o conteúdo. O gerador aplica um tema fixo e distribui até seis itens por slide. Revise textos muito longos antes de apresentar.
