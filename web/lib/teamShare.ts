import type { SupabaseClient } from "@supabase/supabase-js";

/**
 * Exp. Share da Equipe (jogo de 08/12): os 4 da equipe que não lutam ganham `pct`% do XP de cada abate do pokémon
 * ativo, por cima dos 100% dele. A fatia vem das regras do welcome (game_catalog 'regras'.xpShareEquipe) e a base
 * é o XP do pokémon ativo somado por minuto em kill_minute.xp_pokemon (worker, kill_minutes.py).
 */
export type TeamShare = {
  pct: number | null; // null: o worker ainda não guardou a regra
  activeXpH: number | null; // XP/h do pokémon ativo na última hora (minutos com abate); null sem medida
};

const WINDOW_MIN = 60;

export async function loadTeamShare(sb: SupabaseClient, accountId: string): Promise<TeamShare> {
  const since = new Date(Date.now() - WINDOW_MIN * 60_000).toISOString();
  const [rules, kills] = await Promise.all([
    sb.from("game_catalog").select("share:data->xpShareEquipe").eq("key", "regras").maybeSingle(),
    sb.from("kill_minute").select("minute, kills, xp_pokemon").eq("account_id", accountId).gte("minute", since),
  ]);
  const raw = (rules.data as { share?: { pct?: unknown } } | null)?.share?.pct;
  const pct = typeof raw === "number" && raw >= 0 ? raw : null;
  // sem a coluna (migration ainda não aplicada) ou sem abates: sem medida
  const rows = kills.error ? [] : ((kills.data ?? []) as { minute: string; kills: number; xp_pokemon: number }[]);
  const minutes = new Set(rows.filter((r) => r.kills > 0).map((r) => r.minute)).size;
  const xp = rows.reduce((s, r) => s + (Number(r.xp_pokemon) || 0), 0);
  return { pct, activeXpH: minutes >= 5 && xp > 0 ? (xp / minutes) * 60 : null };
}

/** Quanto um membro da equipe ganha por hora pela fatia, e quantos níveis isso dá no nível de agora. */
export function memberShare(share: TeamShare, xpLevel?: number, xpNext?: number) {
  if (share.pct == null || share.activeXpH == null) return null;
  const xpH = share.activeXpH * (share.pct / 100);
  const span = xpNext != null && xpLevel != null ? xpNext - xpLevel : 0;
  return { xpH, levelsH: span > 0 ? xpH / span : null };
}
