-- Teste do lucro de evoluir/megaevoluir e da força por gema (épico B, B5 e B6). Cria os próprios dados e
-- apaga no fim. Precisa das migrations até 20261201210000.
\set ON_ERROR_STOP 1

insert into auth.users (id) values ('00000000-0000-0000-0000-0000000000c1');
insert into public.accounts (id, owner_id, nick, role) values
  ('00000000-0000-0000-0000-00000000ce01', '00000000-0000-0000-0000-0000000000c1', 'le-dono', 'farm');

-- Cadeia de teste: 991 (FIRE) → 992 no Nv 40 → 993 no Nv 80 (final); 993 tem duas megas (3993 e 9993).
insert into public.game_species (species_id, name, type1, evolves_to, evolve_level, stage) values
  (991, 'Brasa', 'FIRE', 992, 40, 'first_of_three'),
  (992, 'Chama', 'FIRE', 993, 80, 'middle'),
  (993, 'Fogaréu', 'FIRE', null, null, 'last');
insert into public.game_files (path, content) values ('shared/megas.mjs', $js$
export const MEGAS = [
  {
    dex: 993,
    slug: 'fogareu',
    nome: 'Mega Fogaréu Y',
    pedra: 'Fogareuite Y',
  },
];
export const MEGAS_SEGUNDAS = [
  {
    dex: 993,
    segunda: true,
    slug: 'fogareu_x',
    nome: 'Mega Fogaréu X',
    pedra: 'Fogareuite X',
  },
];
$js$)
on conflict (path) do update set content = excluded.content;
insert into public.game_catalog (key, version, data) values
  ('loot_stones', 't', '{"stone_by_type": {"FIRE": "Fire Stone"}}')
on conflict (key) do update set data = excluded.data;

-- preços dos itens: Fire Stone pela média do jogo (2) e o fragmento limitado pelo menor anúncio (100 < 120)
insert into public.game_items (item_id, name, category, source) values
  (99053, 'Fire Stone', 'stone', 'json'), (99014, 'Mega Stone Fragment', 'key-item', 'json'),
  (99015, 'Mega Shiny Stone Fragment', 'key-item', 'json');
insert into public.market_prices (taken_at, item_id, currency, avg) values
  (now() + interval '1 year', 99053, 'orb', 2), (now() + interval '1 year', 99014, 'orb', 120);
insert into public.market_asks (taken_at, item_id, currency, min_price) values (now(), 99014, 'orb', 100);

-- vendas: 6 de cada espécie, nível 100, potência 1, nota ~3,6. 991 a 10, 993 a 300, mega Y a 2.000
-- (mega X: só 2 vendas, poucas referências). A 993 tem uma venda de 1 gema que fica fora (< 1/3 da mediana).
insert into public.market_pokemon_sales (sale_id, sold_at, species_id, name, shiny, potency, grade, level, power, price)
select 9910000 + sp * 10 + g, now() - interval '1 day', sp, 'x', false, 1, 3.6, 100, 400, pr
  from (values (991, 10), (993, 300), (3993, 2000)) v(sp, pr), generate_series(1, 6) g
union all
select 9910000 + 9993 * 10 + g, now() - interval '1 day', 9993, 'x', false, 1, 3.6, 100, 400, 2500
  from generate_series(1, 2) g
union all
select 9999999, now() - interval '1 day', 993, 'x', false, 1, 3.6, 100, 400, 1;

-- a coleção: um 991 nível 100 nota 3,6 (vende) e um 991 nível 10 nota 2 (o Mercado não aceita: fora)
insert into public.account_pokemon (account_id, pokemon_id, species_id, data) values
  ('00000000-0000-0000-0000-00000000ce01', 1, 991, '{"shiny": false, "potency": 1, "grade": 3.6, "level": 100}'),
  ('00000000-0000-0000-0000-00000000ce01', 2, 991, '{"shiny": false, "potency": 1, "grade": 2.0, "level": 10}');

do $$
declare r record; n int;
begin
  select count(*) into n from public.game_megas() where base_species_id = 993;
  if n <> 2 then raise exception 'game_megas deveria achar 2 megas do 993: %', n; end if;
  if not exists (select 1 from public.game_megas() where mega_species_id = 9993 and second) then
    raise exception 'a segunda mega é 9000 + dex';
  end if;

  select * into r from public.item_gem_prices(array['Fire Stone', 'Mega Stone Fragment']) where name = 'Mega Stone Fragment';
  if r.price <> 100 then raise exception 'fragmento: o menor anúncio limita o preço: %', row_to_json(r); end if;

  select count(*) into n from public.pokemon_evolve_paths('00000000-0000-0000-0000-00000000ce01');
  -- só o pokémon 1: como está, 992, 993, mega Y, mega X
  if n <> 5 then raise exception 'pokemon_evolve_paths deveria ter 5 caminhos: %', n; end if;

  select * into r from public.pokemon_evolve_paths('00000000-0000-0000-0000-00000000ce01') where path = 'keep';
  if r.cost <> 0 or r.keep_net is null or r.gain is not null then raise exception 'como está: %', row_to_json(r); end if;

  -- 992 não tem vendas: sem lucro, mas com custo (1 Fire Stone) e nível
  select * into r from public.pokemon_evolve_paths('00000000-0000-0000-0000-00000000ce01') where target_id = 992;
  if r.cost <> 2 or r.need_level <> 40 or not r.level_ok or r.gain is not null or r.confidence <> 'low' then
    raise exception 'evoluir 1 degrau: %', row_to_json(r);
  end if;

  -- 993: 2 Fire Stone, Nv 80; 300 brutos → 265,50 líquidos (a venda de 1 gema fica fora)
  select * into r from public.pokemon_evolve_paths('00000000-0000-0000-0000-00000000ce01') where target_id = 993;
  if r.cost <> 4 or r.need_level <> 80 or r.fair <> 300 or r.sales <> 6 then
    raise exception 'evoluir até a final: %', row_to_json(r);
  end if;
  if r.gain <> round(public.pokemon_net_gems(300) - 4 - public.pokemon_net_gems(10), 2) then
    raise exception 'lucro de evoluir: %', row_to_json(r);
  end if;

  -- mega Y: 2 Fire Stone + 10 fragmentos a 100
  select * into r from public.pokemon_evolve_paths('00000000-0000-0000-0000-00000000ce01') where target_id = 3993;
  if r.path <> 'mega' or r.cost <> 1004 or r.target_name <> 'Mega Fogaréu Y' or r.steps <> 3 then
    raise exception 'mega: %', row_to_json(r);
  end if;
  if r.gain <> round(public.pokemon_net_gems(2000) - 1004 - public.pokemon_net_gems(10), 2) then
    raise exception 'lucro da mega: %', row_to_json(r);
  end if;

  -- mega X: poucas referências, sem lucro
  select * into r from public.pokemon_evolve_paths('00000000-0000-0000-0000-00000000ce01') where target_id = 9993;
  if r.confidence <> 'low' or r.gain is not null then raise exception 'mega X: %', row_to_json(r); end if;

  -- shiny pede o fragmento shiny (sem preço aqui: custo desconhecido)
  update public.account_pokemon set data = data || '{"shiny": true}' where pokemon_id = 1
     and account_id = '00000000-0000-0000-0000-00000000ce01';
  select * into r from public.pokemon_evolve_paths('00000000-0000-0000-0000-00000000ce01') where target_id = 3993;
  if r.cost is not null or r.costs::text not like '%Mega Shiny Stone Fragment%' then
    raise exception 'mega shiny: %', row_to_json(r);
  end if;

  -- força por gema: 991 a 10 gemas é a melhor (400 de poder ÷ 10); a venda de 1 gema da 993 fica fora
  select * into r from public.pokemon_power_per_gem() where species_id between 991 and 9993 order by power_per_gem desc limit 1;
  if r.species_id <> 991 or r.power_per_gem <> 40 or r.power100 <> 400 or r.sales <> 6 then
    raise exception 'força por gema: %', row_to_json(r);
  end if;
  if exists (select 1 from public.pokemon_power_sales() where sale_id = 9999999) then
    raise exception 'a venda fora da curva não entra';
  end if;
  if exists (select 1 from public.pokemon_power_per_gem() where species_id = 9993) then
    raise exception 'menos de 5 vendas não entra';
  end if;
  raise notice 'lucro de evoluir e força por gema: ok';
end $$;

delete from public.account_pokemon where account_id = '00000000-0000-0000-0000-00000000ce01';
delete from public.market_pokemon_sales where sale_id between 9910000 and 9999999;
delete from public.market_asks where item_id in (99053, 99014, 99015);
delete from public.market_prices where item_id in (99053, 99014, 99015);
delete from public.game_items where item_id in (99053, 99014, 99015);
delete from public.game_species where species_id in (991, 992, 993);
delete from public.game_files where path = 'shared/megas.mjs';
delete from public.game_catalog where key = 'loot_stones' and version = 't';
delete from public.accounts where id = '00000000-0000-0000-0000-00000000ce01';
delete from auth.users where id = '00000000-0000-0000-0000-0000000000c1';
