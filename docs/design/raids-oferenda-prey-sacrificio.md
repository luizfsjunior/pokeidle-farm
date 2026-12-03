# Raids, Prey, Oferenda e Sacrifício (épico F4/F5)

Pedido de 03/12/2026: automatizar o resto da frente 4 (raids, oferenda, sacrifício, Prey). O plano era
capturar o protocolo num navegador, mas **não precisa**: o `app.js` que o worker já guarda em `game_files`
traz as mensagens que o cliente manda e os tratadores das respostas, e as regras estão nos módulos
`shared/*.mjs` (versão lida em 03/12/2026). O que ainda falta ver é o formato exato de algumas respostas, e isso
o próprio worker confirma no primeiro envio: todo `batalha` com um `k` novo já vira o evento `battle.<k>` com o
raw, e todo `t` novo vira `unknown` com o raw.

**Status:** decidido em 03/12 e implementado (plugins `prey`, `raid` e `sacrifice`); oferenda e sacrifício de
shiny ficam de fora. Decisões e números na seção "O que foi decidido" no fim.

## O que o jogo faz (lido do código público)

### Prey (`shared/prey.mjs`)

- Cartela diária (vira com o dia sazonal, 18:00 de Brasília). Uma cartela de graça; a 2ª custa 100 diamantes
  uma vez (`prey.desbloquear`).
- `prey.roletar {cartela, categoria: "tudo", dia, n}` sorteia de uma vez **9 espécies**, um bônus e as
  estrelas. **A roletada inteira é de graça** (custo 0); só pode uma por dia por cartela.
- Depois, `prey.escolher {cartela, dia, pk}` escolhe uma espécie da lista. O bônus vale **só para essa
  espécie** até o dia virar.
- Bônus: `dano` +10 a +50%, `defesa` −10 a −50% de dano recebido, `captura` +2 a +10%, `spawn` +1 a +5
  selvagens extras. Estrelas: 1★ 55%, 2★ 30%, 3★ 10%, 4★ 4,5%, 5★ 0,5%.
- Rolar de novo só uma parte (`categoria` `pokemon`, `bonus` ou `estrelas`) custa 1 M de ouro, dobrando a
  cada vez (`n` é o contador; o servidor recusa com `prey.mudou` se o `n` não bater).
- `prey.regioes {cartela, regioes}` limita o sorteio a algumas regiões (mínimo 2).
- O estado fica em `automation.prey` (`{dia, cartelas:[{lista, pk, bonus, est, n}]}`). As 4 contas nunca
  usaram: o campo não existe nos welcomes de hoje.
- Respostas (`batalha`): `preyRoletou`, `preyEscolheu`, `preyDesbloqueou`, `preyRegioes`, `preyOpcoes`.

### Sacrifício (`shared/sacrificio.mjs`)

- `sacrificio.sacrificar {pokemonIds}` (até 50 por pedido) queima pokémon e dá pontos pela **nota**: 3,5 = 20
  pontos, 4,0 = 50, 4,5 = 120, 5,0 = 220, até 6,4 = 1.000. Abaixo de 3,5 não dá ponto (o servidor recusa).
- Pontos acumulam até 1.000. `sacrificio.resgatar` troca os pontos pelo nível alcançado e **zera a barra**:

  | Nível | Pontos | Boost de XP ×1,2 por |
  | --- | --- | --- |
  | 1 | 50 | 8 h |
  | 2 | 125 | 24 h |
  | 3 | 250 | 60 h |
  | 4 | 500 | 144 h (6 dias) |
  | 5 | 1.000 | 336 h (14 dias) |

  O boost soma ao que falta, com teto de 30 dias.
- Fora do sacrifício: lendário/mítico, inicial, ativo, quem está numa casa, quem está na equipe, quem segura o
  XP Share e quem está na lista de protegidos do jogo (`oferenda.protegidos`).
- Osso de Sacrifício (item 70018): `sacrificio.osso` dá 10 pontos cada.
- Respostas: `sacrificio` (`ids`, `pontos`, `nivelAntes`, `nivelDepois`), `sacrificioResgate` (`nivel`),
  `sacrificioOsso`.

### Sacrifício de shiny (`shared/sacrificio-shiny.mjs`)

- `sacrificioShiny.sacrificar {pokemonIds}` (até 5): cada shiny vira 1 fragmento de Ovo Shiny e liga um boost
  de XP ×1,2 e +10% de farm. `sacrificioShiny.escolher {opcao: "boost" | "fragmentos"}` decide entre manter o
  boost ou levar os fragmentos.
- Como o worker trata todo shiny como protegido firme, **a proposta é não automatizar** (ver decisões).

### Oferenda (`shared/oferenda.mjs`)

- Roleta de 5 casas. `oferenda.girar {pokemonIds}` com 1 a 5 pokémon: a chance de sair pedra é
  **n ÷ 5** (5 pokémon = pedra garantida). A pedra é de um dos tipos dos oferecidos, com peso igual por
  pokémon; shiny dá Shiny Stone do tipo.
- `oferenda.tudo` faz o lote no servidor: até 50 giros com os piores elegíveis pela nota.
- O próprio jogo já deixa de fora: shiny, potência 5, quem segura item, refinado, com TM, inicial e espécie
  sem pedra.
- Respostas: `oferenda` (`itemId`, `pedra`, `pedraShiny`, `fatias`, `indice`) e `oferendaLote`.

### Raid Gigantamax (`shared/raid.mjs`)

- Uma por semana. Inscrição de terça 12:00 a segunda 16:00 (Brasília) com `raid.inscrever`, que gasta
  **1 Bronze Boss Token** (item 70000, o mesmo dos bosses). O pokémon não se perde.
- Equipe de até 5 com `raid.equipe {pokemonIds}` até segunda 20:00, quando a batalha começa sozinha.
- Prêmio para todos os inscritos: até **+20% de XP e +5% de farm por 12 h**, pelo quanto de vida o
  Gigantamax perdeu (curva `bonusDoRaid`). O jogo avisa com `batalha` `raidBonus`.
- `raid.info` traz o estado da edição (o cliente pede ao abrir a tela).

### Para os outros itens do épico F

- **Repetidos**: vender um pokémon é `shop.sellPokemon {pokemonId}` (o Depot inteiro já é `depot.sell`).
- **Revenda**: comprar é `market.comprar {id, qtd, preco, moeda}`. A regra do ADR 0008 continua: nunca comprar
  anúncio de uma das 4 contas.
- **2FA**: o cliente manda descarte (sacrifício, oferenda, venda) e compra por `enviarProtegido`, que só pede
  código se a conta ligou a verificação em duas etapas para essa ação. As contas do farm não têm; se tiverem, o
  servidor recusa e o worker grava a recusa.

## Proposta de automação

Ordem pelo ganho para o nível 300 e pelo risco (o que não tira nada da conta vem primeiro).

1. **Prey diário** (plugin `prey`): logo depois da virada do dia, faz a roletada inteira de graça na cartela 1.
   Cada hunt tem uma espécie só (são ~1.000 hunts), então a chance de a hunt atual estar entre as 9 é de ~1%.
   Escolher "a espécie da hunt atual" quase nunca acerta. Para o Prey valer, o worker precisa **ir caçar a
   espécie escolhida**: entre as 9, a que tem hunt liberada para a conta com o melhor XP por hora já com o
   bônus (o simulador de combate já faz essa conta por hunt), e o foco XP passa o dia nela. Isso mexe na
   escolha de hunt do `restock`, então fica para depois da decisão 1. Nunca gasta ouro em nova roletada e nunca
   desbloqueia a 2ª cartela.
2. **Raid semanal** (plugin `raid`): na terça depois das 12:00, se tiver token, inscreve e monta a equipe com os
   5 de maior poder (a mesma conta do simulador de combate). Disputa o token com o plugin `boss`: a proposta é a
   raid ter prioridade, guardando 1 token a partir de terça até a inscrição.
3. **Sacrifício** (plugin `sacrifice`): queima do Depot os pokémon de nota ≥ 3,5 que **não são protegidos**
   (lista do worker e a do jogo) e que o `pokemon_seller` não colocou à venda; quando a barra passar de um
   nível escolhido, resgata. Conflita com a venda de pokémon (as duas querem os mesmos pokémon de nota alta):
   precisa de decisão.
4. **Oferenda** (plugin `offering`): de tempos em tempos, oferece de 5 em 5 os piores do Depot pela nota (a
   regra do próprio jogo, mais os protegidos do worker), sempre com 5 para a pedra sair garantida. Disputa os
   mesmos pokémon com a venda do Depot ao NPC (`depot.sell`): pedra vale gema no Mercado, o NPC paga ouro.

Tudo começa em ensaio (`dry_run`), como os outros plugins que tiram coisa da conta: grava o que faria, sem
mandar. O primeiro envio real de cada mensagem confirma o formato da resposta pelo `battle.<k>` gravado.

## Decisões para o Luiz

1. Prey: pode o worker passar o dia caçando a espécie do Prey quando ela render mais XP por hora que a hunt de
   hoje? (proposta: sim, só no foco XP e só com a roletada grátis)
2. Raid × bosses: a raid fica com o token da semana? (proposta: sim, +20% de XP por 12 h vale mais que um boss)
3. Sacrifício × venda de pokémon: quem fica com os de nota ≥ 3,5? E resgatar em qual nível? (proposta: o
   sacrifício fica com os de nota 3,5 a 4,4 que não venderam em 3 dias, e resgata ao chegar no nível 4)
4. Oferenda × venda ao NPC: oferecer os piores em vez de vender? (proposta: comparar no painel antes, pelo preço
   das pedras no Mercado, e só então ligar)
5. Sacrifício de shiny: fica manual? (proposta: sim)

## O que foi decidido (03/12/2026)

Respostas do Luiz: 1) pode ligar o Prey; 2) e 3) "vê o que compensa com o que temos, cuidado com shiny";
4) sacrifício de shiny fica manual. A conta com os dados de 03/12:

- **Raid × bosses:** o plugin `boss` não está ligado em nenhuma das 4 contas, então o token não tem outro uso
  hoje. Só uma conta tem token (1). A raid fica com ele: +até 20% de XP por 12 h, sem perder nada. Se o
  `boss` for ligado um dia, os dois disputam o mesmo token, e isso volta a ser decisão.
- **Sacrifício × venda:** de 2.253 pokémon nas 4 contas, **só 1** tem nota 3,5 ou mais fora da equipe (nota
  4,41). Quase tudo que a captura traz fica abaixo de 3,0. E o Mercado só aceita nível 50 e nota 3,5, então
  a venda só pega os de nível alto. Divisão sem conflito: nível 50 ou mais fica com o `pokemon_seller`;
  abaixo disso, nota 3,5 ou mais vai para o sacrifício (antes ia por ouro no "Vender o Depot"). Resgate no
  nível 3 (250 pontos = 60 h de boost): os níveis altos rendem mais horas por ponto (0,16 h/ponto no 1,
  0,24 no 3, 0,34 no 5), mas com tão pouca entrada o nível 5 levaria meses. Os Ossos de Sacrifício (item
  70018, 10 pontos) entram também.
- **Prey:** liga com a roletada grátis. A escolha usa o plano do foco XP (`gems`, objetivo `xp`, o das 4
  contas): a espécie cuja melhor hunt alcançável rende mais XP/h. O `gems` aplica o bônus estimado
  (`weekly_model.prey_kph_mult`: dano conta a metade, cada selvagem extra 5%; defesa e captura, nada) e troca
  de hunt se passar a atual pela histerese (15%).
- **Shiny:** nunca entra no sacrifício (é protegido firme). O sacrifício de shiny não tem plugin.

### Plugins

| Plugin | Faz | Config (padrão) |
| --- | --- | --- |
| `prey` | roletada grátis da cartela 1 e a escolha da espécie | `dry_run` (true), `check_s` 60, `confirm_s` 60, `retry_min` 30 |
| `raid` | `raid.info` uma vez por edição e `raid.inscrever` com token | `dry_run` (true), `check_s` 600, `retry_min` 60 |
| `sacrifice` | sacrifica, oferece ossos e resgata | `dry_run` (true), `interval_min` 30, `redeem_level` 3, `use_bones` true, `retry_h` 6 |

Eventos: `prey.would/sent/done/failed/no_pick`, `raid.would/joined/refused/skipped/failed`,
`sacrifice.would/sent/failed`, `raid.info` (a resposta `t: "raid"`) e `battle.preyRoletou` etc. O `gems.plan`
ganhou `prey` (espécie, bônus, estrelas e o multiplicador usado).
