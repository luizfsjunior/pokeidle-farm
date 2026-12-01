# Seller de pokémon (01/12/2026, épico B7)

## Problema

O `seller` só vende pedras. O preço justo de cada pokémon existe desde o épico B (`pokemon_prices`) e a lista de
protegidos desde o C1 (`protection.py`). Faltava juntar os dois: anunciar sozinho os pokémon que valem a venda,
sem nunca tocar num protegido.

## Protocolo

Lido do `app.js` (`cm-publicar`, 01/12): o mesmo `market.criar` do item, com `tipo: "pokemon"`, `pokemonId`,
`qtd: 1` e `dias` (a estadia na vitrine, de 1 a 30, paga à vista em Coins: `estado.mercado.taxaDiaria`, 100 mil
por dia). O `itemId` vai `undefined` no navegador e some do JSON; o worker faz igual (`MarketCreatePokemon`). O
navegador já tira da lista o ativo, os iniciais e quem está abaixo do mínimo do Mercado (nível 50, nota 3,5,
`estado.mercado.pokemonMin`). O anúncio de pokémon ainda não foi mandado pelo worker: o primeiro envio de verdade
confirma a resposta (`market` aba `criado`).

## Decisão

Plugin novo, `pokemon_seller`, separado do `seller` de pedras: liga, desliga e sai do ensaio sozinho. A cada
`interval_min` (60):

1. relê os protegidos marcados no painel e o preço justo da coleção. Sem um dos dois, pula o ciclo (fail closed);
2. lê os próprios anúncios (`market.meus`). Pokémon anunciado que foi marcado como protegido depois disso tem o
   anúncio cancelado;
3. fica de fora: todo protegido (manual, shiny, equipe, Coleção do jogo), o ativo, o inicial, nível ou nota abaixo
   do mínimo do Mercado, quem já está na vitrine e quem foi tentado há menos de `retry_h` (6 h);
4. preço = o justo (`price: fair`) ou o "esperar" (`price: patient`), **nunca abaixo do rápido**. Só com confiança
   "ok" (5 vendas parecidas ou mais);
5. anuncia só se o líquido depois da comissão por faixa passa de `min_net_gems` (50): pokémon comum (5 a 20 gemas)
   não paga o trabalho;
6. os de maior líquido primeiro, até `per_cycle` (1) por ciclo e `max_listed` (3) pokémon na vitrine (o jogo
   deixa 10, e 20 anúncios somando os itens), por `days` (7) dias, se sobrarem `min_gold_after` (1 milhão) de
   Coins depois da estadia.

Desligado por padrão e, ligado, começa em `dry_run`: grava `seller.would` (aparece na página Economia como
"Simulação: anunciaria ...") em vez de mandar. Grava `seller.pokemon_plan` a cada ciclo com a decisão de cada
pokémon de nível 50 ou mais (`vender`, `protegido`, `ativo`, `inicial`, `nota_baixa`, `sem_preco`,
`poucas_referencias`, `vale_pouco`, `vitrine_cheia`, `sem_coins`...).

Nunca compra nada, e nenhuma conta nossa compra pokémon de outra (ADR 0008).

## Config

| Campo | Padrão | O que faz |
| --- | --- | --- |
| `dry_run` | `true` | só registra |
| `interval_min` | 60 | minutos entre ciclos |
| `price` | `fair` | `fair` (justo) ou `patient` (esperar); nunca abaixo do rápido |
| `min_net_gems` | 50 | líquido mínimo depois da comissão |
| `days` | 7 | dias de vitrine (100 mil Coins por dia) |
| `max_listed` | 3 | pokémon na vitrine ao mesmo tempo (até 10) |
| `per_cycle` | 1 | anúncios novos por ciclo |
| `min_gold_after` | 1.000.000 | Coins que sobram depois da estadia |
| `retry_h` | 6 | horas antes de tentar o mesmo pokémon de novo |
| `min_level`, `min_grade` | do jogo | sobe o mínimo do Mercado, se quiser |

## Primeira leitura (01/12, dados reais)

Hoje quase nada passa: os pokémon de nível alto estão na equipe ou são o inicial (protegidos), e os outros de
nível 50+ ficam abaixo da nota 3,5 ou valem 5 a 10 gemas. O plugin fica pronto para quando aparecer um P4/P5 de
nota alta fora da equipe. Para ver o que ele faria, ligue em ensaio e olhe a página Economia.

## "Vender o Depot" anuncia antes (01/12)

O botão "Vender o Depot" vende por ouro tudo que está no Depot. Para não levar quem vale mais no Mercado, o comando
`depot.sell`, com a Venda de pokémon ligada, roda antes um ciclo só com os pokémon do Depot e sem o limite por
ciclo (`list_now`):

1. quem vale o Mercado é anunciado na hora (até a vitrine encher ou faltar Coins);
2. quem foi anunciado e ainda aparece no Depot vai para a Coleção, para a venda por ouro não levar;
3. quem vale o Mercado e não foi anunciado (vitrine cheia, sem Coins, recusado, tentado há pouco, ou tudo em
   ensaio) faz o comando falhar com `market_waiting` e nada é vendido. O painel mostra "Vender assim mesmo", que
   manda `force_market: true`;
4. sem conseguir ler protegidos, preços ou os próprios anúncios, o comando também não vende (fail closed).

Com a Venda de pokémon desligada, o botão vende como antes. A config de 01/12 nas 4 contas: ciclo de 15 min, 3 por
ciclo, 10 na vitrine.

## Fora daqui

- Reprecificar: o anúncio de pokémon só muda de preço a cada 30 min e a estadia já está paga; se não vender, ele
  volta no fim dos dias e o ciclo seguinte anuncia de novo pelo justo do dia.
- Lucro de evoluir antes de vender (B5) e "força por gema" (B6).
