# Arquivos

## Ler, editar e gerar

No chat dá para anexar PDF, Word (`.docx`), Excel (`.xlsx`), PowerPoint (`.pptx`), LibreOffice
(`.odt`, `.ods`, `.odp`), CSV e arquivos de texto, até 10 MB. O texto entra no contexto do bot:
documentos como markdown, planilhas como CSV com uma seção por aba e apresentações com uma seção
por slide. Formatos antigos (`.doc`, `.xls`, `.ppt`) são recusados com o pedido de salvar no
formato novo.

Peça para o bot gerar ou editar um arquivo ("monta uma planilha com esses clientes", "converte em
PDF") e ele entrega um `.docx`, `.xlsx`, `.csv`, `.pdf`, `.pptx`, `.md` ou `.txt` no chat, pronto
para baixar. O bot também vê os três últimos arquivos da conversa, inclusive os que ele mesmo gerou,
então dá para pedir ajustes sem anexar de novo. Editar quer dizer entregar uma versão nova: o
arquivo original não muda. O conteúdo é escrito numa segunda chamada à IA, com até 8 mil tokens de
resposta e 3 minutos de prazo. Fórmulas do Excel que chamam programas externos e textos de CSV que
começam com `=`, `+`, `-` ou `@` entram como texto, para não virar fórmula ao abrir o arquivo.

## Prévia

Clique no anexo enviado, recebido ou já carregado no campo de mensagem. A prévia abre à direita e ocupa a tela toda no celular. Use Expandir, Baixar ou Esc para fechar. No computador, feche a prévia para voltar a digitar no chat.

O navegador usa [Silurus](https://www.npmjs.com/package/@silurus/ooxml) para PPTX, DOCX, XLSX, CSV e TSV e [PDF.js](https://mozilla.github.io/pdf.js/) para PDF. Os módulos são carregados sob demanda. O arquivo vem do endpoint autenticado de anexos. Não há conversor externo. A prévia pode apresentar diferenças de fonte, fórmulas e diagramação. Markdown e HTML abrem como texto. Para formatos sem visualizador, use o download.

O Nginx permite WebAssembly e workers locais e autoriza por hash o estilo do visualizador de planilhas. Ao atualizar o Silurus, teste com a política de produção e revise esse hash.

## Direção de arte

O gerador usa instruções originais por tipo de arquivo em backend/app/artifact_skills.py e estilos editáveis em backend/app/office.py. A referência pública [PPTX da Anthropic](https://github.com/anthropics/skills/tree/main/skills/pptx) foi consultada durante a pesquisa. Nenhuma skill externa precisa ser instalada.

Para testar, peça ao bot “Crie uma apresentação de quatro slides sobre fotografia ao amanhecer. Inclua uma capa, três momentos de luz, uma técnica de composição e uma sequência de quatro fotos.” Abra o PPTX, confira os quatro layouts, expanda e baixe o original. O modelo organiza o conteúdo. O gerador aplica um tema fixo e distribui até seis itens por slide. Revise textos muito longos antes de apresentar.
