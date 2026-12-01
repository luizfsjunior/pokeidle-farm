# Lucro de evoluir ou megaevoluir e força por gema (01/12/2026, épico B: B5 e B6)

## Problema

O preço justo ([preco-justo-pokemon.md](preco-justo-pokemon.md)) diz quanto um pokémon vale como está. Faltavam
duas perguntas:

- **B5:** vale mais vender como está, evoluir antes ou megaevoluir antes? Evoluir gasta pedra e megaevoluir gasta
  fragmentos, que também valem gemas.
- **B6:** quanta força cada gema compra no Mercado?

## Regras do jogo usadas

- **Evoluir:** nível exigido + 1 pedra do tipo principal da espécie que evolui (`PEDRA_POR_TIPO`, já em
  `game_catalog.loot_stones`). A nota sobe pelo menos `GANHO_MIN_EVOLUCAO` (0,1) por evolução.
- **Megaevoluir** (wiki, capítulo Mega Evolução): 10 Fragmentos de Mega Stone viram a pedra da espécie que você
  escolher; shiny pede 10 Fragmentos de Mega Shiny Stone. Só os fragmentos se negociam. A mega é a espécie
  `3000 + dex` (a segunda mega, como Charizard X, é `9000 + dex`), não evolui de novo e pode ser vendida. Voltar
  custa 1 bilhão de coins e a pedra não volta.
- **Poder** (`poderDePokemon`, `nota-pokemon.mjs`): `nível × escala × força de nascimento`. Cresce em linha reta
  com o nível, então `poder ÷ nível × 100` é o poder da mesma ficha no nível 100.
- **Mercado:** só aceita pokémon de nível 50+ e nota 3,5+, ou shiny, ou P5 (`motivoNaoAnunciavel`).

## Decisão

Migration `20261201210000_lucro_evoluir_forca_por_gema.sql`:

1. **`game_megas()`**: as megas lidas do `shared/megas.mjs` que o worker já guarda em `game_files`. Se o formato
   mudar, não sai nenhuma linha e a ficha só deixa de mostrar o caminho da mega.
2. **`item_gem_prices(nomes)`**: o preço de hoje de um item, com a mesma regra do painel (`gemPrice` em
   `lib/money.ts`): a mediana das vendas (3+ vendas em 7 dias), senão a média do jogo, limitadas pelo menor anúncio
   das últimas 6 h.
3. **`pokemon_evolve_paths(conta)`**: para cada pokémon que o Mercado aceita, uma linha por caminho:
   `keep` (como está), `evolve` (cada degrau até a forma final) e `mega` (cada mega da forma final). O destino usa
   o `pokemon_fair_price` com o mesmo shiny, potência, nível e TMs, e a nota + 0,1 por degrau (o piso da
   linhagem; a nota só pesa as vendas parecidas, então o piso basta). `gain` = líquido do destino − custo −
   líquido de vender como está, e só sai com 5+ vendas parecidas do destino. Item sem preço deixa o custo
   desconhecido, nunca zero.
4. **`pokemon_power_sales()`** e **`pokemon_power_per_gem()`**: poder ÷ preço e poder no Nv 100 ÷ preço, venda a
   venda e por espécie (mesmo shiny, 5+ vendas), sem as nossas e sem as fora da curva (3× a mediana da espécie).
5. **`pokemon_listing_verdicts()`** ganha `power`, `power100` e `power_per_gem` de cada anúncio da vitrine.

## No painel

- **Ficha do pokémon** (Pokémons da conta): seção "Evoluir compensa?" com custo, líquido e "a mais" de cada
  caminho. O custo mostra os itens no `title`.
- **Economia → Força por gema**: as 20 vendas que mais deram poder por gema e a tabela por espécie.
- **Economia → Pokémon na vitrine**: coluna Poder/💎.

## Primeira leitura (01/12, dados reais)

- **Megaevoluir para vender não compensa hoje.** 10 fragmentos custam ~1.150 gemas. Charizard nv 851–884:
  como está, 87 líquidas; Mega Charizard X, 930 líquidas (6 vendas parecidas) → **−307**. A Mega Charizard Y e a
  Mega Venusaur têm poucas vendas no nível deles (3 a 4). As megas que vendem a 6 mil a 30 mil gemas são shiny.
- **Evoluir quase não muda nada**: pedras custam 2 gemas, mas os pokémon vendáveis já estão na forma final, menos
  o Phanpy shiny nv 594 (Donphan shiny ainda sem vendas).
- **Força por gema**: o poder no Nv 100 varia pouco entre espécies (~350–420), então quem manda é o nível. Houve
  vendas de pokémon nível 800–1.400 por 2 a 10 gemas (Carracosta nv 1000 por 2, Gengar nv 908 por 4), com tanto
  poder quanto o nosso melhor Charizard (3.466). Antes de comprar, falta saber se um pokémon de nível bem acima do
  treinador luta com todo esse poder nas hunts liberadas.

## Próximos passos

- Conferir no jogo se um pokémon comprado de nível alto bate com o poder todo (e se as hunts liberadas pelo nível
  do treinador aproveitam isso). Se sim, um comprador com teto de preço e modo ensaio, nunca de conta nossa
  (ADR 0008).
- A tabela de itens de B6 (menor preço, média de 7 dias, estoque, teto) continua no `title` da coluna Gemas/un.
  dos Drops; uma tabela própria só se fizer falta.
