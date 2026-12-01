-- Lucro de evoluir ou megaevoluir e força por gema (épico B, B5 e B6;
-- docs/design/lucro-evoluir-e-forca-por-gema.md).
--
-- 1. game_megas(): as Mega Evoluções do jogo, lidas do shared/megas.mjs que o worker guarda em game_files.
-- 2. item_gem_prices(nomes): o preço de hoje de um item em gemas, a mesma regra do painel (lib/money.ts).
-- 3. pokemon_evolve_paths(conta): para cada pokémon vendável da conta, vender como está, evoluir (cada degrau
--    até a forma final) ou megaevoluir, com o custo das pedras e dos fragmentos e o preço justo do destino.
-- 4. pokemon_power_sales() e pokemon_power_per_gem(): força por gema das vendas recentes (poder ÷ preço, e
--    poder no nível 100 ÷ preço), venda a venda e por espécie.
-- 5. pokemon_listing_verdicts(): ganha o poder e a força por gema de cada anúncio da vitrine.

-- 1. Megas ---------------------------------------------------------------------------------------------
--
-- megas.mjs: MEGAS = [{ dex, slug, nome, pedra, ... }], MEGAS_SEGUNDAS = [{ dex, segunda: true, ... }].
-- A espécie da mega é 3000 + dex (a segunda, como Charizard X, é 9000 + dex) e a espécie de origem é o dex.
-- Formato desconhecido: nenhuma linha (a ficha só não mostra o caminho da mega).
create or replace function public.game_megas()
returns table (base_species_id int, mega_species_id int, name text, second boolean)
language sql
stable
set search_path = ''
as $$
  select (m[1])::int,
         case when m[2] is not null then 9000 else 3000 end + (m[1])::int,
         m[3],
         m[2] is not null
    from public.game_files f
    cross join lateral regexp_matches(
           f.content,
           'dex:\s*(\d+),\s*(segunda:\s*true,\s*)?slug:\s*''[^'']*'',\s*nome:\s*''([^'']+)''', 'g') m
   where f.path = 'shared/megas.mjs';
$$;

-- 2. Preço de hoje de um item ----------------------------------------------------------------------------
--
-- Igual ao gemPrice() do painel: a mediana das vendas reais com 3 ou mais vendas em 7 dias (market_reference),
-- senão a média do jogo do último snapshot; as duas limitadas pelo menor anúncio aberto das últimas 6 h.
create or replace function public.item_gem_prices(p_names text[])
returns table (name text, price numeric, median numeric, sales int, avg numeric, min_ask numeric)
language sql
stable
set search_path = ''
as $$
  with wanted as (
    select distinct on (i.name) i.name, i.item_id
      from public.game_items i
     where i.name = any(p_names)
     order by i.name, i.item_id
  ),
  ref as (
    select r.item_name, r.median_unit, r.sales
      from public.market_reference() r
     where r.currency = 'orb' and r.item_name = any(p_names)
  ),
  snap as (
    select max(taken_at) as at from public.market_prices
  ),
  avgs as (
    select p.item_id, p.avg
      from public.market_prices p, snap
     where p.taken_at = snap.at and p.currency = 'orb'
  ),
  asks as (
    select distinct on (a.item_id) a.item_id, a.min_price
      from public.market_asks a
     where a.currency = 'orb' and a.taken_at >= now() - interval '6 hours'
       and a.item_id in (select item_id from wanted)
     order by a.item_id, a.taken_at desc
  )
  select w.name,
         case
           when coalesce(case when r.sales >= 3 then r.median_unit end, v.avg) is null then k.min_price
           when k.min_price is null then coalesce(case when r.sales >= 3 then r.median_unit end, v.avg)
           else least(coalesce(case when r.sales >= 3 then r.median_unit end, v.avg), k.min_price)
         end,
         r.median_unit, coalesce(r.sales, 0)::int, v.avg, k.min_price
    from wanted w
    left join ref r on r.item_name = w.name
    left join avgs v on v.item_id = w.item_id
    left join asks k on k.item_id = w.item_id;
$$;

-- 3. Lucro por caminho -------------------------------------------------------------------------------------
--
-- Para cada pokémon da conta que o Mercado aceita (nível 50+ e nota 3,5+, ou shiny, ou P5; o
-- motivoNaoAnunciavel do jogo), uma linha por caminho:
--   - 'keep': vender como está;
--   - 'evolve': cada degrau da cadeia até a forma final. Custo: 1 pedra do tipo principal de cada espécie que
--     evolui (PEDRA_POR_TIPO, em game_catalog.loot_stones). Nível: o maior nível de evoluir do caminho;
--   - 'mega': da forma final, cada mega da espécie. Custo: as pedras até a final + p_mega_fragments fragmentos
--     (Mega Stone Fragment; shiny pede o Mega Shiny Stone Fragment). Mega não evolui de novo.
-- O destino tem o mesmo shiny, potência, nível e TMs. A nota sobe pelo menos GANHO_MIN_EVOLUCAO (0,1) por
-- degrau (o piso da linhagem); como a nota só pesa as vendas parecidas, o piso basta.
-- gain = o líquido do destino − o custo − o líquido de vender como está (sem preço: 0). Só sai com o destino
-- em confidence 'ok'.
create or replace function public.pokemon_evolve_paths(
  p_account_id uuid,
  p_days int default 30,
  p_min_sales int default 5,
  p_mega_fragments int default 10,
  p_grade_gain numeric default 0.1
)
returns table (
  pokemon_id    bigint,
  species_id    int,
  path          text,      -- 'keep' | 'evolve' | 'mega'
  steps         int,       -- degraus de evolução (a mega conta como mais um)
  target_id     int,
  target_name   text,
  need_level    int,       -- nível exigido pelo caminho (null: nenhum)
  level_ok      boolean,
  costs         jsonb,     -- [{name, qty, unit}] com o preço de hoje de cada item
  cost          numeric,   -- soma, em gemas
  fair          numeric,
  fair_net      numeric,
  sales         int,
  confidence    text,
  keep_net      numeric,   -- o líquido de vender como está (null: sem referências)
  gain          numeric    -- a mais que vender como está, já sem o custo (null: poucas referências)
)
language sql
stable
set search_path = ''
as $$
  with recursive mons as (
    select p.pokemon_id, p.species_id::int as species_id,
           coalesce((p.data->>'shiny')::boolean, false) as shiny,
           (p.data->>'potency')::int as potency,
           (p.data->>'grade')::numeric as grade,
           (p.data->>'level')::int as level,
           coalesce((p.data->>'tm_aoe')::boolean, false) as tm_aoe,
           coalesce((p.data->>'tm_physical')::boolean, false) as tm_physical
      from public.account_pokemon p
     where p.account_id = p_account_id
       and p.species_id is not null
       and p.species_id < 3000 -- uma mega não evolui nem megaevolui
       and (coalesce((p.data->>'shiny')::boolean, false)
            or (p.data->>'potency')::int = 5
            or (coalesce((p.data->>'level')::int, 0) >= 50 and coalesce((p.data->>'grade')::numeric, 0) >= 3.5))
  ),
  stones as (
    select e.key as type, e.value #>> '{}' as stone
      from public.game_catalog c, jsonb_each(c.data->'stone_by_type') e
     where c.key = 'loot_stones'
  ),
  -- a cadeia de cada pokémon: (degrau, espécie, pedras até aqui, nível exigido até aqui)
  chain as (
    select m.pokemon_id, 0 as steps, m.species_id as at_id, '{}'::text[] as stones, null::int as need
      from mons m
    union all
    select c.pokemon_id, c.steps + 1, s.evolves_to::int,
           c.stones || coalesce(st.stone, '?'),
           greatest(c.need, s.evolve_level)
      from chain c
      join public.game_species s on s.species_id = c.at_id and s.evolves_to is not null
      left join stones st on st.type = upper(s.type1)
     where c.steps < 4
  ),
  finals as (
    select distinct on (c.pokemon_id) c.* from chain c order by c.pokemon_id, c.steps desc
  ),
  targets as (
    select c.pokemon_id, case when c.steps = 0 then 'keep' else 'evolve' end as path, c.steps,
           c.at_id as target_id, c.stones, c.need, 0 as fragments
      from chain c
    union all
    select f.pokemon_id, 'mega', f.steps + 1, g.mega_species_id, f.stones, f.need, p_mega_fragments
      from finals f
      join public.game_megas() g on g.base_species_id = f.at_id
  ),
  items as (
    select t.pokemon_id, t.target_id, x.name, count(*)::int as qty
      from targets t, unnest(t.stones) x(name)
     group by 1, 2, 3
    union all
    select t.pokemon_id, t.target_id,
           case when m.shiny then 'Mega Shiny Stone Fragment' else 'Mega Stone Fragment' end, t.fragments
      from targets t join mons m using (pokemon_id)
     where t.fragments > 0
  ),
  prices as (
    select * from public.item_gem_prices((select array_agg(distinct name) from items))
  ),
  costed as (
    select i.pokemon_id, i.target_id,
           jsonb_agg(jsonb_build_object('name', i.name, 'qty', i.qty, 'unit', p.price) order by i.name) as costs,
           -- um item sem preço deixa o custo desconhecido (null), em vez de zero
           case when bool_and(p.price is not null) then sum(i.qty * p.price) end as cost
      from items i left join prices p on p.name = i.name
     group by 1, 2
  ),
  priced as (
    select t.*, m.species_id, m.level, coalesce(cs.costs, '[]'::jsonb) as costs,
           case when t.path = 'keep' then 0 else cs.cost end as cost,
           fp.fair, fp.fair_net, fp.sales, fp.confidence
      from targets t
      join mons m using (pokemon_id)
      left join costed cs on cs.pokemon_id = t.pokemon_id and cs.target_id = t.target_id
      cross join lateral public.pokemon_fair_price(
        t.target_id, m.shiny, m.potency, least(10, m.grade + p_grade_gain * t.steps), m.level,
        m.tm_aoe, m.tm_physical, p_days, p_min_sales) fp
  )
  select p.pokemon_id, p.species_id, p.path, p.steps, p.target_id,
         coalesce(s.name, case when p.path = 'mega' then (select g.name from public.game_megas() g
                                                           where g.mega_species_id = p.target_id) end),
         p.need, p.need is null or coalesce(p.level, 0) >= p.need,
         p.costs, p.cost, p.fair, p.fair_net, p.sales, p.confidence,
         k.keep_net,
         case when p.path <> 'keep' and p.confidence = 'ok' and p.cost is not null
              then round(p.fair_net - p.cost - coalesce(k.keep_net, 0), 2) end
    from priced p
    left join public.game_species s on s.species_id = p.target_id
    left join lateral (
      select case when kp.confidence = 'ok' then kp.fair_net end as keep_net
        from priced kp where kp.pokemon_id = p.pokemon_id and kp.path = 'keep'
    ) k on true
   order by p.pokemon_id, p.steps, p.target_id;
$$;

-- 4. Força por gema ----------------------------------------------------------------------------------------
--
-- O poder do jogo é nível × escala × força de nascimento (poderDePokemon em nota-pokemon.mjs): cresce em
-- linha reta com o nível. Duas leituras por gema:
--   - poder por gema: o poder que se leva hoje (com o nível que o pokémon já tem) ÷ o preço pago;
--   - poder no nível 100 por gema: poder ÷ nível × 100 ÷ preço, que compara só o nascimento (espécie, IV,
--     qualidade, potência, shiny), sem o nível.
-- Das vendas dos últimos p_days, sem as nossas e sem as fora da curva (3× a mediana da espécie, mesmo shiny).

-- vendas limpas, com o poder no nível 100
create or replace function public.pokemon_power_sales(p_days int default 30)
returns table (
  sale_id bigint, sold_at timestamptz, species_id int, name text, shiny boolean, potency int, grade numeric,
  level int, power int, power100 numeric, price numeric, power_per_gem numeric, power100_per_gem numeric
)
language sql
stable
set search_path = ''
as $$
  with pool as (
    select s.*
      from public.market_pokemon_sales s
     where s.currency = 'orb' and not s.is_own
       and s.sold_at >= now() - make_interval(days => p_days)
       and s.power > 0 and s.level > 0 and s.price > 0
  ),
  med as (
    select p.species_id, p.shiny, percentile_cont(0.5) within group (order by p.price) as m
      from pool p group by 1, 2
  )
  select p.sale_id, p.sold_at, p.species_id, p.name, p.shiny, p.potency, p.grade, p.level, p.power,
         round(p.power::numeric * 100 / p.level, 1), p.price,
         round(p.power / p.price, 2), round(p.power::numeric * 100 / p.level / p.price, 3)
    from pool p join med m on m.species_id = p.species_id and m.shiny = p.shiny
   where p.price <= m.m * 3 and p.price >= m.m / 3;
$$;

-- por espécie (mesmo shiny), com pelo menos p_min_sales vendas; ordem: poder por gema
create or replace function public.pokemon_power_per_gem(p_days int default 30, p_min_sales int default 5)
returns table (
  species_id        int,
  name              text,
  shiny             boolean,
  sales             int,
  price             numeric,   -- mediana do preço pago
  level             numeric,   -- mediana do nível vendido
  power             numeric,   -- mediana do poder
  power100          numeric,   -- mediana do poder no nível 100
  power_per_gem     numeric,   -- mediana de poder ÷ preço
  power100_per_gem  numeric,   -- mediana de poder no nível 100 ÷ preço
  last_sale_at      timestamptz
)
language sql
stable
set search_path = ''
as $$
  select s.species_id, max(s.name), s.shiny, count(*)::int,
         round(percentile_cont(0.5) within group (order by s.price)::numeric, 1),
         round(percentile_cont(0.5) within group (order by s.level)::numeric),
         round(percentile_cont(0.5) within group (order by s.power)::numeric),
         round(percentile_cont(0.5) within group (order by s.power100)::numeric, 1),
         round(percentile_cont(0.5) within group (order by s.power_per_gem)::numeric, 2),
         round(percentile_cont(0.5) within group (order by s.power100_per_gem)::numeric, 3),
         max(s.sold_at)
    from public.pokemon_power_sales(p_days) s
   group by s.species_id, s.shiny
  having count(*) >= p_min_sales
   order by 9 desc;
$$;

-- 5. Vitrine com o poder -----------------------------------------------------------------------------------
-- O retorno muda (poder e força por gema), então a função é recriada.
drop function if exists public.pokemon_listing_verdicts(int, int, int);
create function public.pokemon_listing_verdicts(p_hours int default 24, p_days int default 30,
                                                p_min_sales int default 5)
returns table (
  listing_id  bigint,
  seen_at     timestamptz,
  name        text,
  species_id  int,
  shiny       boolean,
  potency     int,
  grade       numeric,
  level       int,
  price       numeric,
  fair        numeric,
  diff_pct    numeric,
  sales       int,
  confidence  text,
  top_pct     numeric,
  verdict     text,
  power       int,
  power100    numeric,
  power_per_gem numeric
)
language sql
stable
set search_path = ''
as $$
  with lines as (
    select distinct on (l->>'id')
           (l->>'id')::bigint as listing_id, e.received_at as seen_at, l->'ficha' as f,
           (l->>'preco')::numeric as price
      from public.events e
      cross join lateral jsonb_array_elements(
             case when jsonb_typeof(e.raw->'linhas') = 'array' then e.raw->'linhas' else '[]'::jsonb end) l
     where e.type = 'market.reply'
       and e.data->>'aba' = 'vitrine'
       and e.received_at >= now() - make_interval(hours => p_hours)
       and l->>'tipo' = 'pokemon'
       and coalesce(l->>'moeda', 'orb') = 'orb'
       and jsonb_typeof(l->'id') = 'number'
       and jsonb_typeof(l->'preco') = 'number'
       and jsonb_typeof(l->'ficha'->'speciesId') = 'number'
       and not exists (select 1 from public.accounts a where a.nick = l->>'vendedor')
     order by l->>'id', e.received_at desc
  ),
  pw as (
    select x.*,
           case when jsonb_typeof(x.f->'poder') = 'number' then (x.f->>'poder')::numeric end as power,
           greatest(coalesce((x.f->>'level')::int, 1), 1) as lvl
      from lines x
  )
  select x.listing_id, x.seen_at, x.f->>'nome', (x.f->>'speciesId')::int,
         coalesce((x.f->>'shiny')::boolean, false), (x.f->>'potencia')::int, (x.f->>'nota')::numeric,
         (x.f->>'level')::int, x.price, fp.fair,
         case when fp.fair > 0 then round(100 * (x.price - fp.fair) / fp.fair, 1) end,
         fp.sales, fp.confidence, fp.top_pct,
         public.pokemon_price_verdict(x.price, fp.fair, fp.confidence),
         x.power::int,
         round(x.power * 100 / x.lvl, 1),
         case when x.price > 0 then round(x.power * 100 / x.lvl / x.price, 3) end
    from pw x
    cross join lateral public.pokemon_fair_price(
      (x.f->>'speciesId')::int, coalesce((x.f->>'shiny')::boolean, false), (x.f->>'potencia')::int,
      (x.f->>'nota')::numeric, (x.f->>'level')::int, coalesce((x.f->>'tmAoe')::boolean, false),
      coalesce((x.f->>'tmFisico')::boolean, false), p_days, p_min_sales) fp
   order by x.price desc;
$$;

grant execute on function public.game_megas() to authenticated, service_role;
grant execute on function public.item_gem_prices(text[]) to authenticated, service_role;
grant execute on function public.pokemon_evolve_paths(uuid, int, int, int, numeric) to authenticated, service_role;
grant execute on function public.pokemon_power_sales(int) to authenticated, service_role;
grant execute on function public.pokemon_power_per_gem(int, int) to authenticated, service_role;
grant execute on function public.pokemon_listing_verdicts(int, int, int) to authenticated, service_role;
