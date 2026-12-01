import type { SupabaseClient } from "@supabase/supabase-js";

/**
 * Lucro por caminho (docs/design/lucro-evoluir-e-forca-por-gema.md): vender como está, evoluir até cada forma
 * da cadeia ou megaevoluir, com o custo das pedras e dos fragmentos pelo preço de hoje e o preço justo do destino.
 * Só para os pokémon que o Mercado aceita (nível 50+ e nota 3,5+, ou shiny, ou P5).
 */
export type EvoPath = {
  pokemon_id: number;
  path: "keep" | "evolve" | "mega";
  steps: number;
  target_id: number;
  target_name: string | null;
  need_level: number | null;
  level_ok: boolean;
  costs: { name: string; qty: number; unit: number | null }[];
  cost: number | null; // null: algum item sem preço
  fair: number | null;
  fair_net: number | null;
  sales: number;
  confidence: "ok" | "low";
  keep_net: number | null;
  gain: number | null; // a mais que vender como está, já sem o custo; null com poucas referências
};

const n = (v: unknown): number | null => (v == null ? null : Number.isFinite(Number(v)) ? Number(v) : null);

export async function loadEvolvePaths(sb: SupabaseClient, accountId: string): Promise<Map<number, EvoPath[]>> {
  const { data, error } = await sb.rpc("pokemon_evolve_paths", { p_account_id: accountId });
  if (error) throw new Error(error.message);
  const out = new Map<number, EvoPath[]>();
  for (const r of (data ?? []) as Record<string, unknown>[]) {
    const id = Number(r.pokemon_id);
    const p: EvoPath = {
      pokemon_id: id,
      path: r.path === "mega" ? "mega" : r.path === "evolve" ? "evolve" : "keep",
      steps: Number(r.steps ?? 0),
      target_id: Number(r.target_id),
      target_name: typeof r.target_name === "string" ? r.target_name : null,
      need_level: n(r.need_level),
      level_ok: r.level_ok !== false,
      costs: Array.isArray(r.costs)
        ? (r.costs as Record<string, unknown>[]).map((c) => ({ name: String(c.name), qty: Number(c.qty) || 0, unit: n(c.unit) }))
        : [],
      cost: n(r.cost),
      fair: n(r.fair),
      fair_net: n(r.fair_net),
      sales: Number(r.sales ?? 0),
      confidence: r.confidence === "ok" ? "ok" : "low",
      keep_net: n(r.keep_net),
      gain: n(r.gain),
    };
    const list = out.get(id) ?? [];
    list.push(p);
    out.set(id, list);
  }
  return out;
}

/** O melhor caminho que dá lucro (gain > 0), para um selo na lista; null se nenhum compensa. */
export function bestGain(paths: EvoPath[] | undefined): EvoPath | null {
  let best: EvoPath | null = null;
  for (const p of paths ?? []) if (p.gain != null && p.gain > 0 && (!best || p.gain > (best.gain ?? 0))) best = p;
  return best;
}

/**
 * Força por gema (docs/design/lucro-evoluir-e-forca-por-gema.md): o poder do jogo cresce em linha reta com o
 * nível, então poder ÷ nível × 100 compara o nascimento e poder ÷ preço diz quanto de força cada gema compra.
 */
export type PowerSpecies = {
  species_id: number;
  name: string | null;
  shiny: boolean;
  sales: number;
  price: number;
  level: number;
  power: number;
  power100: number;
  power_per_gem: number;
  power100_per_gem: number;
  last_sale_at: string | null;
};

export type PowerSale = {
  sale_id: number;
  sold_at: string;
  species_id: number;
  name: string | null;
  shiny: boolean;
  potency: number | null;
  grade: number | null;
  level: number;
  power: number;
  power100: number;
  price: number;
  power_per_gem: number;
};

export async function loadPowerPerGem(sb: SupabaseClient): Promise<{ species: PowerSpecies[]; deals: PowerSale[] }> {
  const [sp, deals] = await Promise.all([
    sb.rpc("pokemon_power_per_gem").limit(40),
    sb.rpc("pokemon_power_sales").order("power_per_gem", { ascending: false }).limit(20),
  ]);
  if (sp.error) throw new Error(sp.error.message);
  if (deals.error) throw new Error(deals.error.message);
  return {
    species: ((sp.data ?? []) as Record<string, unknown>[]).map((r) => ({
      species_id: Number(r.species_id), name: typeof r.name === "string" ? r.name : null, shiny: !!r.shiny,
      sales: Number(r.sales ?? 0), price: Number(r.price), level: Number(r.level), power: Number(r.power),
      power100: Number(r.power100), power_per_gem: Number(r.power_per_gem), power100_per_gem: Number(r.power100_per_gem),
      last_sale_at: typeof r.last_sale_at === "string" ? r.last_sale_at : null,
    })),
    deals: ((deals.data ?? []) as Record<string, unknown>[]).map((r) => ({
      sale_id: Number(r.sale_id), sold_at: String(r.sold_at), species_id: Number(r.species_id),
      name: typeof r.name === "string" ? r.name : null, shiny: !!r.shiny, potency: n(r.potency), grade: n(r.grade),
      level: Number(r.level), power: Number(r.power), power100: Number(r.power100), price: Number(r.price),
      power_per_gem: Number(r.power_per_gem),
    })),
  };
}
