# Primeiro acesso

A empresa se apresenta, recebe três bots prontos e vê um deles responder a um cliente.

## Partes

- `acesso-nome`: o nome da empresa vem do cadastro e é obrigatório. Quem administra só vê `Pular por agora` e `Criar um bot do zero` depois de confirmar a ficha.
- `acesso-vende`: produtos, serviços ou os dois. Muda os exemplos, as perguntas da ficha e a equipe.
- `acesso-ficha`: o texto colado vira um resumo, `Entendi certo?`, com os preços. `Corrigir ou completar` abre os campos.
- `acesso-agenda`: duração, online ou presencial e cancelamento têm campo próprio. Loja não vê.
- `acesso-equipe`: os três bots nascem juntos.
- `acesso-convidado`: quem entrou por convite lê a ficha e confirma a empresa, em vez de preencher.
- `acesso-resposta`: um cliente de teste pergunta por algo da ficha e a resposta já vem pronta. O rascunho usa a ficha e, aprovado, aparece na conversa. Nada é enviado.
- `acesso-whatsapp`: preparo antes do QR code, aviso com `Já li o código` e `Conectado` depois da conferência. Dá para pular.
- `acesso-agenda`: no último passo, Google Agenda, Calendly e Cal.com. Entrar abre o login do serviço e volta em Integrações, para escolher os bots. Quem vende só produtos não vê.

## Como chegar

- Entrar com uma pessoa sem bots. Depois de pular, a equipe se cria pelo `+` ([Criar uma equipe](team.md)).

## Como verificar

`drive.cjs welcome` cria uma empresa nova por SQL, passa pelas etapas e confere os três bots no banco.

`drive.cjs store` faz o mesmo com uma loja: textos próprios, só a Lia no WhatsApp, nível Automático e o teto do
Avançado em `Uso e limites`.

`drive.cjs services` faz com uma empresa de serviços: equipe com orçamentos e serviços em andamento, e troca a resposta
pela ficha em Empresa, no celular. Depois entra como convidado (`invited.cjs`), com a transmissão do navegador simulada.

Sem jornada: a rotina sugerida quando o WhatsApp conecta (`tests/test_store_team.py` e `tests/test_service_team.py`), ler
a ficha a partir de um site e a rotina diária.

## Armadilhas

- O login do WhatsApp não fica em cookie. `Conectado` vem de `bot_connections`, que só muda com a conferência.
- `dot.login()` pula o primeiro acesso (`arrive.cjs`); com quem administra, antes confirma a ficha vazia. Para testá-lo, entre à mão como a jornada faz.
- Sem resposta em `O que a empresa vende?`, vale o ramo. Ramo desconhecido recebe a equipe genérica.
- Sem IA externa, a ficha separa só linhas com `R$` e horários. O resto vai para a descrição.
