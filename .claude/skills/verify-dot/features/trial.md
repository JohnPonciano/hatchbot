# Fim do teste e pagamento

Empresa nova usa o ZaiZai em teste por 14 dias. Perto do fim uma faixa avisa. Quando acaba, a pessoa
ainda entra e lê tudo, e os bots ficam parados até a Plataforma liberar o plano.

## Partes

- `faixa`: aparece com 3 dias ou menos, com pagamento atrasado ou em modo leitura.
- `tela`: link de pagamento ou Pix copia e cola, só para quem administra a empresa.
- `ficha`: em Plataforma → Empresas, a seção `Teste e pagamento` muda situação, prazo e link.

## Como chegar

- Botão da faixa no topo.
- Entrar em uma empresa com o teste vencido.

## Como verificar

`drive.cjs trial` cria uma empresa em teste, vence o prazo no banco, tenta conversar, lê o histórico e
libera o plano pela Plataforma em outra janela.

Sem jornada: um pagamento de verdade. `backend/tests/test_trial.py` cobre as regras do servidor.

## Armadilhas

- As empresas de demonstração nascem ativas. A faixa só aparece em empresa com `plan_status = 'trial'`.
- `Pagamento atrasado` só avisa. Quem para os bots é o teste vencido ou `Cancelada`.
