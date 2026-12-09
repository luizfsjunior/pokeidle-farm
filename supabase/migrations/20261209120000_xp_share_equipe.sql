-- XP Share da Equipe (jogo de 08/12): os 4 da equipe que não lutam ganham uma fatia do XP de cada abate do pokémon
-- ativo. O painel mostra quanto isso rende por hora (card "Fazendo agora"); a base é o XP do pokémon ativo, que o
-- worker passa a somar por minuto. A fatia (%) vem das regras do welcome, em game_catalog 'regras'.xpShareEquipe.
-- Coluna nova com padrão 0: as linhas antigas e um worker que ainda não manda o campo continuam valendo.
alter table public.kill_minute add column if not exists xp_pokemon bigint not null default 0;
