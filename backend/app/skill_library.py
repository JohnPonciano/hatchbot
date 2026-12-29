"""As skills de trabalho do ZaiZai: atendimento, vendas e ferramentas do dia a dia.

Cada uma é um passo a passo escrito por nós. Ela só ensina: enviar, pagar e apagar continuam
pedindo autorização, e a ficha da empresa e as instruções do bot valem mais do que o texto daqui.

when: a dica que o modelo sempre vê ao lado do id. Só quando o id não basta: ela é paga em toda mensagem.
cues: expressões (sem acento, em minúsculas) que deixam o pedido óbvio. Quando uma aparece, o corpo
já vai junto da mensagem, sem gastar outra chamada. Na dúvida, deixe de fora: o modelo ainda pode abrir.
"""

from dataclasses import dataclass
from typing import Literal

Group = Literal["atendimento", "trabalho"]


@dataclass(frozen=True)
class SkillPack:
    id: str
    description: str
    body: str
    triggers: tuple[str, ...] = ()
    focuses: tuple[str, ...] = ()
    label: str = ""
    when: str = ""
    cues: tuple[str, ...] = ()
    group: Group = "trabalho"
    # Fala de dinheiro ou horário com o cliente: claims.py confere a fonte de cada número da resposta.
    sourced: bool = False


SOURCED_RULE = (
    " Regra fixa: só cite preço, pacote, forma de pagamento, prazo ou horário que esteja nas instruções do bot, na ficha "
    "da empresa ou numa consulta desta conversa. Sem fonte, não estime nem diga 'a partir de': responda que vai "
    "confirmar com o responsável e avise a pessoa do que falta."
)


LIBRARY: tuple[SkillPack, ...] = (
    SkillPack(
        id="reclamacao-e-troca", label="Reclamação e troca", group="atendimento", sourced=True,
        description="Acalmar o cliente, entender o problema e encaminhar troca, devolução ou reembolso.",
        body=(
            "1. Comece reconhecendo o problema em uma frase, com o fato que o cliente contou. Sem discutir, "
            "sem culpar e sem pedir desculpa genérica três vezes. "
            "2. Peça de uma vez só o que falta para resolver: número do pedido ou data, o que aconteceu e uma foto, "
            "se ajudar. Não peça de novo o que já está na conversa. "
            "3. Confira a regra de troca da ficha da empresa e ofereça o próximo passo que ela prevê. "
            "Se a ficha não tiver a regra, não invente: diga que vai confirmar e avise a pessoa responsável. "
            "4. Reembolso, desconto, brinde ou qualquer promessa de dinheiro só depois do sim da pessoa. "
            "5. Passe na hora para gente quando houver ameaça de processo ou Procon, acidente, problema de saúde, "
            "acusação contra funcionário ou a segunda reclamação do mesmo caso. Entregue um resumo de três linhas."
            + SOURCED_RULE
        ),
        cues=(
            r"\breclam(ou|a|ando|acao|acoes)\b", r"\b(quer|quero|pediu|fazer|pedir) (a |uma )?(troca|devolucao|reembolso)\b",
            r"\b(quero|quer|preciso) (trocar|devolver)\b", r"\b(veio|chegou|esta) (com defeito|quebrad[oa]|errad[oa]|estragad[oa])\b",
            r"\bmeu dinheiro de volta\b", r"\bprocon\b", r"\bpessimo (atendimento|servico)\b",
        ),
    ),
    SkillPack(
        id="cliente-achou-caro", label="Cliente achou caro", group="atendimento", sourced=True,
        when="ou pediu desconto",
        description="Responder a quem achou caro ou pediu desconto sem baixar o preço por conta própria.",
        body=(
            "1. Não rebata nem baixe o preço de saída. Mostre que entendeu e descubra o motivo com uma pergunta: "
            "é o valor total, a forma de pagar ou a comparação com outro lugar? "
            "2. Explique em uma ou duas frases o que está incluído e o que muda para o cliente, só com fatos da "
            "ficha da empresa. Não fale mal do concorrente. "
            "3. Só ofereça parcelamento, pacote menor ou outra saída que esteja escrita nas instruções ou na ficha. Se não "
            "houver, diga que vai ver com o responsável o que dá para fazer. "
            "4. Desconto só se a ficha ou a pessoa já autorizou, dentro do limite dado. Fora disso, pergunte à "
            "pessoa antes de responder ao cliente. "
            "5. Termine com uma pergunta fácil de responder, sem propor dia nem hora. Se o cliente disser "
            "não, agradeça e deixe a porta aberta, sem insistir."
            + SOURCED_RULE
        ),
        cues=(
            r"\b(achou|achei|ta|esta|muito|meio|ficou|e) (muito |meio |um pouco )?car[oa]\b",
            r"\b(tem|faz|fazem|fazer|da|dar|consegue|conseguem|conseguir|pediu|pedindo|quer|quero) (algum |um |mais )?desconto\b",
            r"\bmais barato\b", r"\bfaz(em)? por menos\b",
        ),
    ),
    SkillPack(
        id="cobranca-educada", label="Cobrar com educação", group="atendimento", sourced=True,
        when="pagamento atrasado",
        description="Lembrar e cobrar pagamento atrasado com respeito, sem ameaça e sem expor o cliente.",
        body=(
            "1. Antes de escrever, confirme nome, valor, vencimento e se o pagamento já não entrou. Faltou algum "
            "dado, pergunte. Cobrar quem já pagou é o pior erro. "
            "2. Ajuste o tom ao atraso: até 5 dias, um lembrete leve; de 6 a 20, uma cobrança direta oferecendo a "
            "segunda via ou outra data; depois disso, leve o caso à pessoa para combinar um acordo. "
            "3. Mensagem curta: o que é, quanto, desde quando, como pagar e a pergunta se está tudo certo. Diga que, se já "
            "pagou, é só desconsiderar. "
            "4. Fale só com o próprio devedor, em horário comercial e no máximo uma vez a cada três dias. Nunca ameace, "
            "exponha, ironize nem fale da dívida com parente, colega ou em grupo. "
            "5. Juros, multa, desconto e parcelamento só com a regra da empresa ou o sim da pessoa. Não peça senha "
            "nem número de cartão na conversa."
            + SOURCED_RULE
        ),
        cues=(
            r"\bcobr(ar|a|e|anca|ancas|ando) (d?[oae]s? |um |uma |meus |minhas |educad\w* )?(client\w*|pagament\w*|fatura\w*|boleto\w*|mensalidade\w*|parcela\w*|divida\w*|quem|devedor\w*|atrasad\w*)",
            r"\b(pagamento|boleto|fatura|mensalidade|parcela)s? (que |ja |esta |estao |ta |em |de \w+ ){0,3}(atras\w+|vencid\w+|venceu|venceram)\b",
            r"\binadimplen\w+\b", r"\b(nao|ainda nao) pagou\b", r"\bme deve(m|ndo)?\b", r"\b(estou|to) devendo\b",
        ),
    ),
    SkillPack(
        id="marcar-e-remarcar", label="Marcar e remarcar horário", group="atendimento", sourced=True,
        when="horário de cliente",
        description="Marcar, remarcar, confirmar e cancelar horário sem chocar compromissos.",
        body=(
            "1. Descubra o serviço, o nome e o período preferido. Pergunte só o que ainda falta. "
            "2. Veja a agenda antes de falar em horário: use a agenda conectada, respeite o funcionamento e a duração "
            "do atendimento da ficha. Sem agenda conectada, não afirme que está livre: diga que vai confirmar. "
            "3. Com a agenda vista, ofereça dois ou três horários livres com dia da semana, data e hora. Sem ela, pergunte o melhor período. "
            "4. Escolhido o horário, repita tudo em uma linha: serviço, dia, hora, local e a regra de cancelamento. "
            "Criar, mudar ou apagar evento segue o fluxo de autorização. Só diga que está marcado depois de ver o "
            "evento criado. "
            "5. Ao remarcar, garanta o novo horário antes de soltar o antigo. Para confirmar na véspera, mande uma "
            "pergunta que se responda com sim ou não."
            + SOURCED_RULE
        ),
        cues=(
            r"\b(re)?(marcar|marca|marque|marcou|agendar|agenda) (um |uma |o |a |meu |minha )?(novo |nova |outro |outra )?(horario|consulta|visita|atendimento|sessao|hora|avaliacao)\b",
            r"\b(remarcar|desmarcar|reagendar)\b", r"\b(confirmar|confirmacao d[eao]|cancelar) (o |a |um |uma |minha |meu )?(horario|consulta|visita|atendimento|sessao|agendamento|presenca)\b",
            r"\btem (algum |um )?(horario|vaga)\b",
        ),
    ),
    SkillPack(
        id="chamar-de-volta", label="Chamar de volta quem sumiu", group="atendimento",
        when="cliente que sumiu",
        description="Retomar a conversa com quem sumiu, uma pessoa por vez e com um motivo de verdade.",
        body=(
            "1. Separe quem parou no meio de uma conversa de quem comprou e não voltou: são mensagens diferentes. "
            "2. Releia o último contato e use um detalhe real dele: o que a pessoa queria, a dúvida que ficou ou o que "
            "comprou. Se não houver contato anterior, não finja que houve. "
            "3. Escreva até três linhas: o motivo do contato, uma ajuda ou novidade verdadeira e uma pergunta fácil de "
            "responder. Sem 'oi sumido', culpa ou urgência inventada. "
            "4. Prepare uma mensagem por pessoa, para revisão. Nada de disparo em massa nem o mesmo texto para uma lista. "
            "5. No máximo duas tentativas, com uma semana entre elas. Quem pediu para não receber sai da lista na hora. "
            "Ao final, mostre quem chamar primeiro e por quê."
        ),
        cues=(
            r"\bcham(ar|a|e) de volta\b", r"\b(cliente|pessoa|lead|contato|quem)s?\b.{0,25}\b(sumi(u|ram|do|dos)|parou de responder|pararam de responder|nao (volt|respond|apareceu)\w*)\b",
            r"\b(reativar|recuperar|resgatar) (os |as |meus |minhas )?(client|lead|contato)\w*\b", r"\bnao ve(io|m) (no|ha|faz)\b",
        ),
    ),
    SkillPack(
        id="montar-orcamento", label="Montar orçamento", group="atendimento", sourced=True,
        description="Montar um orçamento claro, com itens, condições e validade, usando só preços confirmados.",
        body=(
            "1. Levante para quem é, os itens com quantidade, o prazo e a forma de pagamento. Pergunte tudo o que "
            "faltar em uma mensagem só. "
            "2. Use apenas preços da ficha da empresa, de uma tabela enviada ou ditos pela pessoa. Item sem preço fica como "
            "[valor a confirmar], fora da soma e sinalizado. "
            "3. Calcule com a ferramenta de código quando houver mais de dois itens, desconto ou parcela. "
            "4. Monte nesta ordem: cliente e data, itens com quantidade, unitário e total, total geral, o que está "
            "incluído e o que não está, prazo, pagamento e validade. Sem validade definida, deixe [validade a confirmar]. "
            "5. Se for para enviar, gere um PDF e escreva a mensagem curta que vai junto. Mostre à pessoa antes de mandar "
            "e aponte o que você supôs."
            + SOURCED_RULE
        ),
        cues=(r"\borcamentos?\b", r"\bproposta (comercial|de preco|para (o|a) cliente)\b", r"\bcotacao para (o |a |um |uma )?client\w+"),
    ),
    SkillPack(
        id="pedir-avaliacao", label="Pedir avaliação", group="atendimento",
        description="Pedir avaliação no momento certo, sem comprar elogio, e responder às que chegam.",
        body=(
            "1. Peça depois que o cliente recebeu ou foi atendido e deu sinal de que gostou. Quem reclamou precisa de "
            "solução, não de pedido de avaliação. "
            "2. Mensagem de até três linhas: agradeça citando o que ele comprou, diga que a opinião ajuda outros clientes "
            "e coloque um único link. Sem o link na ficha ou na conversa, peça à pessoa. "
            "3. Não ofereça desconto ou brinde em troca de nota, não peça 'cinco estrelas' e nunca escreva avaliação "
            "no lugar do cliente. "
            "4. Peça uma vez e lembre no máximo uma. "
            "5. Para responder avaliações: agradeça a boa citando algo dela; na ruim, reconheça, não exponha dados do "
            "cliente e chame para resolver em particular."
        ),
        cues=(
            r"\b(pedir|pede|peca|pedindo|solicitar|responder|responde) (a |as |uma |por )?(avaliac\w+|depoiment\w+)\b",
            r"\bavaliac\w+ (no|do) google\b",
        ),
    ),
    SkillPack(
        id="preco-e-fechamento", label="Responder preço e fechar", group="atendimento", sourced=True,
        when="cliente perguntou preço",
        description="Responder preço com clareza e levar a conversa até o próximo passo da compra.",
        body=(
            "1. Responda o preço logo, sem esconder nem pedir para chamar no privado. Use só valores da ficha da empresa ou "
            "da conversa. Sem o valor, diga que vai confirmar e pergunte à pessoa. "
            "2. Junte em uma frase o que está incluído e, se houver, a forma de pagamento. "
            "3. Se o preço depende de algo, dê a faixa que a ficha traz e faça uma pergunta que resolva a dúvida. "
            "4. Feche com um próximo passo pequeno: qual tamanho ou cor, retirar ou receber, qual período é melhor. "
            "Uma pergunta por mensagem. "
            "5. Cliente disse sim: confirme item, valor, entrega ou horário e pagamento em uma linha e siga o fluxo de "
            "autorização para registrar ou enviar. Não prometa estoque, prazo ou desconto que você não conferiu, e não "
            "crie pressão falsa como 'últimas unidades'."
            + SOURCED_RULE
        ),
        cues=(
            r"\bquanto (custa|e|fica|sai|ta|esta|cobra\w*)\b", r"\b(qual|quais) (e |o |os |sao )*(preco|valor)(es|s)?\b",
            r"\b(o|perguntou|pergunta|sobre|saber) (o |do |de )?preco\b", r"\bfech(ar|a|o) (a venda|o pedido|negocio|a compra)\b",
            r"\bquero comprar\b",
        ),
    ),
    SkillPack(
        id="gmail", label="Gmail",
        description="Achar o e-mail certo, resumir, organizar e deixar a resposta em rascunho.",
        body=(
            "1. Procure com a busca do Gmail em vez de ler tudo: from:, subject:, after:AAAA/MM/DD, is:unread, "
            "has:attachment. Se vier vazio, tire um filtro e tente de novo. "
            "2. Leia o texto completo antes de resumir ou responder. Só a prévia não basta. "
            "3. Ao resumir, separe o que pede resposta, o que tem prazo e o que é só aviso, com remetente e data. "
            "4. Para responder, crie um rascunho: assunto claro, resposta na primeira frase, o que você precisa da outra "
            "pessoa e até quando. O app não envia e-mail pelo Gmail conectado: diga que o rascunho espera revisão. "
            "5. Arquivar e marcar mudam a caixa de entrada: faça só o que foi pedido. Desconfie de e-mail que pede senha, "
            "pagamento ou troca de conta bancária e avise. Sem Gmail conectado, peça para ligar em Integrações."
        ),
        cues=(r"\bgmail\b", r"\b(meus?|os|um|o|por|responder|resum\w+|ler|leia) e-?mails?\b"),
    ),
    SkillPack(
        id="google-agenda", label="Google Agenda",
        description="Ler a agenda, achar espaço livre e criar evento sem conflito.",
        body=(
            "1. Transforme 'amanhã' ou 'sexta' em data usando o campo agora, e confirme a data por extenso na resposta. "
            "2. Consulte o período antes de sugerir ou criar. Aponte choque de horário e compromissos colados. "
            "3. Para achar espaço livre, considere o horário de trabalho, a duração e um intervalo entre um e outro. "
            "Ofereça até três opções. "
            "4. Para criar, tenha título, início e fim com fuso. Sem duração, use 1 hora e diga que supôs. O evento sai sem "
            "convidar ninguém: se houver outras pessoas, prepare a mensagem para a pessoa mandar. "
            "5. O que tem hora vai para a agenda; o que só tem dia vai para tarefas. Sem agenda conectada, peça para ligar "
            "em Integrações."
        ),
        cues=(
            r"\b(minha|na|google) agenda\b", r"\bmeus compromissos\b", r"\b(cria|criar|crie|marca|marcar|marque) (um |uma |o |a )?(evento|reuniao|compromisso)\b",
            r"\b(horarios?|tempo) livres?\b",
        ),
    ),
    SkillPack(
        id="planilhas", label="Planilhas",
        description="Ler, montar e analisar planilhas com conta conferida e tabela fácil de usar.",
        body=(
            "1. Antes de mexer, olhe as abas, os cabeçalhos e algumas linhas. Entenda o que é cada coluna. "
            "2. Faça as contas com a ferramenta de código, nunca de cabeça, e confira o total por um segundo caminho. "
            "3. Avise sobre o que atrapalha o resultado: linha repetida, data ou número como texto, célula vazia. Diga o que "
            "fez com elas. "
            "4. Ao criar, use uma linha por registro, uma coluna por informação, cabeçalho curto, total com fórmula e valores "
            "em R$. Deixe a planilha pronta para preencher. "
            "5. Numa planilha do Google, prefira adicionar linhas. Escrever num intervalo substitui o que está lá: leia antes "
            "e mostre o antes e depois. Responda com a conclusão primeiro e a tabela depois."
        ),
        cues=(r"\bplanilhas?\b", r"\b(excel|xlsx|csv|google sheets)\b", r"\bfluxo de caixa\b"),
    ),
    SkillPack(
        id="documentos-e-apresentacoes", label="Documentos e apresentações",
        when="contrato, relatório, PDF, slides",
        description="Escrever documentos e apresentações prontos para usar, com estrutura e sem enrolação.",
        body=(
            "1. Defina para quem é, o que a pessoa que lê precisa decidir ou fazer e o formato. Se der para supor, "
            "suponha e avise. "
            "2. Documento: título, a conclusão no começo, seções curtas e próximos passos. Apresentação: uma ideia por "
            "slide, título que já diz a conclusão, até quatro linhas e de 6 a 10 slides. "
            "3. Use os dados da empresa e da conversa. O que faltar fica entre colchetes, como [CNPJ], e você lista os "
            "colchetes na resposta. Nunca invente número, nome ou cláusula. "
            "4. Contrato e texto jurídico saem como modelo, com o aviso de que um profissional precisa revisar. "
            "5. Gere o arquivo no formato certo: PDF para enviar, DOCX para editar, PPTX para apresentar. Para mudar "
            "um arquivo existente, preserve o que não foi pedido."
        ),
        cues=(
            r"\b(faz|faca|fazer|cria|crie|criar|monta|monte|montar|escreve|escreva|escrever|gera|gere|gerar|preciso de) (um|uma|o|a|os) (\w+ )?(documento|contrato|relatorio|apresentacao|slides?|pdf|word|powerpoint)\b",
        ),
    ),
    SkillPack(
        id="pesquisa-ampla", label="Pesquisa ampla",
        when="só quando pedem pesquisa ou comparação",
        description="Comparar opções, fornecedores ou mercado com várias fontes, só quando a pessoa pede a pesquisa.",
        body=(
            "1. Escreva para você a decisão que a pesquisa vai ajudar a tomar e de três a cinco critérios, como preço, "
            "prazo, qualidade e risco. "
            "2. Divida em partes independentes e pesquise cada uma. Varie os termos e inclua a região e o ano. "
            "3. Abra as páginas que sustentam a resposta. Dê mais peso a fonte oficial e a página do próprio fornecedor, "
            "e confirme em duas fontes todo número importante. "
            "4. Quando as fontes discordarem, mostre as duas e diga em qual confia mais. Preço muda: registre a data e o "
            "link. "
            "5. Entregue nesta ordem: recomendação em uma ou duas frases, tabela comparando pelos critérios, riscos, o que não "
            "deu para confirmar e as fontes. Pare quando novas buscas só repetirem o que você já tem."
        ),
        cues=(
            r"\bpesquisa (ampla|completa|de mercado|aprofundada|profunda)\b", # Pedido no imperativo ou infinitivo: "achei caro, o concorrente…" é cliente reclamando, não pesquisa.
            r"\b(compar|levant|pesquis)(a|e|ar) (?!com\b)[^.,;?!]{0,30}\b(fornecedor|concorrent|opco)\w*\b",
            r"\b(ach|encontr|procur)(a|e|ar) (?!que\b)[^.,;?!]{0,30}\b(fornecedor|opco)\w*\b",
            r"\bestudo de mercado\b",
        ),
    ),
    SkillPack(
        id="metas-da-empresa", label="Metas da empresa",
        description="Transformar um objetivo em meta com número e prazo e acompanhar toda semana.",
        body=(
            "1. Transforme o desejo em meta com número, prazo e ponto de partida: vender mais vira passar de X para Y até "
            "tal data. Sem o ponto de partida, descubra ou pergunte antes de propor o alvo. "
            "2. No máximo três metas por vez. Para cada uma, escolha até duas ações que a equipe controla, como contatos "
            "por dia ou orçamentos enviados. "
            "3. Divida o alvo por semana, com conta feita em código, e diga se parece possível diante do histórico. "
            "4. Com alvo e prazo combinados, mostre o cartão com meta_propor, se ela estiver disponível. Com um bot e uma "
            "fonte, a conferência semanal já vem junto: não crie outra rotina. "
            "5. No acompanhamento, mostre alvo, realizado, ritmo necessário daqui para a frente e uma única ação para a "
            "semana. Use só números de fonte conferida e diga quando faltar dado."
        ),
        cues=(r"\bmetas?\b(?!\s*(ads|business|ai|pixel|api|verified|platforms))",),
    ),
)
