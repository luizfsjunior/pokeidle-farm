# Top Catch no card e melhor pokémon por hunt (épico F, parte 1)

Status: feito em 01/12/2026. Itens F1 e F2 do plano do backlog (frente 4, "resto das automações").

## F1. Top Catch da semana

O card "Rank semanal" da página da conta só aparecia com o plugin `rank` ligado, e ele está desligado nas 4
contas desde 15/11. Agora o card se chama **Top Catch da semana** e sai sempre:

| Número | De onde vem | Precisa do plugin rank? |
|---|---|---|
| Espécies na semana | `rank.catch` com `pontua: true` (o tradutor grava sempre) | não |
| Pontuaram (lista) | os mesmos `rank.catch`, com o nome da espécie | não |
| Próximo marco e prêmio | `MARCOS_PREMIO_TOP_CATCH`/`MARCOS_TOP_CATCH` de `shared/top-catch.mjs` | não |
| Hunts com espécie nova | catálogo de hunts até o nível da conta, menos as espécies que pontuaram | não |
| Posição e diamantes da faixa | `rank.position` + `FAIXAS_TOP_CATCH` | sim |
| Fila pela captura mais rápida | `rank.plan` (`rank_queue.plan_queue`) | sim |

- O worker passa a guardar `shared/top-catch.mjs` em `game_files` (junto com `prey.mjs`, `oferenda.mjs` e
  `sacrificio-shiny.mjs`, que o F4 e o F5 vão ler). O painel lê as constantes por expressão regular
  (`web/lib/topcatch.ts`), sem executar o módulo; o que não reconhecer fica de fora do card.
- Plugin `rank` ligado com o `restock` em outro foco (hoje `capture`) **só observa**: pede o placar e a lista
  da semana (só leitura), calcula a fila e grava `rank.would`, sem `hunt.select` nem `auto.set`. O card mostra
  "observando" nesse caso, sem acusar o `restock_focus` como problema.
- O recarregamento a cada 30 s da página da conta continua só com o plugin ligado.

## F2. Melhor pokémon por hunt (medido)

`kill_minute` guarda os abates por minuto com a espécie do pokémon ativo. A função `hunt_actives(p_since,
p_account, p_hunt)` soma, por conta, hunt e ativo: minutos com abate, abates, XP, ouro líquido (abate − poções,
revives e bolas) e o nível médio do ativo. `security invoker`: a RLS de `kill_minute` limita às contas do
dono. Nenhuma tabela nova. Desde 03/12 também lê os totais diários de `kill_day` (retencao-eventos.md).

- A gaveta da hunt (`/hunts`, clicar no nome) ganhou **Melhor pokémon aqui**: até 8 linhas, XP/h primeiro (o
  objetivo das contas é o nível 300), com a diferença em % para o melhor, abates/h, ouro líquido/h e o tempo
  medido. Menos de 15 minutos medidos não entra (ruído de troca rápida).
- Até 03/12 a medição cobria no máximo 14 dias (`kill_minute`). Com `kill_day` cobre o período escolhido, até 90 dias.
- O nível médio aparece ao lado do nome: um ativo mais alto rende mais, e a tabela não normaliza isso.
- Em 01/12, uns 45% das linhas dos últimos 14 dias vinham sem ativo conhecido (`active_species_id = 0`) ou sem hunt, e ficam de fora.

### Simulado

Abaixo do medido, a gaveta mostra **Simulado para <conta>**: o mesmo comando `captor.rank` do melhor captor
(épico E), agora com o parâmetro opcional `hunt`, simula até 30 pokémon da conta naquela hunt e ordena pelo
tempo de luta. Serve para quem nunca lutou ali. Sem `hunt`, o comando continua usando a hunt mais alta liberada
da espécie (a Pokédex não muda). Só simula; não manda nada para o jogo.

## Fora desta parte

- **Prey** (F5), raids, oferenda e sacrifício (F4), repetidos (F3) e revenda (F6): dependem de protocolo
  que ainda não foi capturado no navegador, ou do preço justo para vender.
