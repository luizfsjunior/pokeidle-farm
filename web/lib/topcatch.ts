import type { SupabaseClient } from "@supabase/supabase-js";

/**
 * Regras do Top Catch lidas do módulo do jogo `shared/top-catch.mjs` (guardado em game_files pelo worker).
 * Épico F1: a faixa de prêmio da posição e o próximo marco de espécies, como a tela do jogo mostra.
 *
 * O módulo não é executado: as constantes saem por expressão regular, e o que não for reconhecido fica de
 * fora (o card mostra só o que deu para ler). Se o jogo mudar o formato, o card perde o marco, não quebra.
 */

export type PrizeBand = { from: number; to: number; diamonds: number | null };
export type Milestone = { at: number; prizes: string[] };
export type TopCatchRules = { bands: PrizeBand[]; milestones: Milestone[] };

const EMPTY: TopCatchRules = { bands: [], milestones: [] };

/** O literal `[...]` que vem depois de `NOME =`, com colchetes aninhados. */
function arrayLiteral(src: string, name: string): string | null {
  const m = new RegExp(`\\b${name}\\s*=\\s*(?:Object\\.freeze\\()?\\s*\\[`).exec(src);
  if (!m) return null;
  let depth = 0;
  const start = m.index + m[0].length - 1;
  for (let i = start; i < src.length; i++) {
    const c = src[i];
    if (c === "[") depth++;
    else if (c === "]" && --depth === 0) return src.slice(start + 1, i);
  }
  return null;
}

/** Quebra `{...}, {...}` do primeiro nível em pedaços, um por objeto. */
function topObjects(block: string): string[] {
  const out: string[] = [];
  let depth = 0;
  let start = -1;
  for (let i = 0; i < block.length; i++) {
    const c = block[i];
    if (c === "{" || c === "[") {
      if (depth === 0 && c === "{") start = i;
      depth++;
    } else if (c === "}" || c === "]") {
      depth--;
      if (depth === 0 && c === "}" && start >= 0) {
        out.push(block.slice(start, i + 1));
        start = -1;
      }
    }
  }
  return out;
}

const numIn = (s: string, key: string) => {
  const m = new RegExp(`\\b${key}\\s*:\\s*([\\d_]+)`).exec(s);
  return m ? Number(m[1].replace(/_/g, "")) : null;
};

const PRIZE_WORDS: Record<string, string> = {
  diamantes: "diamantes", gemas: "gemas", ouro: "ouro", moedas: "ouro", tickets: "tickets", xp: "XP",
};

/** Texto curto dos prêmios de um marco: "5 diamantes", "2 Rare Candy". Formatos desconhecidos ficam de fora. */
function prizesOf(obj: string): string[] {
  const out: string[] = [];
  // itens: { item|nome|name: 'Nome', qtd|quantidade|qty|n: 2 }, em qualquer profundidade
  for (const o of obj.match(/\{[^{}]*\}/g) ?? []) {
    const name = /\b(?:item|nome|name)\s*:\s*['"]([^'"]+)['"]/.exec(o)?.[1];
    const qty = numIn(o, "qtd") ?? numIn(o, "quantidade") ?? numIn(o, "qty") ?? numIn(o, "n") ?? 1;
    if (name) out.push(`${qty} ${name}`);
  }
  // moedas soltas: diamantes: 5, gemas: 10...
  for (const [key, label] of Object.entries(PRIZE_WORDS)) {
    const v = numIn(obj, key);
    if (v != null && v > 0) out.push(`${v.toLocaleString("pt-BR")} ${label}`);
  }
  return out;
}

export function parseTopCatch(src: string | null): TopCatchRules {
  if (!src) return EMPTY;
  const bands: PrizeBand[] = [];
  const faixas = arrayLiteral(src, "FAIXAS_TOP_CATCH");
  if (faixas) {
    let from = 1;
    for (const o of topObjects(faixas)) {
      const to = numIn(o, "ate");
      if (to == null) continue;
      bands.push({ from, to, diamonds: numIn(o, "diamantes") });
      from = to + 1;
    }
  }

  const milestones: Milestone[] = [];
  const premios = arrayLiteral(src, "MARCOS_PREMIO_TOP_CATCH");
  if (premios) {
    for (const o of topObjects(premios)) {
      const at = numIn(o, "marco");
      if (at == null) continue;
      const inner = o.replace(/\bmarco\s*:\s*[\d_]+\s*,?/, "");
      milestones.push({ at, prizes: prizesOf(inner) });
    }
  }
  const marcos = arrayLiteral(src, "MARCOS_TOP_CATCH");
  if (marcos) {
    for (const v of marcos.split(",").map((x) => Number(x.trim().replace(/_/g, ""))).filter((x) => Number.isFinite(x) && x > 0)) {
      if (!milestones.some((m) => m.at === v)) milestones.push({ at: v, prizes: [] });
    }
  }
  milestones.sort((a, b) => a.at - b.at);
  return { bands, milestones };
}

export async function loadTopCatchRules(sb: SupabaseClient): Promise<TopCatchRules> {
  const { data } = await sb.from("game_files").select("content").eq("path", "shared/top-catch.mjs").maybeSingle();
  return parseTopCatch((data?.content as string | undefined) ?? null);
}

/** O próximo marco acima de `n` espécies (o `marcoDe` do jogo), ou null se já passou de todos. */
export function nextMilestone(rules: TopCatchRules, n: number): Milestone | null {
  return rules.milestones.find((m) => m.at > n) ?? null;
}

/** A faixa de prêmio de uma posição (1º, 2º, 3º, até o 100º). */
export function bandOf(rules: TopCatchRules, position: number | null): PrizeBand | null {
  if (position == null) return null;
  return rules.bands.find((b) => position >= b.from && position <= b.to) ?? null;
}
