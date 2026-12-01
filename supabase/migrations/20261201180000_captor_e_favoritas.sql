-- Épico E, parte 2 (docs/design/melhor-captor.md):
-- 1) comando captor.rank: o painel pede o melhor captor de uma espécie; o worker só simula e devolve no
--    result do comando (nada é gravado além do comando).
-- 2) hunt_favorites: as hunts marcadas com estrela por conta, para voltar a elas com um clique (hunt.select).
--    O painel grava e apaga direto (RLS do dono, como protected_pokemon). Cresce com as marcas: alguns KB.

alter table public.commands drop constraint commands_type_check;
alter table public.commands add constraint commands_type_check check (type in (
  'ping', 'account.enable', 'account.disable', 'session.reconnect', 'plugin.set', 'focus.set',
  'hunt.select', 'hunt.release', 'capture.start', 'capture.stop', 'team.active', 'team.move',
  'center.heal', 'team.apply', 'collection.move', 'depot.sell', 'shop.buy', 'market.sell', 'market.cancel',
  'incubator.put', 'outland.tier', 'notify.test', 'captor.rank'));

create table public.hunt_favorites (
  account_id  uuid not null references public.accounts (id) on delete cascade,
  slug        text not null check (length(slug) between 1 and 64),
  created_at  timestamptz not null default now(),
  primary key (account_id, slug)
);

alter table public.hunt_favorites enable row level security;
create policy own_hunt_favorites on public.hunt_favorites
  for all to authenticated
  using (account_id in (select id from public.accounts where owner_id = (select auth.uid())))
  with check (account_id in (select id from public.accounts where owner_id = (select auth.uid())));

grant select, insert, update, delete on public.hunt_favorites to authenticated;
