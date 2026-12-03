# Retenção dos eventos

Em 18/11 o Supabase avisou que o banco passou de 0,5 GB, o limite do plano grátis. O banco tinha 668 MB,
e a tabela `events` sozinha ocupava 646 MB (500 mil linhas).

| tipo | linhas | tamanho |
|---|---|---|
| `state.patch` | 270 mil | 402 MB |
| `kill` | 102 mil | 64 MB |
| `battle.cura` | 54 mil | 10 MB |
| o resto | — | < 10 MB cada |

## O que muda

- **O worker deixa de gravar `state.patch`** (`events.NOT_PERSISTED`). O patch continua passando pelo barramento: o
  perfil, o tradutor e os plugins usam. Do banco, nada lia esse evento: o que o painel mostra da conta vem de
  `account_profile`.
- **Retenção** (`prune_events()`, todo dia às 04:23 UTC pelo pg_cron). As somas por hora (`metric_hourly`, de onde
  saem as hunts de 24 h, 7 e 30 dias) ficam guardadas; o evento cru só serve às janelas curtas:
  - volumosos (`kill`, `capture_attempt`, `item.consumed`, ~50 MB/dia com 4 contas): 4 dias;
  - ruído (`battle.cura`, `wild_fled`, `action.sent`, `unknown`): 2 dias;
  - o resto (capturas, níveis, vendas, planos): 30 dias.
- **A migração reescreve a tabela** com `CLUSTER`. Sem isso, o espaço apagado só ficaria livre para reuso, e o
  tamanho do banco que o Supabase cobra não cairia.

O banco deve ficar em torno de 250 MB a 300 MB.

Custo: as contas que olham 7 dias de evento cru passam a ver 4. São a liquidez dos drops (`evaluation_liquidity`) e a
taxa de captura por hunt do rank (`rank_hunt_stats`). As hunts e os gráficos não mudam, porque leem as somas por hora.

## 23/11: 1 dia de retenção e abates por minuto

O banco voltou a passar do limite: 558 MB, 530 MB só na `events`. A retenção já funcionava, mas o volume não cabe:
~56 mil `kill` por dia com 4 contas (141 MB em 4 dias), ~90 mil `battle.cura` e ~34 mil `item.consumed`.

**Na hora** (aplicado à mão, migration `20261123103541_prune_events_noise_1_day.sql`): `kill`, `capture_attempt` e
`item.consumed` passaram de 4 dias para 1, e um `VACUUM FULL` devolveu o espaço. Banco: 558 MB → 257 MB.

### Abates por minuto

Solução definitiva (migration `20261123120000_kill_minute.sql`, `worker/src/pokeidle_farm/kill_minutes.py`):

- **A telemetria não grava mais um `kill` nem um `item.consumed` por linha.** Soma por minuto e grava uma linha em
  `kill_minute` quando o minuto fecha (ou quando a sessão para). São ~6 mil linhas por dia, em vez de ~90 mil.
- **Chave**: conta, sessão, minuto, hunt, espécie do pokémon ativo, dia sazonal e parte. A espécie e o dia sazonal
  entram porque o ritmo descontado do dia sazonal depende deles. A gravação é `on conflict do nothing`, então
  reenviar o buffer local não conta duas vezes; um abate que chega depois de o minuto ter sido gravado vai numa
  parte nova.
- **Colunas**: abates, XP, ouro (com a venda automática), soma do nível do ativo e abates com nível, drops somados por
  nome (`[{name, qty}]`) e o gasto com poções e revives.
- **`battle.cura` deixou de ser gravado** (`NOT_PERSISTED`): nada lia do banco.
- **Quem lia os abates**: `refresh_metric_hourly` (todas as métricas por hora), `evaluation_liquidity` e a tela do
  Mercado no painel. As três leem `kill_minute` mais os abates que ainda estão em `events`, por isso o worker antigo
  continua funcionando até ser atualizado. A tela e a liquidez usam a função nova `dropped_items(since, account)`.
- **Retenção de `kill_minute`**: 14 dias (a tela do Mercado e a liquidez olham 7). Desde 03/12, 7 dias mais os totais
  diários em `kill_day` (seção "kill_minute: 7 dias + totais diários").

Verificação: `supabase/tests/kill_minute_test.sql` grava os mesmos abates como eventos numa conta e como
`kill_minute` em outra e exige métricas idênticas. Nos dados reais (4 horas de 23/11), a função nova e a antiga deram as
mesmas 189 linhas de `metric_hourly`.

Custo: o abate individual (nome do selvagem, onda, slot, `raw`) não fica mais guardado. Nada lia esses campos do banco;
os plugins continuam recebendo o evento inteiro pelo barramento.

## 26/11: bolas por minuto

Épico 0 do plano de 26/11 ("folga no banco"). O banco estava em 390 MB de 500, 349 MB só na `events`: 162 MB de
tabela, 150 MB de índices e 37 MB de TOAST. Nas últimas 24 h, três tipos eram quase tudo (~190 mil linhas por dia):

| tipo | por dia | quem lia do banco |
|---|---|---|
| `action.sent` | 66 mil (63 mil de `ball.throw`) | a página de Vendas, só `market.criar`, `market.cancelar` e `market.meus` |
| `capture_attempt` | 61 mil | `refresh_metric_hourly` (tentativas e ouro em bolas) e `rank_hunt_stats` (última chance por hunt) |
| `wild_fled` | 60 mil | ninguém |

Mudanças (migration `20261126190000_bolas_por_minuto.sql`):

- **`capture_attempt` vai para `kill_minute`**, na linha do minuto sem pokémon ativo nem dia sazonal (a mesma do
  consumo de itens). Colunas novas: `capture_attempts`, `capture_successes`, `balls_gold` e a última chance vista no
  minuto (`last_chance`, `last_ball_id`). `refresh_metric_hourly` e `rank_hunt_stats` leem `kill_minute` mais os
  `capture_attempt` que ainda estão em `events` (worker antigo). O plugin `rank` continua recebendo cada bola pelo
  barramento.
- **`wild_fled` deixou de ser gravado** (`NOT_PERSISTED`).
- **O `action.sent` de `ball.throw` deixou de ser gravado** (`QUIET_ACTIONS` em `events.py`): repetia o
  `capture_attempt`. O `action.blocked` continua.
- **Retenção** (`prune_events()`):
  - `action.sent` e `action.blocked`: 2 dias, menos os do Mercado que a página de Vendas lê por 30 dias. Antes o
    `action.sent` do Mercado saía em 2 dias (a página perdia os cancelamentos antigos) e o `action.blocked` de
    qualquer ação ficava 30 dias (103 mil linhas, 30 MB, quase todas de `shop.buy` com rate limit);
  - `unknown`: 2 dias, menos os avisos do jogo que a página de Vendas lê (`venda`, `marketComprado`, `aviso`,
    `mktSorteio`), que ficam 30;
  - `market.reply` da aba `item` (a fila de anúncios de um item, com o `raw` inteiro): 2 dias, desde 27/11
    (migration `20261127150000_painel_rapido.sql`). O worker grava o resumo em `market_asks` na hora; eram 10 mil
    linhas e 24 MB. As abas `meus`, `criado`, `vitrine` e `historicoGlobal` continuam 30 dias.

**Leituras do painel com RLS**: o painel lê como `authenticated`, e com RLS o Postgres não usa no índice um filtro
no `data` (`data->>'campo'` não é *leakproof*). Leitura de `events` filtrada por campo do `data` vai numa função
`security definer` que filtra as contas do dono (`market_sales_events`, `market_reference`), não direto pelo
PostgREST. Ver a migration `20261127150000_painel_rapido.sql`.

Com o worker novo, a `events` recebe uns 5 mil eventos por dia em vez de ~195 mil.

**Ordem do deploy**: primeiro a migration (merge na `main`), depois o worker. Um worker novo com o banco antigo
não consegue gravar as colunas novas de `kill_minute`: os minutos ficam no buffer local até a migration chegar.

**O espaço só volta com `VACUUM FULL`** (ou `CLUSTER`): o `DELETE` do prune só marca as linhas como livres, e os
índices de `events` (150 MB) estavam inchados pelas apagadas de todo dia. Não roda dentro da migration (o
`VACUUM FULL` não roda em transação, e trava a tabela): é feito à mão, depois do worker novo no ar.

Verificação: `supabase/tests/bolas_por_minuto_test.sql` grava as mesmas bolas como eventos numa conta e como
`kill_minute` em outra e exige as mesmas métricas e a mesma última chance; e confere o que o prune guarda.

## 01/12: card "Banco"

Épico 0, tarefa 0.4. A página **Métricas** ganhou um card "Banco" com o tamanho atual contra os 500 MB do plano grátis
(verde até 70%, amarelo até 85%, vermelho acima), as 6 maiores tabelas e os 6 tipos de evento mais gravados nas
últimas 24 h. Os dados vêm de `db_usage()` (migration `20261201160000_uso_do_banco.sql`, security definer, sem dado
de conta). A soma do tamanho por tipo na `events` inteira levava ~2 s, por isso o card conta só as linhas de 24 h,
que é o que faz o banco crescer.

Resultado do épico 0: em 26/11, 390 MB; depois do worker novo e de dois `VACUUM FULL`, 190 MB em 01/12 (`events` 113 MB,
~11 mil eventos por dia). A tarefa 0.3 (`market_pokemon_sales`) saiu no épico B (`20261127100000_preco_justo_pokemon.sql`).

## 03/12: kill_minute: 7 dias + totais diários

Migration `20261203120000_kill_minute_7_dias.sql`. `kill_minute` estava em 36 MB com 14 dias e só o Mercado e a
liquidez precisam do minuto a minuto (7 dias). Agora:

- `kill_minute` guarda hoje e os 7 dias inteiros antes (dia UTC). O corte é por dia inteiro para nunca deixar um dia
  metade em cada tabela.
- **`kill_day`**: uma linha por conta, dia, hunt e espécie ativa, com minutos com abate, abates, XP, ouro, poções e
  revives, bolas (ouro, tentativas, sucessos), soma do nível do ativo e a última chance de captura do dia. Fica 90 dias.
  São poucas dezenas de linhas por dia. Os drops por item não vão para lá (ninguém olha mais de 7 dias).
- `prune_events()` (04:23 UTC) soma em `kill_day` os dias que saem de `kill_minute` e apaga esses minutos na mesma
  transação. Um minuto que o worker reenvia atrasado para um dia que já saiu é somado ao total na passada seguinte.
- `hunt_actives` (melhor pokémon por hunt) e `rank_hunt_stats` (última chance para o rank e as gemas, 14 dias) leem
  `kill_minute` + `kill_day`. Com isso o melhor pokémon cobre os períodos de 30 e 90 dias do painel, e não só 14.
  Na parte de `kill_day` o período conta por dia inteiro (o dia do início entra todo).
- O histórico longo continua vindo de `metric_hourly` / `metric_day`, que não dependem de `kill_minute`.

Resultado esperado: `kill_minute` para de crescer em ~18 MB (metade de hoje). O espaço das linhas apagadas é
reaproveitado pelas novas; para devolver ao plano é preciso um `VACUUM FULL kill_minute` à mão.

Verificação: `supabase/tests/kill_day_test.sql` confere que o prune leva os dias velhos para `kill_day` sem mudar
`hunt_actives` nem a última chance, que rodar duas vezes não soma duas vezes e que o minuto atrasado entra no total.
