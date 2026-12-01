-- Melhor pokémon por hunt, medido (épico F2; docs/design/top-catch-e-melhor-ativo.md).
--
-- kill_minute guarda os abates por minuto com a espécie do pokémon ativo, então dá para comparar, na mesma
-- hunt, quanto cada ativo rendeu: abates, XP e ouro líquido por minuto ativo. kill_minute vive 14 dias
-- (prune_events), então o período máximo é esse; o painel avisa quando o período pedido é maior.
--
-- security invoker: no painel, a RLS de kill_minute limita às contas do dono. Sem tabela nova: nada cresce.

create function public.hunt_actives(p_since timestamptz, p_account uuid default null, p_hunt text default null)
returns table (
  account_id        uuid,
  hunt_slug         text,
  active_species_id bigint,
  minutes           bigint,   -- minutos com pelo menos um abate
  kills             bigint,
  xp                bigint,
  gold_net          bigint,   -- ouro do abate − poções, revives e bolas
  avg_level         numeric,  -- nível médio do ativo nos abates com nível conhecido
  last_minute       timestamptz
)
language sql
stable
security invoker
set search_path = ''
as $$
  select k.account_id,
         k.hunt_slug,
         k.active_species_id,
         count(distinct k.minute) filter (where k.kills > 0),
         sum(k.kills)::bigint,
         sum(k.xp)::bigint,
         sum(k.gold - k.consumables_gold - k.balls_gold)::bigint,
         round(sum(k.active_level_sum)::numeric / nullif(sum(k.kills_leveled), 0), 1),
         max(k.minute)
    from public.kill_minute k
   where k.minute >= date_trunc('minute', p_since)
     and k.hunt_slug <> ''
     and k.active_species_id <> 0
     and (p_account is null or k.account_id = p_account)
     and (p_hunt is null or k.hunt_slug = p_hunt)
   group by k.account_id, k.hunt_slug, k.active_species_id;
$$;

revoke all on function public.hunt_actives(timestamptz, uuid, text) from public, anon;
grant execute on function public.hunt_actives(timestamptz, uuid, text) to authenticated, service_role;
