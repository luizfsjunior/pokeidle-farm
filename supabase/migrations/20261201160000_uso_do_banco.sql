-- Card "Banco" no painel (épico 0, tarefa 0.4; docs/design/retencao-eventos.md, "01/12: card Banco").
-- O plano grátis do Supabase para em 500 MB, e o banco já passou do limite duas vezes (18/11 e 23/11) sem
-- ninguém ver chegando. db_usage() devolve o tamanho atual, as maiores tabelas e os tipos de evento que mais
-- ocupam, para a página Métricas mostrar.
--
-- security definer: pg_database_size e o tamanho das tabelas não dependem da RLS, e a contagem por tipo
-- precisa ver a events inteira (o painel vê só as contas do dono). Não devolve dado de conta nenhuma.

create or replace function public.db_usage()
returns jsonb
language sql
stable
security definer
set search_path = ''
as $$
  select jsonb_build_object(
    'db_bytes', pg_database_size(current_database()),
    'limit_bytes', 500 * 1024 * 1024,
    'measured_at', now(),
    'tables', (
      select coalesce(jsonb_agg(t order by t.bytes desc), '[]'::jsonb)
        from (select c.relname as name, pg_total_relation_size(c.oid) as bytes
                from pg_catalog.pg_class c
                join pg_catalog.pg_namespace n on n.oid = c.relnamespace
               where n.nspname = 'public' and c.relkind in ('r', 'm')
               order by 2 desc
               limit 6) t),
    -- os tipos mais gravados nas últimas 24 h: é o que faz o banco crescer. (Somar o tamanho de cada tipo na
    -- events inteira leva ~2 s; contar 24 h leva ~0,1 a 0,5 s.)
    'event_types_24h', (
      select coalesce(jsonb_agg(t order by t.rows desc), '[]'::jsonb)
        from (select e.type, count(*) as rows
                from public.events e
               where e.received_at > now() - interval '24 hours'
               group by e.type
               order by 2 desc
               limit 6) t),
    'events_24h', (select count(*) from public.events e where e.received_at > now() - interval '24 hours')
  );
$$;

revoke all on function public.db_usage() from public, anon;
grant execute on function public.db_usage() to authenticated, service_role;
