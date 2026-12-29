# Espaços de trabalho e novidades

Pessoas da mesma empresa usam os mesmos bots e a mesma conversa. As novidades abrem uma vez.

## Partes

- `espaco-criar`: nome, membros e abertura.
- `espaco-empresa`: o espaço novo pergunta qual empresa atende, sem nada marcado. **Escolher depois** deixa o passo em Hoje.
- `espaco-mover`: o bot sai dos bots da pessoa e leva a conversa.
- `espaco-equipe`: outra pessoa entra, lê o histórico e escreve com o próprio nome.
- `novidades`: abre sozinha uma vez e pelo menu da conta.

## Como chegar

- Menu da conta, no rodapé da lateral → `Meus bots` ou o nome do espaço aberto. Fechado, o rodapé mostra o espaço.
- Botão direito em um bot → `Levar para um espaço`.
- Menu da conta → `Novidades`.

## Como verificar

`drive.cjs spaces` cria uma empresa com duas pessoas, move um bot e conversa nos dois navegadores,
o segundo em largura de celular.

Sem jornada: copiar, editar membros, apagar o espaço e a aba aberta em outro espaço. Os testes
em `backend/tests/test_spaces.py` cobrem as regras.

`drive.cjs newspace` cria um espaço em uma empresa com a ficha pronta e confere que nada foi herdado: checklist
zerado em Hoje, ficha nova pelo passo da empresa e a tela Empresa aberta sem erro.

## Armadilhas

- O marcador de novidade vista fica no navegador: contexto novo mostra a janela de novo.
- `user.id` de `/api/me` muda ao abrir um espaço. A pessoa está em `person_id`.
