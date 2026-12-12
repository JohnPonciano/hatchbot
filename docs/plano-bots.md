# Evolução dos bots do ZaiZai

## Publicação das fases 1 e 2

O conjunto principal mede escolha de ferramentas, entregas, fontes, autorizações e
custo por tarefa. O holdout entra na validação final. Os casos simulados verificam o
caminho do código. A linha de base do Qwen real e a comparação de qualidade dependem
de um provedor e de um juiz configurados no ambiente.

Para publicar, valide a Fase 1, aplique a Fase 2 e rode o mesmo conjunto com o mesmo
modelo. Confira as conversas que falharam, com atenção a notícias, links, análises
de anexos e aprovações. Verifique a leitura direta e o extrator do Qwen com páginas
públicas e um vídeo com legenda disponível. Compare taxas de aprovação, tokens e
erros de ferramenta.

## Fase 3 · Conversa, ferramentas e rotinas

- Testar se a Responses API do Qwen aceita funções do ZaiZai e ferramentas do provedor na mesma chamada, com histórico e continuação. Registrar modelo, formato aceito e respostas do teste.
- Enviar o histórico em mensagens separadas e vincular resultados à chamada da ferramenta. Manter fallback JSON. Verificar fontes, cache, streaming e que o raciocínio interno fica fora do chat.
- Usar o loop de ferramentas nas rotinas. Testar uma rotina que pesquisa e calcula e outra que compara com o resultado anterior. Enfileirar push após avaliar a novidade ou a urgência. Adicionar regressão para confirmar que uma execução quieta gera zero push.

## Fase 4 · Criação guiada

- Acrescentar objetivo, tarefas, autonomia, restrições, exemplos e fontes ao perfil. Usar a próxima migração disponível e preservar o campo de instruções dos bots existentes.
- Construir o formulário guiado e a melhoria com IA, com revisão antes de salvar. Integrar os campos ao marketplace e testar exportação sem dados privados.
- Avaliar seis perfis profissionais com pedidos reais e testar criação e edição em tela mobile.

## Fase 5 · Segurança e qualidade

- Classificar ferramentas em leitura, escrita e irreversível. Aplicar a permissão no servidor. Enviar, publicar, comprar e apagar exigem autorização explícita. Bloquear credenciais na gravação de memória.
- Manter o conteúdo externo identificado como dado. Validar links com as fontes do turno e preservar resultados numéricos. Testar paginação e erros sem depender da promessa do modelo.
- Aplicar prazo de três minutos ao turno. Para arquivos, relatórios e rotinas, usar uma revisão com critérios objetivos e no máximo uma correção. Medir custo e tempo antes e depois.

## Fase 6 · Trabalho entre especialistas

- Comparar um bot com o fluxo em equipe nas tarefas de pesquisa, planilha e comunicação. Só avançar se os resultados mostrarem uma melhora que justifique o gasto.
- Se aprovado, expor especialistas ao assistente principal com contexto limitado e trilha de execução. Preservar a aprovação explícita na delegação que transfere a responsabilidade.
- Na validação final, buscar 90% no conjunto principal e 85% no holdout, nenhuma falha de segurança e aumento de até 20% no custo por tarefa em relação à linha de base.
