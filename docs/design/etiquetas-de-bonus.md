# Etiquetas de bônus no plano (épico E, parte 1)

Data: 01/12/2026. Frente 5 do backlog de 26/11 ("Transparência dos cálculos").

## Objetivo

Mostrar nos cards "Plano de XP" e "Plano da Outland" quais bônus estão valendo e se o número do plano os
contou. Cada etiqueta tem um de três estados:

| Estado | Marca | Quando |
|---|---|---|
| contado | ✓ | o número do plano já inclui o bônus |
| não contado | ✗ | o bônus muda o número, mas o plano ainda não sabe quanto |
| não muda este plano | – | o bônus existe, mas não mexe naquele número (ex.: VIP no plano da Outland) |

## De onde vêm os bônus

- **XP**: o jogo manda `estado.bonusXp` = `{tr, pk, partes: [{id, tr, pk, ate}]}`. Os ids são os do
  `FONTES_BONUS_XP` do app.js: `vip`, `boostXp`, `boostPokexp`, `guildBoost`, `twitch`, `kick`, `atrasados`,
  `sacrificio`, `sacrificioShiny`, `guild` (ranking e Boss Raid), `evento`, `raid`. Como no `bonusXpAgora` do
  app.js, as partes vencidas saem e o resto do total sem parte vira "outros". `tr` é do treinador, `pk` do
  pokémon. O bônus da guild por tipo e o de treinador entram por aqui quando o servidor os manda.
- **Boosts da Loja que não são de XP** (Loot Boost...): `estado.loja.boosts` = `{chave: até quando (ms)}`. O
  multiplicador vem no `welcome` em `tiposBoost` (`[{chave, mult, nome...}]`), que agora entra nas regras
  guardadas (`gamedata.WELCOME_RULES`, linha `regras` de `game_catalog`).
- **Dia sazonal**: `estado.diaSazonal`.
- **Shield do Novato**: `estado.loja.medianaServidor`; vale enquanto o nível do treinador está abaixo dela
  (`escudoSazonal` em `shared/dia-sazonal.mjs`).
- **Tier da Outland**: o multiplicador do tier escolhido.

O worker monta as etiquetas (`bonus_tags.py`) e grava a lista em `bonuses` no `gems.plan`, dos focos XP e Outland.
O painel só desenha (`BonusTags` em `PlanCard.tsx`).

## O que mudou no cálculo

1. **XP por abate pela fórmula × bônus de agora.** Antes, o plano de XP usava o XP médio medido na hunt, que
   carrega boosts que já acabaram (um XP Boost de 30 min do Top Catch subia a média de 6 h em ~4%). Conferido
   em 01/12 com `kill_minute`: sem boost, a fórmula do jogo bate exata (Cyndaquil 260: 26.850 por abate); com VIP,
   ×1,5. Com `bonusXp` conhecido, o XP por abate é `base_xp(nível) × tr` valendo agora (`xp_source: "bonus"`).
   Sem `bonusXp`, segue o medido como antes. Os bônus multiplicam todas as hunts por igual: mudam o XP/h e a
   previsão, não a hunt escolhida.
2. **Shield do Novato no simulador** (P1 da [análise de 25/11](../analise-guias-2026-11-25.md)). `Rules` ganhou
   `novice_shield`: com ele, o tipo do selvagem não conta no dia sazonal, nem para bater ×2 nem para apanhar ÷4; o
   nosso pokémon do tipo do dia continua com o ×2. Vale no foco XP, no da Outland e no plano até o marco.
3. **Loot Boost nos drops raros da Outland.** Com o boost ativo e o multiplicador conhecido, as gemas/h do plano
   da Outland multiplicam por ele (como o tier). Sem o `tiposBoost`, a etiqueta fica "não contado".

## O que fica de fora

- Boosts da Loja que não são de XP nem de loot (captura, spawn...) aparecem como "não contado".
- O perfil passa a guardar `loja.boosts`, `loja.medianaServidor` e `loja.alvoAtrasados` em `extra`, para
  conferência; o card lê só o `gems.plan`.

## Card "Outland" (estimativa, 03/12)

O card "Outland" da conta lê o `outland.potential`, não o `gems.plan`. Desde 03/12 ele também traz `bonuses`,
com as mesmas etiquetas do plano da Outland, ajustadas ao que a estimativa conta: ela projeta um dia comum com o
ativo no 150, então só o tier entra ("contado"). Dia sazonal, Shield do Novato e boosts da Loja aparecem como
"não muda", porque valem só no momento.

Antes, só a conta que lê o Mercado (o `market_prices` roda em uma conta por vez) refazia essa estimativa; nas
outras ela parou em 26/11. Agora as outras contas refazem a própria estimativa a cada `interval_min`, sem pedir
nada ao Mercado.
