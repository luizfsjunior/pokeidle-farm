-- Teste de kill_minute com 7 dias + totais diários em kill_day (docs/design/retencao-eventos.md,
-- "kill_minute: 7 dias + totais diários"). O prune_events() leva os dias velhos para kill_day e o melhor pokémon
-- por hunt (hunt_actives) e a última chance (rank_hunt_stats) continuam iguais. As datas são relativas a hoje
-- (o corte depende de now()); os dados são de uma conta de teste e saem no fim.
\set ON_ERROR_STOP 1

insert into auth.users (id) values ('00000000-0000-0000-0000-0000000000d1');
insert into public.accounts (id, owner_id, nick, role) values
  ('00000000-0000-0000-0000-000000000d0a', '00000000-0000-0000-0000-0000000000d1', 'kd-conta', 'farm');

-- d10: 10 dias atrás (sai de kill_minute); d3: 3 dias atrás (fica); d100: fora até de kill_day
create temp table kd_days as
select (date_trunc('day', now() at time zone 'UTC') - interval '10 days') at time zone 'UTC' as d10,
       (date_trunc('day', now() at time zone 'UTC') - interval '3 days') at time zone 'UTC' as d3,
       (date_trunc('day', now() at time zone 'UTC') - interval '100 days') at time zone 'UTC' as d100;

insert into public.kill_minute (account_id, session_id, minute, hunt_slug, active_species_id, season, part,
                                kills, xp, gold, active_level_sum, kills_leveled, consumables_gold, balls_gold,
                                capture_attempts, capture_successes, last_chance, last_ball_id)
select '00000000-0000-0000-0000-000000000d0a', '00000000-0000-0000-0000-00000000005d', d + o::interval,
       h, sp, s, p, k, xp, g, ls, kl, cg, bg, ca, cs, ch, b
  from kd_days,
       lateral (values
         -- d10: o minuto 12:00 em duas partes (conta um minuto só), mais 12:01 em dia sazonal
         (d10, '12:00', 'rochaz', 990102, '',     0, 2, 200, 80, 60, 2, 10, 0, 0, 0, null::float8, null::int),
         (d10, '12:00', 'rochaz', 990102, '',     1, 1, 100, 40, 30, 1,  0, 0, 0, 0, null, null),
         (d10, '12:01', 'rochaz', 990102, 'ROCK', 0, 3, 300, 90,  0, 0,  0, 0, 0, 0, null, null),
         -- d10: outra espécie e as bolas (linha sem ativo); a chance das 13:00 é a última do dia
         (d10, '12:02', 'rochaz', 990103, '',     0, 1,  50, 10, 20, 1,  0, 0, 0, 0, null, null),
         (d10, '12:05', 'rochaz', 0,      '',     0, 0,   0,  0,  0, 0,  0, 30, 3, 1, 0.2, 1),
         (d10, '13:00', 'rochaz', 0,      '',     0, 0,   0,  0,  0, 0,  0, 20, 2, 0, 0.3, 2),
         -- d3: fica em kill_minute
         (d3,  '09:00', 'rochaz', 990102, '',     0, 4, 400, 100, 0, 0,  0, 0, 0, 0, null, null),
         -- d100: velho demais, só sai
         (d100, '09:00', 'rochaz', 990102, '',    0, 9, 900, 900, 0, 0,  0, 0, 0, 0, 0.9, 3)
       ) as v(d, o, h, sp, s, p, k, xp, g, ls, kl, cg, bg, ca, cs, ch, b);

do $$
declare
  a constant uuid := '00000000-0000-0000-0000-000000000d0a';
  v_before jsonb;
  v_after jsonb;
  v_chance_before float8;
  v_chance_after float8;
  v_ball int;
  r record;
begin
  -- antes do prune: só os últimos 30 dias (d100 fica fora da janela)
  select jsonb_agg(to_jsonb(x) order by x.active_species_id) into v_before
    from public.hunt_actives(now() - interval '30 days', a) x;
  select last_chance into v_chance_before
    from public.rank_hunt_stats(a, now() - interval '14 days') where hunt_slug = 'rochaz';
  assert v_chance_before = 0.3, format('última chance antes %s ≠ 0.3', v_chance_before);

  perform public.prune_events();

  -- kill_minute: só d3 ficou
  assert (select count(*) from public.kill_minute where account_id = a) = 1, 'kill_minute deveria ter só o dia 3';
  -- kill_day: d10 em três linhas (990102, 990103 e a das bolas), nada de d100
  assert (select count(*) from public.kill_day where account_id = a) = 3,
    format('kill_day com %s linhas ≠ 3', (select count(*) from public.kill_day where account_id = a));
  select * into r from public.kill_day where account_id = a and active_species_id = 990102;
  assert r.minutes = 2 and r.kills = 6 and r.xp = 600 and r.gold = 210 and r.consumables_gold = 10,
    format('kill_day 990102 errado: %s', to_jsonb(r));
  select * into r from public.kill_day where account_id = a and active_species_id = 0;
  assert r.capture_attempts = 5 and r.capture_successes = 1 and r.balls_gold = 50 and r.minutes = 0
     and r.last_chance = 0.3 and r.last_ball_id = 2,
    format('kill_day das bolas errado: %s', to_jsonb(r));

  -- as leituras não mudam
  select jsonb_agg(to_jsonb(x) order by x.active_species_id) into v_after
    from public.hunt_actives(now() - interval '30 days', a) x;
  assert v_before = v_after, format('hunt_actives mudou: %s → %s', v_before, v_after);
  select last_chance, last_ball_id into v_chance_after, v_ball
    from public.rank_hunt_stats(a, now() - interval '14 days') where hunt_slug = 'rochaz';
  assert v_chance_after = 0.3 and v_ball = 2, format('última chance depois %s/%s ≠ 0.3/2', v_chance_after, v_ball);
  -- a janela de 7 dias não pega d10
  assert not exists (select 1 from public.hunt_actives(now() - interval '7 days', a) x where x.active_species_id = 990103),
    'hunt_actives de 7 dias não deveria ver o dia 10';

  -- rodar de novo não soma duas vezes
  perform public.prune_events();
  select * into r from public.kill_day where account_id = a and active_species_id = 990102;
  assert r.kills = 6, format('segunda passada mudou kill_day: %s', r.kills);

  -- um minuto que chega atrasado para um dia que já saiu entra no total na passada seguinte
  insert into public.kill_minute (account_id, session_id, minute, hunt_slug, active_species_id, kills, xp,
                                  last_chance, last_ball_id)
  select a, '00000000-0000-0000-0000-00000000005e', d10 + interval '14:00', 'rochaz', 990102, 1, 100, null, null
    from kd_days;
  insert into public.kill_minute (account_id, session_id, minute, hunt_slug, active_species_id, kills, xp,
                                  last_chance, last_ball_id)
  select a, '00000000-0000-0000-0000-00000000005e', d10 + interval '11:00', 'rochaz', 0, 0, 0, 0.5, 4
    from kd_days;
  perform public.prune_events();
  select * into r from public.kill_day where account_id = a and active_species_id = 990102;
  assert r.kills = 7 and r.minutes = 3, format('minuto atrasado: kills %s minutos %s', r.kills, r.minutes);
  select * into r from public.kill_day where account_id = a and active_species_id = 0;
  assert r.last_chance = 0.3, format('chance mais velha não pode trocar a última: %s', r.last_chance);

  delete from public.kill_minute where account_id = a;
  delete from public.kill_day where account_id = a;
  delete from public.accounts where id = a;
  delete from auth.users where id = '00000000-0000-0000-0000-0000000000d1';
  raise notice 'kill_day: ok';
end;
$$;
