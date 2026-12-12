# Protocolo WebSocket do pokeidle.io

> 🟡 Mapeamento inicial baseado no código do [DiuleJR/pokeidle-manager-online](https://github.com/DiuleJR/pokeidle-manager-online) (commit `ca6e7f0`, 10/11/2026). Créditos ao autor, que fez esse trabalho de engenharia reversa.
>
> ✅ Em **12/11/2026** o worker rodou pela primeira vez contra o jogo (IP residencial, `observe_only`, conta nível 2 na hunt `magikarp`). O que foi visto nessa sessão está marcado como confirmado, e a seção [Observado na sessão real](#observado-na-sessão-real) traz o que o mapeamento original não tinha. O resto continua ⬜.
>
> Este repositório também é AGPL-3.0 ([ADR 0009](decisions/0009-licenca-agpl.md)). Código reaproveitado de lá deve manter o aviso de origem no arquivo.

> ⚠️ Nunca cole aqui tokens, cookies ou mensagens com dados de conta. O repositório é público.

## Convenções

- Todas as mensagens são JSON com um campo `t` (tipo).
- Eventos de combate chegam agrupados num frame `t: "batalha"`, com uma lista `ev` em que cada item tem um campo `k` (tipo do evento).
- O estado da conta chega inteiro no `welcome` e depois em patches parciais (`t: "estado"`).

## Conexão

| Item | Valor | Confirmado |
|---|---|---|
| URL | `wss://pokeidle.io` | ✅ |
| Heartbeat | ping de WebSocket a cada 30 s; sem pong em 90 s, a conexão é dada como morta (valores do DiuleJR) | ⬜ |
| Tamanho de frame | o `welcome` é um snapshot grande (**~450 KB** numa conta nível 2), então é preciso desligar o limite de tamanho (`max_size=None`) | ✅ |

## Sessão e token

O jogo guarda a sessão no `localStorage` de `pokeidle.io`:

| Chave | Conteúdo |
|---|---|
| `sessao` | JSON com `nick` e `token` (entre outros) |
| `id-dispositivo` | identificador aleatório do navegador |

Para extrair, rode no console do navegador, com o jogo aberto e logado:

```js
const s = JSON.parse(localStorage.getItem('sessao'));
console.log({ nick: s.nick, token: s.token, dispositivo: localStorage.getItem('id-dispositivo') });
```

### Passo a passo para extrair o token de várias contas

1. Use **um perfil do Chrome ou uma janela anônima por conta**. Logar uma segunda conta no mesmo perfil sobrescreve a `sessao` da primeira.
2. Entre em pokeidle.io/app e faça o login na mão (o Turnstile aparece normalmente).
3. Abra o console (F12), rode o comando acima e guarde `nick`, `token` e `dispositivo` no `.env` ou no painel. **Nunca no repositório.**
4. **Feche a aba ou a janela sem clicar em "Sair".** Sair provavelmente invalida o token (a confirmar), e uma aba aberta disputa a sessão com o worker (close 4001).
5. Repita para cada conta de farm.

Sem computador? O [deploy.md](deploy.md) tem um bookmarklet para extrair o token pelo celular.

As senhas ficam no gerenciador de senhas, nunca no worker (ver [ADR 0007](decisions/0007-contas-farm-email-senha.md)).

Comportamento conhecido:
- A sessão dura **cerca de 30 dias**.
- O servidor renova o token sozinho com a mensagem `sessao.renovada`. **É preciso guardar o token novo**, senão o antigo vence.
  - Até 12/12/2026 o worker nunca registrou um `sessao.renovada` (nenhum `session.token_renewed` em ~1 mês e ~1.000 conexões), e o token da `_1` (gravado em 17/11) virou `auth.sessaoInvalida` em 12/12. Até então o handshake descartava tudo o que chegava antes do `welcome`; agora um `sessao.renovada` nessa fase também é gravado, e os outros frames ignorados vão para o log. Se mesmo assim nada chegar, o token precisa ser trocado à mão a cada ~25 dias (ver [deploy.md](deploy.md), seção 2).
- O mesmo token aberto em dois lugares derruba o outro com o close code **4001** ("login externo"). Na prática: **não abra a conta de farm no navegador enquanto o worker estiver rodando**. ✅ Confirmado: abrir o jogo no navegador derrubou o worker na hora, e ele parou em `NEEDS_LOGIN` sem reconectar.
- ✅ Abrir a conta no navegador e fechar a aba **sem "Sair"** não invalidou o token do worker: ao religar, ele reconectou com o token do Vault. É o jeito seguro de mexer na conta na mão (trocar de hunt, configurar automação): parar o worker, usar o navegador, fechar sem sair e religar.
- O `id-dispositivo` entra na detecção de multiconta (Termos, seção 9). Cada conta deve usar sempre o mesmo `dispositivo`. Não gere um novo a cada conexão.

## Handshake

```
cliente → { t: "hello", nick, token, delta: 1, dispositivo }
servidor → { t: "welcome", estado: {...}, hunts: [...], itensNossos: [...], mercado: {...} }
```

- `delta: 1` tem função desconhecida (valor observado).
- Frames que chegam antes do `welcome` podem ser ignorados.
- Espera de até 15 s pelo `welcome`.

### Campos úteis do `welcome`

| Campo | Conteúdo |
|---|---|
| `estado.nick`, `estado.level` | identificação e nível |
| `estado.huntSlug` | hunt atual |
| `estado.pokemons[]`, `estado.activeId` | pokémons e o ativo |
| `estado.items` | inventário `{id: quantidade}` |
| `estado.automation` | config da automação do próprio jogo |
| `estado.centroLivreEm` | horário do servidor em que a trava de combate acaba (renovado a cada golpe recebido; ver fase 3b) |
| `estado.servidorAgora` | relógio do servidor (ms), para calcular o offset |
| `hunts[]` | hunts disponíveis (`slug`, ...) |
| `itensNossos[]` | itens próprios do servidor (ids ≥ 70000: nome, ícone, categoria, raro) |
| `mercado` | catálogo e limites do Mercado (preço mínimo, espera de compra) |

## Erros e recusas

Recusas chegam como `{ t: "erro", chave: "..." }`:

| `chave` | Significado | O que fazer |
|---|---|---|
| `auth.sessaoInvalida`, `auth.precisaLogin` | token inválido ou vencido | marcar `needs_login`, **não reconectar** |
| `auth.contaBanida` | conta banida (pode vir `motivoBan`) | parar a conta |
| `auth.ipBanido`, `auth.provedorBanido` | rede ou provedor banido | parar tudo naquela rede |
| `auth.contaExcluida` | conta excluída | parar a conta |
| `login.precisaNick` | conta sem nick | escolher o nick no jogo |
| `login.limiteOnlineIp`, `login.limiteOnlineIpLista` | rede no limite de contas online | tentar de novo com espera crescente (1 min, dobrando até 15 min). As vagas só liberam quando as sessões do IP vencem, o que pode levar horas (23/11) |

Close codes:

| Código | Significado |
|---|---|
| 4001 | login externo (token aberto em outro lugar), confirmado pelo DiuleJR |
| 4003, 1008 | tratados como rejeição; causa não documentada (4003 pode ser provedor banido) |
| 1012, 1013 | servidor reiniciando. O worker espera 60–90 s antes de voltar: em 23/11, voltar em ~10 s deu timeouts de welcome e deixou sessões presas no IP |
| HTTP 401/403 no upgrade | credencial rejeitada |

Depois de uma rejeição, o DiuleJR espera 5 min antes de tentar de novo. Em quedas comuns de rede, espera 10 s.

## Mensagens servidor → cliente

| `t` | Conteúdo |
|---|---|
| `welcome` | snapshot completo (ver acima) |
| `estado` | patch parcial. ✅ O formato real é **aninhado**: `{ t: "estado", estado: { ...campos alterados } }`. `pkMud` (pokémons alterados, merge por `id`), `pkFora` (ids que saíram) e `huntSlug` ficam **dentro** de `estado`, não no topo |
| `batalha` | `ev[]` com eventos de combate (ver abaixo) |
| `campo.init` | entrou num mapa (`mapa`, `slug`). ✅ No Centro Pokémon vem `slug: "centro"` e `centro: true`, o que **não é uma hunt** |
| `sessao.renovada` | token novo em `token` |
| `erro` | recusa (ver acima) |
| `orbs` | resposta da carteira de Gemas |

### Eventos de `batalha` (campo `k`)

| `k` | Campos | Uso |
|---|---|---|
| `hunt` | `slug`, `nome` | confirmação da troca de hunt |
| `ataque` | `slot`, `hpAlvo` | dano no selvagem |
| `morte` | `quem` (`selvagem`), `slot`, `nome`, `xpTreinador`/`xp`, `ouro`, `ouroVendaAuto`, `drops[]` | abate: XP, gold e drops (**base da telemetria**). ✅ Campos reais na [sessão real](#observado-na-sessão-real) |
| `bola` | `slot`, `ballId`, `sucesso`, `shiny`, `chance` | resultado de captura |
| `fugiu` | `nome`, `level` | o selvagem fugiu |
| `centro` | `motivo` | foi para o Centro Pokémon |
| `compra` | — | confirmação de `shop.buy` |
| `venda` | — | confirmação de venda |

Também aparecem `aviso`, `marketComprado` e `mktSorteio`, relacionados ao Mercado. O `aviso` dentro de `batalha` (`{"k":"aviso","msg":...}`) é a resposta do jogo a uma ação recusada; o worker grava como `game.notice` com o texto (19/11).

**Depot e Coleção (19/11).** Não existe lista separada do depot: ele é `estado.pokemons` com `slot` nulo (menos o ativo). O welcome já traz todos; o `pkMud` e o `pkFora` mantêm a lista. O botão do Depot (`#centro-depot`) só aparece no Pokécenter, e é por isso que `team.move` só funciona lá.

## Mensagens cliente → servidor

| `t` | Campos | Uso | Confirmado |
|---|---|---|---|
| `hello` | `nick`, `token`, `delta`, `dispositivo` | handshake | ✅ |
| `hunt.select` | `slug` | trocar de hunt: `{"t":"hunt.select","slug":"meowth"}`. Resposta: `campo.init` do mapa novo, `batalha` `{k:"hunt", slug, nome, trocaLivreEm}` e `estado` (com `huntSlug` só se mudou). Funciona direto de uma hunt para outra, sem passar pelo Centro | ✅ (DevTools, 14/11) |
| `centro.ir` | — | ir ao Centro Pokémon: `{"t":"centro.ir"}`. Resposta: `campo.init` com `slug:"centro"`, `batalha` `[{k:"centro",motivo:"visita"},{k:"joy"}]` e `estado` com `noCentro:true` | ✅ (DevTools, 14/11) |
| `ball.throw` | `ballId`, `slot` | jogar bola no selvagem abatido (janela de 30 s, `TEMPO_CHAO_MS` no app.js; 1,2 s entre arremessos (wiki); uma tentativa por corpo). ✅ 22/11/2026, `luizfsjunior_2` **sem VIP**: `{"t":"ball.throw","ballId":1,"slot":67}` foi aceito; volta `batalha` com `[{"k":"bola","ballId":1,"slot":67,"sucesso":false,"chance":0.004,"shiny":false},{"k":"fugiu",...}]` e um `estado` com `balls`. O `slot` é o mesmo da `morte`. Só a bola **automática** exige VIP | ✅ (navegador) |
| `shop.buy` | `kind` (`item` ou `ball`), `id`, `qty` | comprar na loja do NPC. Ex.: `{"t":"shop.buy","kind":"ball","id":1,"qty":1}` e `{"t":"shop.buy","kind":"item","id":200,"qty":1}`. A resposta é um `estado` com `gold` e o mapa **inteiro** de `balls` (inclusive as zeradas) ou de `items`. Ainda não se sabe se vem também um `batalha` `k: compra`. ✅ Enviado pelo worker em 13/11/2026 (1.000 Great Balls): o `estado` com o estoque novo chegou em menos de 1 s | ✅ (DevTools e worker) |
| `shop.sellAllPokemons` | — | vender todos os pokémons do Depot (fora equipe e Coleção). Resposta: `batalha` `k: "venda"` com `qtd` e `ganho`; os pokémons saem do estado depois (`pkFora`). O comando `depot.sell` confirma pela resposta (20/11: 96 vendidos por 2,76 M) | ✅ (worker, 20/11) |
| `auto.set` | o objeto `estado.automation` inteiro, com os campos alterados | configurar a automação nativa do jogo. **Sempre parta do objeto atual**, nunca monte do zero. ✅ Os campos vão **achatados no topo** da mensagem, não dentro de `automation`: `{"t":"auto.set","autoBallSemParar":false,"ballIds":[1,2,3,4],"autoPotion":true,"potionIds":[...],"hpLimiar":0.6,...}`, com **todos** os campos da `automation` (o navegador manda tudo mesmo mudando um só). ✅ Enviado pelo worker em 13/11/2026: o servidor responde com um `estado` trazendo a `automation` nova | ✅ (DevTools e worker) |
| `topcatch.pedir` | — | lista das espécies da semana no Top Catch. Resposta: `{"t":"topCatch","s":"2026-11-08","ini":false,"n":12,"m":12,"e":[["10",9502],["66",8630],...],"ant":null,"meu":null,"campeoes":[{posicao,nick,valor,diamantes,level,looktype,vs}]}`, com `e` = `[chave da espécie, minuto da semana em que pontuou]` | ✅ (navegador, 14/11) |
| `ranking.pedir` | `aba` (`capturas`, `nivel`, `bosses` com `bossKey`, `pvpMensal`, ...) | ranking. Resposta: `{"t":"ranking","aba":"capturas","semana":"2026-11-15","linhas":[{nick,level,valor,looktype,vs,rank}]}` (o navegador pede a cada minuto com a tela aberta). A aba `capturas` é o Top Catch da semana, até o último premiado (top 100), com `valor` = espécies. A posição não vem: o cliente calcula (`tcPosicaoCom` no `app.js`): o índice do próprio nick se o `valor` bate com o `n` da semana; senão 1 + quantos têm `valor` maior, ou igual com `level` ≥ o seu; acima de 100 está fora, e faltam `valor` da última linha − `n` + 1 espécies. O worker manda a aba `capturas` desde 15/11 (`rank.board` → `rank.position`) | ✅ (navegador, 14/11; `app.js` v1.420.0, 15/11) |
| `market.itens` | `elemento`, `categoria`, `elementos?` | listar itens do Mercado | ⬜ |
| `market.medias` | — | médias de preço de venda dos últimos 7 dias, por item. Resposta (lida do `app.js` v1.420.0; **a confirmar com uma real**): `{"t":"market","aba":"medias","dias":7,"medias":{"142":{"orb":{"media":..,"unidades":..},"gold":{...}}}}` (`orb` = gemas; moeda sem vendas não vem). O cliente repede no máximo a cada 5 min com a mochila aberta. O worker pede a cada hora desde 15/11 (fase 7) | 🟡 |
| `market.item` | `itemId`, `moeda` | anúncios abertos do item. Resposta `market` aba `item`: `{moeda, itemId, linhas: [{id, qtd, preco, moeda, estado: "aberto", itemId, tipo, ficha: {nome, tipo, categoria, npc}, vendedor, vendedorId, criadoEm, compravelEm, expiraEm: null, dias: null, comprador, favoritos, pokemonId}]}` (15/11: 60 anúncios de Water Stone, 4.607 unidades, todos a 2 gemas) | ✅ (worker, 15/11) |
| `market.listar` | `tipo`, `moeda`, `ordem` (`recentes`, `baratos`, `caros`), `busca`, filtros (`soShiny`, `soP5`, `ivMin`, ...), `pagina` | vitrine | ⬜ |
| `market.meus` | — | meus anúncios: `market` aba `meus` `{linhas: [...], altoFalanteAte}`. Respondeu vazio logo depois de um `market.criar` (a criação ainda não tinha sido processada) | 🟡 (worker, 15/11) |
| `market.criar` | `tipo` (`item`), `itemId`, `pokemonId`, `casaId`, `bicicletaId` (null para item), `qtd`, `preco`, `moeda` (`orb`/`gold`), `dias` (null para item) | anuncia. Resposta `market` aba `criado` `{anuncio: {id, qtd, preco, moeda, estado: "aberto", itemId, ficha, vendedor, criadoEm, compravelEm (+2 min: retenção), editavelEm (+30 min: só depois dá para mudar o preço), expiraEm: null}}`, e um `estado` com o item saindo do inventário. Item não expira | ✅ (worker, 15/11) |
| `market.cancelar` | `id` | cancela um anúncio próprio: funciona a qualquer momento (antes do `editavelEm` também), sem resposta própria; o item volta ao inventário pelo `estado` | ✅ (worker, 15/11) |
| `pokemon.evoluir` | `pokemonId`, `alvoId` (espécie de destino) | evolui o pokémon: o servidor confere o nível e gasta a pedra do tipo. A espécie nova chega pelo `estado`. ✅ Enviado pelo worker em 17/11/2026 (plugin `evolve`): Charmander → Charmeleon no nível 55, com Fire Stone | ✅ (worker) |
| `team.active` | `pokemonId` | troca o pokémon ativo (o de batalha). Lido do `app.js` em 17/11; enviado pelo plugin `team_train` e pelo painel | 🟡 (app.js) |
| `team.move` | `pokemonId`, `slot` (0 a 4, ou `null` para tirar) | põe o pokémon num slot da equipe ou tira. **Só no Pokécenter** (o Depot é um botão do centro): fora dele o jogo responde `{"k":"aviso","msg":"acesse o Depot no Centro Pokemon de Cerulean"}` e não muda nada (visto em 18/11). Enviado pelo painel | ✅ (18/11) |
| `centro.ir` | — | vai da hunt para o Pokécenter de Cerulean (o botão "Ir ao Centro"). Lido do `app.js` em 19/11; enviado pelo comando `team.apply`, que confirma pelo `noCentro` e tenta de novo (a trava de combate ignora em silêncio) | 🟡 (app.js) |
| `centro.curar` | — | cura a equipe no Pokécenter (Enfermeira Joy). Com a equipe de pé e `automation.autoVoltarHunt`, o jogo volta para a hunt. Enviado pela vigia (`watchdog`) e pelo comando `center.heal` | 🟡 (app.js) |
| `colecao.mover` | `pokemonId`, `para` (`"colecao"` ou `"depot"`) | marca o pokémon como da Coleção ou do Depot (é uma marca: ele não muda de lugar). **A Coleção é a lista `estado.automation.pokemonTravado`** (ids), não um campo do pokémon; quem está nela não vai no `shop.sellAllPokemons`. Resposta: `batalha` `k: "colecao"` com `id` e `naColecao` (e `pasta`, `recusado`); a lista nova vem depois. O worker confirma pela resposta e atualiza a lista local (app.js `moverColecao`/`aoResponderColecao`, conferido no jogo em 20/11) | ✅ (worker, 20/11) |
| `chocadeira.colocar` | `slot` (0 a 5), `ovo` (`p2`, `p3`, `p4` ou `shiny`) | põe um ovo da mochila numa vaga. Estado: `chocadeira {total, ovos: [{slot, ovo, inicio, fim, luz?}]}`. Resposta `batalha` `k: "ovoColocado"` (`ovo`, `slot`, `fim`); choca sozinho no fim (`k: "ovoChocou"` com o `pokemon`). Ovos: itens 70091 (P2, 20 M, 6 h), 70092 (P3, 120 M, 12 h), 70093 (P4, 250 M, 24 h), 70094 (shiny, 48 h), comprados pelo `shop.buy` (app.js e `shared/chocadeira.mjs`, 20/11) | 🟡 (app.js) |
| `boss.entrar` / `boss.auto` / `boss.sair` | `key` (o boss); `boss.auto` também `ativo` | entra no boss (gasta 1 Bronze Boss Token, item 70000), liga ou desliga a repetição automática, sai. Lido do `app.js` em 17/11 e 27/11; o plugin `boss` manda os dois primeiros fora do ensaio (docs/design/protegidos-e-bosses.md). Estado em `estado.boss` {auto, autoKey, arena, vitorias}; regras em `bossesJogaveis` do welcome | ⬜ |
| `outland.tier` | `tier` (id: 100 + número da Outland, 101 a 140; o servidor ainda aceita os degraus antigos 1–8) | escolhe o tier da Outland (seletor `#f-outland` do Mapa). O jogo confirma pelo `estado.outlandTier` e por um `batalha` `k: "outlandTier"` com o `nome`. Enviado pelo plugin `outland_tier` (sobe para o maior liberado) e pelo comando `outland.tier` | 🟡 (app.js, 26/11) |
| `orbs.painel` | — | carteira de Gemas (somente leitura) | ⬜ |
| `prey.roletar` / `prey.escolher` | `cartela`, `dia` (dia sazonal `AAAA-MM-DD`); roletar também `categoria` (`tudo`, `pokemon`, `bonus`, `estrelas`) e `n`; escolher também `pk` | Prey do dia: a roletada `tudo` é grátis, uma por dia; depois escolhe a espécie da lista. Respostas `batalha` `preyRoletou` / `preyEscolheu`; estado em `automation.prey`. Regras em [raids-oferenda-prey-sacrificio.md](design/raids-oferenda-prey-sacrificio.md) | 🟡 (app.js, 03/12) |
| `prey.regioes` / `prey.desbloquear` | `cartela`, `regioes[]` (mín. 2) / — | limita o sorteio a regiões; libera a 2ª cartela por 100 diamantes | 🟡 (app.js, 03/12) |
| `sacrificio.sacrificar` / `sacrificio.resgatar` / `sacrificio.osso` | `pokemonIds` (até 50) / — / — | queima pokémon de nota ≥ 3,5 por pontos; resgatar troca a barra por boost de XP ×1,2. Respostas `sacrificio`, `sacrificioResgate`, `sacrificioOsso` | 🟡 (app.js, 03/12) |
| `sacrificioShiny.sacrificar` / `sacrificioShiny.escolher` | `pokemonIds` (até 5) / `opcao` (`boost` ou `fragmentos`) | sacrifício de shiny (fragmento de Ovo Shiny + boost) | 🟡 (app.js, 03/12) |
| `oferenda.girar` / `oferenda.tudo` / `oferenda.protegidos` | `pokemonIds` (1 a 5) / — / — | roleta de pedras: chance de pedra = n ÷ 5. `tudo` faz o lote dos piores no servidor. `protegidos` lê a lista de protegidos do jogo. Respostas `oferenda`, `oferendaLote` | 🟡 (app.js, 03/12) |
| `raid.info` / `raid.inscrever` / `raid.equipe` | — / — / `pokemonIds` (até 5) | raid Gigantamax semanal: inscrição (1 Bronze Boss Token) de terça 12:00 a segunda 16:00, equipe até segunda 20:00. Prêmio `batalha` `raidBonus` | 🟡 (app.js, 03/12) |
| `shop.sellPokemon` | `pokemonId` | vende um pokémon ao NPC | 🟡 (app.js, 03/12) |
| `market.comprar` | `id`, `qtd`, `preco`, `moeda` (o cliente manda também `sorteioUi: 1`) | compra um anúncio | 🟡 (app.js, 03/12) |

## Regras que o worker tem que respeitar

- **Trava de combate:** `hunt.select` e `centro.ir` só funcionam depois de `estado.centroLivreEm`, e cada golpe recebido renova a trava. Coloque o pedido numa fila e envie quando a trava acabar. **Mandado durante a trava, o `hunt.select` é ignorado em silêncio**: não vem `erro` nem `hunt.changed` (visto em 15/11 18:50:46, com a trava 2,2 s à frente, logo depois de uma reconexão). Por isso o worker confirma a troca pelo `hunt.changed`, tenta de novo depois de 15 s sem resposta e usa um timer para o fim da trava (o golpe que fecha a janela livre chega no mesmo frame que a renova).
- **Intervalo entre trocas de hunt:** o `k:"hunt"` traz `trocaLivreEm` = agora + 10 s. Não mande outro `hunt.select` antes disso (o erro de mandar antes ainda não foi visto).
- **Hunt atual:** use o evento `batalha` `k:"hunt"`, que vem em toda troca. O `estado.huntSlug` só vem quando o valor muda (voltar do Centro para a mesma hunt não traz `huntSlug`).
- **Uma compra por vez:** espere o `k: "compra"` antes da próxima, e trate o caso de a confirmação não chegar (timeout).
- Nunca logar `token` nem credenciais.

## Observado na sessão real

Sessão de 12/11/2026, conta nível 2, ~10 min no Centro de Cerulean e depois na hunt `magikarp`. Os números valem para essa amostra; hunts de nível alto podem ter outro ritmo.

### `morte` de verdade

```json
{ "k": "morte", "quem": "selvagem", "slot": 12, "nome": "Magikarp",
  "xp": 8, "xpPokemon": 11, "xpTreinador": 11,
  "ouro": 41, "ouroLoot": 5, "lootBoost": true, "drops": [] }
```

- `xp` (8) é diferente de `xpPokemon`/`xpTreinador` (11). ✅ O `xp` é a base e os outros dois já vêm com os bônus: depois de ativar o VIP, `xp` continuou 8 e `xpPokemon`/`xpTreinador` foram para 16.
- `ouroLoot` (5) vem separado de `ouro` (41), junto com `lootBoost`. ✅ O `ouro` **já inclui** o `ouroLoot`: em 288 abates seguidos o `estado.gold` subiu exatamente 41 por abate. O `ouroLoot` é só a parte que veio do bônus de loot.
- `ouroVendaAuto` **não apareceu** nessa sessão (o tradutor grava 0).
- Nenhum drop em 53 abates de Magikarp, então o formato de `drops[]` continua desconhecido.
- **Ritmo:** 53 abates em 3 min, **~18 por minuto** (~1.000 por hora). O simulador usa 6 por minuto, que é um chute; com uma amostra só de Magikarp no nível 2 ainda não dá para trocar por um valor medido.

### Eventos de `batalha` que o mapeamento não tinha

| `k` | Exemplo | Uso |
|---|---|---|
| `spawn` | `slot`, `nome`, `level`, `hp`, `maxHp`, `tipos`, `speciesId`, `looktype` | um selvagem apareceu; vem um por abate |
| `levelup` | `quem: "treinador"`, `level` | subida de nível do treinador (provavelmente também de pokémon, com outro `quem`) |

`bola` e `fugiu` também foram confirmados, com a bola automática ligada:

```json
{ "k": "bola", "slot": 33, "ballId": 1, "chance": 0.003, "sucesso": false, "shiny": false }
{ "k": "fugiu", "nome": "Magikarp", "level": 1, "shiny": false }
```

- No modo "sem parar" sai **exatamente uma bola por selvagem abatido**: cruzando o `slot` do `bola` com o da `morte`, 94 bolas foram em 94 selvagens diferentes, e nenhum abate ficou sem bola. Cada bola que falha vem seguida de um `fugiu`. Quando as bolas voltam depois de acabar, o jogo joga uma rajada nos selvagens abatidos sem bola que ainda estão na janela de captura (por isso a contagem de bolas ÷ abates numa janela curta pode passar de 1).
- A `chance` de 0,003 é o `piso` da tabela `captura` do `welcome` (Poké Ball em Magikarp), ou seja, uma captura a cada ~330 bolas.
- O estoque de bolas chega em `estado.balls` (`{"1": 56}`) a cada arremesso.
- ✅ **Captura com sucesso** (Ultra Ball, `ballId: 4`, chance de 0,012 em Magikarp): no mesmo frame vem o `bola` com `sucesso: true` e o `topCatchNova`, e uns 250 ms depois chega o `capturado` com o pokémon completo:

  ```json
  { "k": "capturado", "paraDepot": false,
    "pokemon": { "id": 128261620, "nome": "Magikarp", "speciesId": 129, "level": 1, "shiny": false,
                 "quality": 0.983, "potencia": 1, "lookShiny": null,
                 "ivs": { "hp": 19, "atk": 6, "def": 17, "spAtk": 27, "spDef": 28, "speed": 8 } } }
  ```

  Depois chega um `estado` com o pokémon novo no `pkMud`. `paraDepot` indica se o pokémon foi para o Depot. O `topCatchNova` é a entrada no ranking semanal (detalhado em [Observado em 14/11](#observado-em-14112026-troca-de-hunt-e-lançar-até-capturar)).
- O `estado.dexMud` (`{"129": {"c": 1, "k": 502}}`) traz capturas (`c`) e abates (`k`) por espécie.
- **A bola automática exige VIP** no jogo. Sem VIP, as duas flags de bola da `automation` não ligam.
- **Quando as bolas acabam** (`estado.balls` = `{"1": 0}`), o jogo simplesmente para de jogar: não compra sozinho e não manda `aviso`. A hunt continua normalmente. Repor bolas fica por conta da fase 3 (`shop.buy`).

### Observado em 14/11/2026: troca de hunt e Lançar até Capturar

Gravado no navegador, pela conta pessoal (gravador na página que ignora o `hello` e apaga campos de token).

- **Troca de hunt**: ver `hunt.select` e `centro.ir` na tabela de mensagens do cliente. Na primeira entrada numa
  hunt pode vir antes um `{"k":"aviso","msg":"hunt.ondaEspera","params":{"s":2}}` (a primeira onda espera 2 s).
- **Ligar o Lançar até Capturar**: `auto.set` com `autoBallAteCapturar: true` (resto da `automation` igual);
  o servidor devolve um `estado` com a `automation` inteira.
- **Na captura**, nesta ordem:
  1. `batalha` com `bola` (`sucesso: true`) e `topCatchNova` no mesmo frame:
     `{"k":"topCatchNova","s":"2026-11-08","chave":"10","sp":10,"m":9502,"n":12,"pontua":true}`.
  2. `estado` com `automation.autoBallAteCapturar: false` (**o servidor desliga sozinho**, é o sinal de
     trocar de hunt e religar), `topCatch: {"s":"2026-11-08","n":12,"m":12,"ini":false}`, `balls` e `dexMud`.
  3. `batalha` com `capturado` (o pokémon completo, `paraDepot`).
- **`topCatchNova`**, comparado com a tela do ranking (posição 101, 12 espécies):
  - `s`: início da semana do ranking (domingo, 08/11/2026).
  - `sp`: id da espécie; `chave`: o mesmo id em texto.
  - `n`: espécies diferentes da semana, já contando esta (bateu com as 12 da tela).
  - `m`: **minutos desde o início da semana** (domingo 00:00 de Brasília) em que o `n` foi alcançado.
    9502 min = sábado 14/11 às 14:22 de Brasília, a hora exata da captura. Para que serve não se sabe: pela
    wiki, o desempate do ranking é pelo nível do treinador e depois pela conta mais antiga.
  - `pontua`: a espécie era nova na semana e contou ponto.
  - A posição no ranking não vem na mensagem.
- **`estado.topCatch`** (`s`, `n`, `m`, `ini`): resumo da semana. O `m` aqui veio 12, não 9502; significado
  ainda não conferido, assim como o `ini`. O `welcome` traz o `topCatch` no mesmo formato
  (`{"m":0,"n":0,"s":"2026-11-08","ini":false}` em 12/11), **sem a lista** das espécies da semana.
- Chance da Ultra Ball (`ballId: 4`): 0,015 em Machop e em Caterpie (contra 0,012 em Magikarp).
- **Lista das espécies da semana**: não vem no `welcome` nem no `estado`; o navegador pede com `topcatch.pedir`
  (ver tabela de mensagens do cliente). O `m` do `topCatchNova` é o mesmo minuto que aparece em `e`.
- **Pokedex (dados das espécies)**: não passa pelo WebSocket. O navegador baixa arquivos estáticos públicos:
  `/assets/creatures.json`, `creatures-novos.json`, `creatures-outland-novos.json` e `creatures-formas.json`
  (`{creatures: [...]}`, os três últimos com uma chave `_leia`). Cada espécie traz `pokeId`, `name`, `type1/2`,
  `rarity`, status base, `huntLevel`, `evolvesToId`, `evolveLevel`, `priceNpc`, `experience`, `loot` e `attacks`.
  Juntos cobrem as 1.043 espécies das hunts (conferido em 14/11). O estágio evolutivo sai da cadeia
  `evolvesToId` e bateu com as chances vistas (Caterpie e Machop 1º de três, Magikarp 1º de dois).

### Mensagens que o mapeamento não tinha

| `t` | Conteúdo | Observação |
|---|---|---|
| `campo` | `ts`, `seq`, `alvo`, `fora[]` e, quando mudam, `heroi`, `treinador` e `mobs[]` (posições no mapa) | tick de posição. ~1 por segundo no Centro. Na hunt, **~3 por segundo e ~6 MB por hora** (não apareceu na primeira conexão, só na segunda) |
| `vivo` | vazio | keepalive do servidor |
| `chat` | mensagem do chat global, **de outros jogadores** | ~45 por minuto. Não serve para telemetria e guarda conversa de terceiros |
| `chat.del`, `chat.fixada` | moderação do chat | — |
| `amigos` | `max`, `lista[]`, `pedidos[]` | logo depois do `welcome` |
| `pvp` | `fila`, `filaLogin` | logo depois do `welcome` |
| `shiny.captura` | `nick`, `pokemon{nome, level, speciesId}` | **anúncio global** de shiny capturado por qualquer jogador. Não é captura nossa |

### Volume (o que pesa na tabela `events`)

- O `estado` chega a **cada abate** com `xp`, `gold`, `centroLivreEm`, `dexMud` e o `pkMud` completo do pokémon ativo (~1 KB). São ~1.000 patches por hora por conta.
- O `welcome` tem ~450 KB e é gravado inteiro em cada conexão.
- O `chat` tem ~50 KB por 3 min.
- O `campo` na hunt é o maior de todos: ~140 KB em 1,4 min, ou ~6 MB por hora por conta.

### `welcome` além do que está na tabela acima

- `estado.automation`: config da automação nativa. Na sessão: `ballIds: [1]`, `autoBallSemParar: false`, `autoBallAteCapturar: false`, `autoPotion`, `autoRevive`, `autoVoltarHunt`, `autoLockShiny`, `autoLockNotaMin` e outros. Com as duas flags de bola desligadas, **nenhuma bola foi jogada**, por isso ainda não há `bola` nem captura real.
- `estado.balls` (`{id: quantidade}`), `estado.cheio`, `estado.noCentro`, `estado.selvagem`.
- Tabelas do jogo: `captura` (`base`, `piso`, `teto`, `porDegrau`), `catalogoBolas` (`id`, `nome`, `catchRate`, `priceGold`), `hunts[]` (~1.000 hunts, com `area`, `nivel`, `especies[]` e `totalSpawns`), `potencias`, `chanceShiny`, `economia` e outras.

## Pendências para confirmar

- [x] Conferir o `hello` e o `welcome` (sessão real de 12/11/2026)
- [ ] Ver se `delta` muda em algum caso
- [ ] Confirmar o `sessao.renovada` (quando chega?)
- [x] Anotar o formato de `drops[]` dentro de `morte`: `[{"qtd": 1, "nome": "Water Stone"}]` (15/11; o nome casa com o `items.json` público)
- [x] Ver um `bola` real (bola automática "sem parar", com VIP)
- [x] Ver uma captura com sucesso (`k: capturado`)
- [x] `ouro` × `ouroLoot` em `morte` (o `ouro` já inclui o `ouroLoot`)
- [x] Entender `xp` × `xpPokemon`/`xpTreinador` em `morte` (`xp` é a base)
- [x] Medir o ritmo de abates por hunt (15/11, conta nível 19): ~1.000/h em Magikarp, ~900/h em Poliwag, Weedle e Oddish; ~60–115/h em Nidoran, Zubat e Bulbasaur (o time apanha mais). O `rank` mede sozinho a partir de 5 min na hunt
