-- kill_minute fica 7 dias; os dias mais velhos viram totais diários em kill_day (docs/design/retencao-eventos.md,
-- "kill_minute: 7 dias + totais diários").
--
-- Quem lê kill_minute e quanto tempo precisa:
--   - dropped_items / evaluation_liquidity (Mercado, liquidez): 7 dias. Os drops por item não vão para kill_day.
--   - refresh_metric_hourly: só as horas recentes (o histórico longo já sai de metric_hourly / metric_day).
--   - hunt_actives (melhor pokémon por hunt): passa a ler kill_minute + kill_day, então cobre até 90 dias
--     (antes, no máximo os 14 dias que kill_minute vivia).
--   - rank_hunt_stats (worker: rank e gemas, 14 dias): a última chance de captura por hunt também vem de kill_day.
--
-- kill_day tem uma linha por conta, dia (UTC), hunt e espécie ativa: poucas dezenas por dia, nada perto dos
-- ~6 mil minutos por dia de kill_minute. Fica 90 dias, o maior período do painel.
--
-- O corte é por dia inteiro (UTC): prune_events() soma em kill_day os dias inteiros que saem de kill_minute e
-- apaga esses minutos na mesma transação. Assim um dia nunca fica metade em cada tabela e as leituras só somam
-- as duas. Esta migration não apaga nada por si: o próximo prune_events() (04:23 UTC, pg_cron) faz a primeira
-- passada e leva os dias 8 a 14 para kill_day antes de apagar.

create table public.kill_day (
  account_id         uuid        not null references public.accounts (id) on delete cascade,
  day                date        not null,             -- dia UTC dos minutos somados
  hunt_slug          text        not null default '',
  active_species_id  bigint      not null default 0,   -- 0: sem pokémon ativo conhecido (inclui as bolas)
  minutes            int         not null default 0,   -- minutos com pelo menos um abate
  kills              bigint      not null default 0,
  xp                 bigint      not null default 0,
  gold               bigint      not null default 0,
  consumables_gold   bigint      not null default 0,
  balls_gold         bigint      not null default 0,
  active_level_sum   bigint      not null default 0,
  kills_leveled      bigint      not null default 0,
  capture_attempts   bigint      not null default 0,
  capture_successes  bigint      not null default 0,
  last_minute        timestamptz not null,
  last_chance        double precision,                 -- a última chance de captura vista no dia
  last_ball_id       int,
  last_chance_minute timestamptz,                      -- o minuto dessa chance
  primary key (account_id, day, hunt_slug, active_species_id)
);
create index kill_day_day on public.kill_day (day);

alter table public.kill_day enable row level security;
create policy own_kill_day on public.kill_day
  for select to authenticated
  using (account_id in (select id from public.accounts where owner_id = (select auth.uid())));

-- ---------------------------------------------------------------------------
-- Melhor pokémon por hunt: kill_minute (dias recentes) + kill_day (dias que já saíram de kill_minute).
-- Na parte de kill_day o período conta por dia inteiro: o dia de p_since entra todo.
-- ---------------------------------------------------------------------------
create or replace function public.hunt_actives(p_since timestamptz, p_account uuid default null, p_hunt text default null)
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
  with src as (
    select k.account_id, k.hunt_slug, k.active_species_id,
           count(distinct k.minute) filter (where k.kills > 0) as minutes,
           sum(k.kills) as kills,
           sum(k.xp) as xp,
           sum(k.gold - k.consumables_gold - k.balls_gold) as gold_net,
           sum(k.active_level_sum) as level_sum,
           sum(k.kills_leveled) as kills_leveled,
           max(k.minute) as last_minute
      from public.kill_minute k
     where k.minute >= date_trunc('minute', p_since)
       and k.hunt_slug <> ''
       and k.active_species_id <> 0
       and (p_account is null or k.account_id = p_account)
       and (p_hunt is null or k.hunt_slug = p_hunt)
     group by k.account_id, k.hunt_slug, k.active_species_id
    union all
    select d.account_id, d.hunt_slug, d.active_species_id,
           d.minutes, d.kills, d.xp, d.gold - d.consumables_gold - d.balls_gold,
           d.active_level_sum, d.kills_leveled, d.last_minute
      from public.kill_day d
     where d.day >= (p_since at time zone 'UTC')::date
       and d.hunt_slug <> ''
       and d.active_species_id <> 0
       and (p_account is null or d.account_id = p_account)
       and (p_hunt is null or d.hunt_slug = p_hunt)
  )
  select s.account_id,
         s.hunt_slug,
         s.active_species_id,
         sum(s.minutes)::bigint,
         sum(s.kills)::bigint,
         sum(s.xp)::bigint,
         sum(s.gold_net)::bigint,
         round(sum(s.level_sum)::numeric / nullif(sum(s.kills_leveled), 0), 1),
         max(s.last_minute)
    from src s
   group by s.account_id, s.hunt_slug, s.active_species_id;
$$;

-- ---------------------------------------------------------------------------
-- Ritmo e última chance de captura por hunt: a chance vem de kill_minute, de kill_day ou de events.
-- Igual à de 20261126190000_bolas_por_minuto.sql, mais o ramo de kill_day.
-- ---------------------------------------------------------------------------
create or replace function public.rank_hunt_stats(p_account uuid, p_since timestamptz)
returns table (
  hunt_slug      text,
  kills          numeric,
  active_minutes numeric,
  last_chance    double precision,
  last_ball_id   int,
  avg_active_level numeric,  -- nível médio do pokémon ativo nos abates medidos (nulo se não houver)
  xp             numeric     -- XP do treinador nos abates (com os bônus)
)
language sql
stable
security definer
set search_path = ''
as $$
  with m as (
    select h.hunt_slug,
           -- sem os abates afetados pelo dia sazonal (métricas *_season): o ritmo é de dias normais
           coalesce(sum(h.value) filter (where h.metric = 'kills'), 0)
             - coalesce(sum(h.value) filter (where h.metric = 'kills_season'), 0) as kills,
           coalesce(sum(h.value) filter (where h.metric = 'active_minutes'), 0)
             - coalesce(sum(h.value) filter (where h.metric = 'active_minutes_season'), 0) as active_minutes,
           (coalesce(sum(h.value) filter (where h.metric = 'active_level_sum'), 0)
             - coalesce(sum(h.value) filter (where h.metric = 'active_level_sum_season'), 0))
             / nullif(coalesce(sum(h.value) filter (where h.metric = 'kills_leveled'), 0)
                      - coalesce(sum(h.value) filter (where h.metric = 'kills_leveled_season'), 0), 0)
             as avg_active_level,
           coalesce(sum(h.value) filter (where h.metric = 'xp'), 0)
             - coalesce(sum(h.value) filter (where h.metric = 'xp_season'), 0) as xp
      from public.metric_hourly h
     where h.account_id = p_account
       and h.hunt_slug <> ''
       and h.hour >= date_trunc('hour', p_since)
       and h.metric in ('kills', 'active_minutes', 'active_level_sum', 'kills_leveled', 'xp',
                        'kills_season', 'active_minutes_season', 'active_level_sum_season',
                        'kills_leveled_season', 'xp_season')
     group by h.hunt_slug
  ),
  attempts as (
    -- worker novo: a última chance de cada minuto; o minuto inteiro conta como o seu último segundo
    select k.hunt_slug, k.minute + interval '59.999 seconds' as at, k.part as part,
           k.last_chance, k.last_ball_id
      from public.kill_minute k
     where k.account_id = p_account
       and k.last_chance is not null
       and k.minute >= date_trunc('minute', p_since)
       and k.hunt_slug <> ''
    union all
    -- dias que já saíram de kill_minute: a última chance de cada dia
    select d.hunt_slug, d.last_chance_minute + interval '59.999 seconds', 0,
           d.last_chance, d.last_ball_id
      from public.kill_day d
     where d.account_id = p_account
       and d.last_chance is not null
       and d.day >= (p_since at time zone 'UTC')::date
       and d.hunt_slug <> ''
    union all
    -- worker antigo: um evento por bola
    select e.data->>'hunt_slug', e.received_at, 0,
           (e.data->>'chance')::double precision,
           case when jsonb_typeof(e.data->'ball_id') = 'number' then (e.data->>'ball_id')::int end
      from public.events e
     where e.account_id = p_account
       and e.type = 'capture_attempt'
       and e.received_at >= p_since
       and jsonb_typeof(e.data->'chance') = 'number'
       and coalesce(e.data->>'hunt_slug', '') <> ''
  ),
  c as (
    select distinct on (a.hunt_slug) a.hunt_slug, a.last_chance, a.last_ball_id
      from attempts a
     order by a.hunt_slug, a.at desc, a.part desc
  )
  select coalesce(m.hunt_slug, c.hunt_slug),
         coalesce(m.kills, 0),
         coalesce(m.active_minutes, 0),
         c.last_chance,
         c.last_ball_id,
         m.avg_active_level,
         coalesce(m.xp, 0)
    from m
    full join c on c.hunt_slug = m.hunt_slug;
$$;

-- ---------------------------------------------------------------------------
-- Retenção: igual à de 20261127150000_painel_rapido.sql, menos kill_minute, que agora fica 7 dias inteiros
-- (UTC) e vira kill_day antes de sair; kill_day fica 90 dias.
-- ---------------------------------------------------------------------------
create or replace function public.prune_events()
returns bigint
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_noise bigint;
  v_old bigint;
  v_minutes bigint;
  v_days bigint;
  -- kill_minute guarda hoje e os 7 dias inteiros antes de hoje (UTC)
  v_cut timestamptz := (date_trunc('day', now() at time zone 'UTC') - interval '7 days') at time zone 'UTC';
  -- kill_day guarda 90 dias; mais velho que isso nem vale somar
  v_day_cut date := (now() at time zone 'UTC')::date - 90;
begin
  delete from public.events
   where received_at < now() - interval '2 days'
     and (type in ('state.patch', 'battle.cura', 'wild_fled')
          or (type in ('action.sent', 'action.blocked')
              and coalesce(data->>'action', '') not in ('market.criar', 'market.cancelar', 'market.meus'))
          or (type = 'unknown'
              and coalesce(data->>'t', '') not in ('venda', 'marketComprado', 'aviso', 'mktSorteio'))
          -- a fila de anúncios de um item: o worker grava o resumo em market_asks na hora
          or (type = 'market.reply' and data->>'aba' = 'item'));
  get diagnostics v_noise = row_count;
  -- os volumosos do worker antigo (o novo soma em kill_minute)
  delete from public.events
   where type in ('kill', 'capture_attempt', 'item.consumed')
     and received_at < now() - interval '1 day';
  get diagnostics v_old = row_count;
  v_noise := v_noise + v_old;
  delete from public.events where received_at < now() - interval '30 days';
  get diagnostics v_old = row_count;

  -- os dias inteiros que saem de kill_minute viram totais diários. Soma (não troca) no conflito: um minuto
  -- reenviado atrasado para um dia que já saiu entra no total desse dia na passada seguinte.
  insert into public.kill_day as d (account_id, day, hunt_slug, active_species_id, minutes, kills, xp, gold,
                                    consumables_gold, balls_gold, active_level_sum, kills_leveled,
                                    capture_attempts, capture_successes, last_minute, last_chance, last_ball_id,
                                    last_chance_minute)
  select k.account_id, (k.minute at time zone 'UTC')::date, k.hunt_slug, k.active_species_id,
         count(distinct k.minute) filter (where k.kills > 0),
         sum(k.kills), sum(k.xp), sum(k.gold), sum(k.consumables_gold), sum(k.balls_gold),
         sum(k.active_level_sum), sum(k.kills_leveled), sum(k.capture_attempts), sum(k.capture_successes),
         max(k.minute),
         (array_agg(k.last_chance order by k.minute desc, k.part desc) filter (where k.last_chance is not null))[1],
         (array_agg(k.last_ball_id order by k.minute desc, k.part desc) filter (where k.last_chance is not null))[1],
         max(k.minute) filter (where k.last_chance is not null)
    from public.kill_minute k
   where k.minute < v_cut
     and k.minute >= v_day_cut::timestamp at time zone 'UTC'
   group by k.account_id, (k.minute at time zone 'UTC')::date, k.hunt_slug, k.active_species_id
  on conflict (account_id, day, hunt_slug, active_species_id) do update
     set minutes           = d.minutes + excluded.minutes,
         kills             = d.kills + excluded.kills,
         xp                = d.xp + excluded.xp,
         gold              = d.gold + excluded.gold,
         consumables_gold  = d.consumables_gold + excluded.consumables_gold,
         balls_gold        = d.balls_gold + excluded.balls_gold,
         active_level_sum  = d.active_level_sum + excluded.active_level_sum,
         kills_leveled     = d.kills_leveled + excluded.kills_leveled,
         capture_attempts  = d.capture_attempts + excluded.capture_attempts,
         capture_successes = d.capture_successes + excluded.capture_successes,
         last_minute       = greatest(d.last_minute, excluded.last_minute),
         last_chance       = case when excluded.last_chance_minute >= coalesce(d.last_chance_minute, '-infinity')
                                  then excluded.last_chance else d.last_chance end,
         last_ball_id      = case when excluded.last_chance_minute >= coalesce(d.last_chance_minute, '-infinity')
                                  then excluded.last_ball_id else d.last_ball_id end,
         last_chance_minute = greatest(d.last_chance_minute, excluded.last_chance_minute);
  delete from public.kill_minute where minute < v_cut;
  get diagnostics v_minutes = row_count;
  delete from public.kill_day where day < v_day_cut;
  get diagnostics v_days = row_count;
  return v_noise + v_old + v_minutes + v_days;
end;
$$;
