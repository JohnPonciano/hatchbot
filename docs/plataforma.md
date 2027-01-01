# Plataforma (super admin)

O painel de quem administra a instalação.

Quem administra o ZaiZai vê a página **Plataforma** no menu, com estas abas:

- **Visão geral:** empresas, pessoas ativas (dia, semana e mês), mensagens, chamadas de IA com taxa de erro e latência, créditos, receita e cadastros pendentes; gráficos dos últimos 30 dias (com tabela), empresas que mais usam, modelos de IA, por onde as pessoas conhecem o ZaiZai e a saúde do sistema (navegador dos bots, fila de tarefas, rotinas e provedores de IA). **Testar IA reserva** faz uma pergunta curta direto para a [reserva](modelos-de-ia.md#ia-reserva).
  Um aviso no topo lista as empresas que passaram do gasto diário estimado de IA nos últimos 7 dias. O limite vem de **Configurações** ou de `DAILY_COST_ALERT_USD` (padrão US$ 3, 0 desliga). Conta conversas e voz pagas pelo servidor, sem imagens e vídeos, e nada é bloqueado.
- **Cadastros:** pedidos de acesso do site para aprovar ou recusar.
- **Teste e pagamento:** fica na ficha de cada empresa. Quem se cadastra ou é aprovado começa com 14 dias de teste (`TRIAL_DAYS`, 0 desliga), com os limites de bots, pessoas e computadores do plano Profissional e a franquia de créditos da própria empresa. A faixa de aviso aparece nos 3 últimos dias. Depois a empresa fica em modo leitura: as pessoas entram, leem, baixam e apagam o que é delas, e nenhum bot, rotina ou vigia roda. Nada é apagado sozinho. Cole ali o link de pagamento ou o Pix copia e cola e, quando o dinheiro cair, mude para **Ativa**: a confirmação é manual. **Pagamento atrasado** só avisa; **Cancelada** deixa em modo leitura. Empresa criada direto pela Plataforma nasce ativa. Os eventos `trial_started` e `trial_converted` medem a conversão.
- **Pedidos:** planos e pacotes de créditos que os clientes pediram, com **Confirmar pagamento**, e o link de pagamento de cada item. O cliente vê o link em **Planos** ou em **Uso e limites**. Nada muda na empresa até a confirmação. Pedido sem pagamento vence em 7 dias, e o cliente pode cancelar antes. Os três planos à venda ficam em `PLANS` (`enterprise.py`) e `PRICES` (`billing.py`) e têm os mesmos números de `xunseen.com`: mudou lá, mude aqui.
- **Pix automático (C6):** com as variáveis abaixo no `worker`, todo pedido de plano ou de créditos ganha QR code e Pix copia e cola, e o pagamento libera sozinho. Confirmar na mão continua funcionando. O `worker` (`pix.py`) cria a cobrança e pergunta ao banco se foi paga; não há endereço de aviso para configurar, porque o do C6 vem sem assinatura. Só libera se o valor for exato. Valor diferente, devolvido ou pago depois do cancelamento de um plano aparece em **Pedidos → Pix para conferir**. Pedido cancelado, trocado, vencido ou confirmado na mão cancela o código no banco. **Pedidos** mostra se a ligação está de pé ou o erro. A cobrança é por pedido: a renovação do mês ainda é um pedido novo.

  | Variável | O que vai nela |
  |---|---|
  | `C6_ENV` | `sandbox` (só a empresa de quem cuida da Plataforma vê o QR code) ou `producao`. Vazio desliga |
  | `C6_CLIENT_ID`, `C6_CLIENT_SECRET` | Gerados no Web Banking do C6, só com permissão de receber Pix |
  | `C6_CERT`, `C6_KEY` | Conteúdo do `.crt` e do `.key`, sem senha. Aceita o texto inteiro, com `\n` ou em base64 |
  | `C6_PIX_KEY` | Chave Pix da conta que recebe |

  Os caminhos da API (`c6.py`) seguem o padrão do Banco Central e o que bibliotecas públicas usam com o C6. Falta conferir com a documentação oficial e com uma credencial de teste.
- **Plano sob medida:** na ficha da empresa, em **Plano**, escolha **Sob medida para esta empresa** e defina nome, preço, créditos, bots, pessoas (vazio é sem limite), computadores, IA inclusa ou chave própria e o que mais foi combinado. **Enviar proposta** mostra o plano em **Planos** só para quem administra aquela empresa, e nada muda até o pagamento ser confirmado em **Pedidos**. **Aplicar agora** vale na hora, sem cobrança. O link é o de **Teste e pagamento**. Os números são o total: extras antigos zeram. Proposta nova cancela o pedido da anterior, e o plano em uso continua até lá. As regras ficam em `custom_plans.py`; o que vale fica em `companies.custom_plan`, e a proposta, em `companies.plan_offer`.
- **Empresas:** filtro, nova empresa com convite de admin, franquia mensal, créditos de cortesia (valem 90 dias e não contam como receita), suspensão e a **ficha** de cada empresa: consumo do mês e dos últimos 6 meses, por bot, por pessoa e por nível; pessoas com última atividade, convites, bots, pacotes, anotações internas e histórico. Na ficha também dá para convidar alguém, desconectar todo mundo e abrir os erros da empresa.
- **Usuários:** busca, última atividade, papel, super admin, desativar, desconectar e **Entrar como**.
- **Erros:** erros de IA agrupados por empresa, modelo e motivo, falhas inesperadas da API e do worker (com o detalhe técnico) e rotinas que falharam, por período e por empresa.
- **Avisos:** faixa no topo do app para todo mundo ou uma empresa, informativa ou de alerta, com prazo de 1 dia por padrão. Encerre quando a manutenção acabar.
- **Registro:** tudo que foi feito na Plataforma, com busca e filtro por tipo.
- **Configurações:** modelos padrão, e-mail, voz e limites. Veja [Padrões da plataforma](modelos-de-ia.md#padrões-da-plataforma).

Empresas, usuários, cadastros, registro e erros de IA podem ser exportados em CSV.

**Entrar como** abre o ZaiZai como a pessoa, por até 1 hora, para dar suporte. Uma faixa roxa avisa o tempo todo e o botão **Voltar para minha conta** devolve a sua sessão. Não funciona com outros super admins nem com contas desativadas ou suspensas, e cada entrada fica no registro.

Na demonstração, `ana@demo.local` já é super admin. Em produção, ponha os e-mails em `DOT_PLATFORM_ADMINS` (separados por vírgula) e reinicie a API, ou rode:

```sh
docker compose exec api python -m app.platform promote voce@empresa.com
docker compose exec api python -m app.platform demote voce@empresa.com
```

A pessoa precisa ter conta antes. Ninguém consegue suspender a própria empresa, se desativar ou tirar o próprio acesso de super admin, e toda empresa fica com pelo menos um admin.
