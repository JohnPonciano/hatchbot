# Criar um bot

A pessoa cria um bot da equipe com nome, trabalho, tom e aparência, e conversa com ele.

## Partes

- `bot-criar`: seis etapas, do nome à conexão de apps.
- `bot-conversa`: o bot responde com o próprio nome.
- `bot-inicio`: conforme o trabalho, a conversa já abre com o [pedido inicial](access.md).
- `bot-persistencia`: depois de recarregar, continua na lista e com a conversa.

## Como chegar

- `Chocar novo bot`, o `+` no topo da lateral → `Um bot`.
- `Criar um bot sob medida`, na conversa com a ZaiZai (sem jornada).

## Como verificar

`drive.cjs bot` cria um bot de nome único, conversa, recarrega e reabre a conversa. Nos
roteiros, use `await dot.hatch('Nome')`.

Editar tem mapa próprio: [Configurar um bot](settings.md).
Sem jornada: fixar, apagar, instalar do Marketplace e trocar o nível do modelo.

## Armadilhas

- Quem ainda não tem bot cai no [primeiro acesso](welcome.md) e, na etapa da equipe, escolhe `Criar um bot do zero`.
  `hatch` trata os dois casos.
- `Continuar` fica desativado até haver nome e instruções. `Do meu jeito` começa sem texto.
- `Conversar com <nome>` também é o rótulo da região da conversa. Procure pelo papel `button`.
