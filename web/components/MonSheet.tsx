"use client";

import { useEffect } from "react";
import { Sprite } from "@/components/Sprite";
import { Matchups, Moves, PvpRange, StatBars, StatRadar, TypeChips } from "@/components/SpeciesFacts";
import { dateTime, num } from "@/lib/format";
import {
  BAND_PT, RARITY_PT, bandOf, qualityPercentile, tierIvSum, tierPotency, tierQuality, gradeWithLineage, isLegendary, loadAncestors, loadGameRules, loadSpeciesInfo,
  type Stat, RULES_VERSION } from "@/lib/pokemon";
import type { EvoPath } from "@/lib/evolve";
import type { MonPrice } from "@/lib/prices";
import type { Mon } from "@/lib/profile";
import { usePanel } from "@/lib/query/hooks";
import type { Atlas } from "@/lib/sprites";

const two = new Intl.NumberFormat("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/** Hora da captura: o jogo manda em ms; aceita também texto ISO. */
function caughtLabel(v: unknown): string | null {
  if (typeof v === "number" && v > 0) return dateTime(new Date(v).toISOString());
  if (typeof v === "string" && v) return dateTime(v);
  return null;
}

/**
 * A ficha de um pokémon da conta, como a do jogo: nota e faixa, potência, qualidade e IV, os stats,
 * os tipos (fraquezas e forças), o alcance no PvP, os golpes e a evolução (docs/design/ficha-pokemon.md).
 */
export function MonSheet({ mon, atlas, looktypes, active, onClose, children, price, paths }: {
  price?: MonPrice | null; // undefined: a página não carrega preço; null: a espécie não tem vendas
  paths?: EvoPath[] | null; // undefined: a página não carrega; null: o Mercado não aceita este pokémon
  mon: Mon;
  atlas: Atlas | null;
  looktypes: Map<number, number>;
  active?: boolean;
  onClose: () => void;
  children?: React.ReactNode; // ações (tornar ativo, pôr na equipe)
}) {
  const sid = mon.species_id ?? null;
  const { data: rules } = usePanel(["game-rules", RULES_VERSION], loadGameRules, { staleTime: 30 * 60_000 });
  const sp = usePanel(["species-info", sid], (sb) => loadSpeciesInfo(sb, sid!), { enabled: sid != null, staleTime: 30 * 60_000 });
  const anc = usePanel(["species-ancestors", sid], (sb) => loadAncestors(sb, sid!), { enabled: sid != null, staleTime: 30 * 60_000 });
  const s = sp.data ?? null;

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const ivs = (mon.ivs ?? undefined) as Partial<Record<Stat, number>> | undefined;
  const legendary = isLegendary(s?.rarity ?? null);
  // a nota que o jogo manda vale mais; o cálculo próprio fica para perfis antigos
  const g = typeof mon.grade === "number" ? mon.grade : s?.base && ivs && mon.quality != null
    ? gradeWithLineage({ ivs, quality: mon.quality, potency: mon.potency ?? 1, shiny: !!mon.shiny }, s.base, anc.data ?? [], rules?.evoGain ?? null)
    : null;
  const band = g != null && rules ? bandOf(rules.bands, g) : null;
  const xpPct = mon.xp != null && mon.xp_level != null && mon.xp_next != null && mon.xp_next > mon.xp_level
    ? Math.min(1, Math.max(0, (mon.xp - mon.xp_level) / (mon.xp_next - mon.xp_level))) : null;
  const caught = caughtLabel(mon.caught_at);
  const title = mon.nickname || mon.name || s?.name || `#${sid ?? "?"}`;

  return (
    <>
      <div className="drawer-backdrop" onClick={onClose} aria-hidden />
      <aside className="drawer mon-sheet" role="dialog" aria-modal="true" aria-label={`Ficha de ${title}`}>
        <div className="drawer-head">
          <div className={`drawer-stage sheet-stage ${band ? `band-${band.id}` : ""} ${mon.shiny ? "is-shiny" : ""}`}>
            <Sprite mon={mon} atlas={atlas} looktypes={looktypes} size={88} />
          </div>
          <div>
            <h2>{title}{mon.shiny && <span title="Shiny" aria-label="shiny"> ✨</span>}</h2>
            {mon.nickname && <div className="small muted">{mon.name ?? s?.name}</div>}
            <div className="small">
              <span className="num">Nv {num(mon.level ?? null)}</span>
              {active && <span className="muted"> · ativo</span>}
              {mon.slot != null && !active && <span className="muted"> · na equipe</span>}
            </div>
            {s && <div className="sheet-types"><TypeChips s={s} /></div>}
          </div>
          <button type="button" className="drawer-close" onClick={onClose} aria-label="Fechar">×</button>
        </div>

        <div className="drawer-body">
          <div className={`grade-plate ${band ? `band-${band.id}` : ""} ${legendary ? "band-glitch" : ""}`}>
            <span className="grade-label">Nota</span>
            <span className="grade-value num">{legendary ? "Inestimável" : g != null ? two.format(g) : "—"}</span>
            <span className="grade-band">
              {legendary ? "Glitch" : band ? BAND_PT[band.id] ?? band.id : g != null ? "de 0 a 10, dentro da espécie" : "sem IV no perfil ainda"}
            </span>
          </div>

          <div className="sheet-figures">
            <Fig label="Potência" value={mon.potency != null ? `P${mon.potency}` : "—"}
              tier={mon.potency != null ? tierPotency(mon.potency) : null}
              title={mon.potency != null ? `Potência ${mon.potency} de 5` : undefined} />
            <Fig label="Qualidade" value={mon.quality != null ? two.format(mon.quality) : "—"}
              tier={mon.quality != null ? tierQuality(mon.quality) : null}
              title={mon.quality != null ? `Melhor que ${Math.round(qualityPercentile(mon.quality) * 100)}% dos nascimentos (vai de 0,80 a 1,80)` : undefined} />
            <Fig label="IV" value={mon.iv_sum != null ? `${mon.iv_sum}/192` : "—"}
              tier={mon.iv_sum != null ? tierIvSum(mon.iv_sum) : null}
              title={mon.iv_sum != null ? `${Math.round(((mon.iv_sum - 6) / 186) * 100)}% do caminho entre o IV mínimo (6) e o máximo (192)` : undefined} />
            <Fig label="Poder" value={num(mon.power ?? null, { compact: true })} kind="power" title="Força de luta na caça" />
            {mon.max_hp != null && (
              <Fig label={`HP de ${num(mon.max_hp, { compact: true })}`} value={num(mon.hp ?? null, { compact: true })}
                kind={hpKind(mon.hp, mon.max_hp)} title={`HP ${Math.round(((mon.hp ?? 0) / mon.max_hp) * 100)}%`} />
            )}
            {(mon.refine_total ?? 0) > 0 && <Fig label="Refino" value={`+${num(mon.refine_total ?? 0)}`} />}
          </div>

          {xpPct != null && (
            <div>
              <div className="spread small"><span className="muted">XP do nível</span><span className="num">{Math.round(xpPct * 100)}%</span></div>
              <div className="hpbar xpbar"><span style={{ width: `${xpPct * 100}%` }} /></div>
            </div>
          )}

          {price !== undefined && <MarketPrice p={price} />}
          {paths !== undefined && <EvolveProfit paths={paths} />}

          {children}

          <section>
            <h3>Stats</h3>
            {sp.isLoading ? <p className="muted small">Carregando a espécie…</p> : (
              <>
                <StatRadar base={s?.base ?? null} ivs={ivs} stats={mon.stats ?? undefined} />
                <details className="stat-table">
                  <summary>Ver os números</summary>
                  <StatBars base={s?.base ?? null} ivs={ivs} stats={mon.stats ?? undefined} refine={refineOf(mon.refine)} />
                </details>
              </>
            )}
            {!ivs && <p className="muted small">O IV por stat aparece depois que o worker gravar o perfil de novo (até 2 minutos).</p>}
          </section>

          {s && (
            <>
              <section>
                <h3>Tipos</h3>
                <Matchups s={s} rules={rules} />
              </section>
              <section>
                <h3>No PvP</h3>
                <PvpRange base={s.base} />
              </section>
              <section>
                <h3>Evolução</h3>
                <EvoLine s={s} level={mon.level} />
              </section>
              <section>
                <h3>Golpes</h3>
                <Moves attacks={s.attacks} level={mon.level} />
              </section>
            </>
          )}

          <dl className="dex-facts">
            {s?.rarity && <><dt>Raridade</dt><dd>{RARITY_PT[s.rarity] ?? s.rarity}</dd></>}
            {caught && <><dt>Capturado em</dt><dd>{caught}</dd></>}
            {typeof mon.caught_by === "string" && <><dt>Capturado por</dt><dd>{mon.caught_by}</dd></>}
            {mon.caught_by === true && <><dt>Capturado por</dt><dd>esta conta</dd></>}
            <dt>ID</dt><dd className="num muted">{mon.id}</dd>
          </dl>
        </div>
      </aside>
    </>
  );
}

/** Preço justo no Mercado (docs/design/preco-justo-pokemon.md): três preços para vender e a raridade. */
function MarketPrice({ p }: { p: MonPrice | null }) {
  if (!p) {
    return (
      <section className="mon-price">
        <h3>No Mercado</h3>
        <p className="muted small">Nenhuma venda desta espécie nos últimos 30 dias.</p>
      </section>
    );
  }
  const low = p.confidence !== "ok";
  return (
    <section className="mon-price">
      <h3>No Mercado</h3>
      {low ? (
        <p className="small">
          <strong>Poucas referências</strong>: {p.sales === 0 ? "nenhuma venda" : `só ${num(p.sales)} ${p.sales === 1 ? "venda" : "vendas"}`} da
          espécie com o mesmo shiny, potência e nível parecido (precisa de 5).
          {p.fair != null && <span className="muted"> O que há sugere ~{num(p.fair)} gemas.</span>}
        </p>
      ) : (
        <>
          <div className="sheet-figures">
            <Fig label="Rápido" value={`💎 ${num(p.quick)}`} title="Vende em pouco tempo: 1 em cada 4 vendas parecidas saiu por menos" />
            <Fig label="Justo" value={`💎 ${num(p.fair)}`} tier={3} title="O preço do meio das vendas parecidas (recentes e de nota parecida pesam mais)" />
            <Fig label="Esperar" value={`💎 ${num(p.patient)}`} title="Para quem pode esperar: 3 em cada 4 vendas parecidas saíram por menos" />
          </div>
          <p className="small muted" style={{ margin: ".4rem 0 0" }}>
            Pelo justo, entram {num(p.fair_net)} gemas depois da comissão. Base: {num(p.sales)} vendas
            {p.match === "band" ? " de potência na mesma faixa" : " de mesma potência"}, nível entre a metade e o dobro
            {p.outliers > 0 && `, ${num(p.outliers)} fora por preço fora da curva`}; mediana simples {num(p.median)}.
          </p>
        </>
      )}
      {p.top_pct != null && p.species_sales > 0 && (
        <p className="small" style={{ margin: ".3rem 0 0" }}>
          Raridade: <strong>top {num(p.top_pct)}%</strong> da nota entre {num(p.species_sales)} vendidos da espécie.
        </p>
      )}
    </section>
  );
}

const PATH_PT = { keep: "Vender como está", evolve: "Evoluir", mega: "Megaevoluir" } as const;

/**
 * Lucro por caminho (docs/design/lucro-evoluir-e-forca-por-gema.md): o líquido de vender o destino, menos as
 * pedras e os fragmentos pelo preço de hoje, contra vender como está.
 */
function EvolveProfit({ paths }: { paths: EvoPath[] | null }) {
  if (paths === null) {
    return (
      <section className="mon-price">
        <h3>Evoluir compensa?</h3>
        <p className="muted small">O Mercado só aceita pokémon de nível 50+ e nota 3,5+ (ou shiny, ou P5).</p>
      </section>
    );
  }
  const moves = paths.filter((p) => p.path !== "keep");
  if (moves.length === 0) return null;
  const keep = paths.find((p) => p.path === "keep");
  return (
    <section className="mon-price">
      <h3>Evoluir compensa?</h3>
      <div className="table-scroll">
        <table className="evo-profit">
          <thead><tr><th>Caminho</th><th className="r">Custo</th><th className="r">Líquido</th><th className="r">A mais</th></tr></thead>
          <tbody>
            {keep && (
              <tr>
                <td>{PATH_PT.keep}</td>
                <td className="r num">—</td>
                <td className="r num">{keep.confidence === "ok" ? `💎 ${num(keep.fair_net)}` : <span className="muted" title={`${num(keep.sales)} vendas parecidas`}>poucas ref.</span>}</td>
                <td className="r num">—</td>
              </tr>
            )}
            {moves.map((p) => (
              <tr key={`${p.path}-${p.target_id}`}>
                <td>
                  {PATH_PT[p.path]}: <b>{p.target_name ?? `#${p.target_id}`}</b>
                  {!p.level_ok && p.need_level != null && <span className="muted small"> · precisa Nv {num(p.need_level)}</span>}
                </td>
                <td className="r num" title={p.costs.map((c) => `${c.qty}× ${c.name} a ${c.unit == null ? "?" : num(c.unit)}`).join(" + ")}>
                  {p.cost == null ? "?" : `💎 ${num(p.cost)}`}
                </td>
                <td className="r num">
                  {p.confidence === "ok" ? `💎 ${num(p.fair_net)}` : (
                    <span className="muted" title={p.fair != null ? `o que há sugere ~${num(p.fair)} brutas` : "nenhuma venda parecida"}>
                      {p.sales === 0 ? "sem vendas" : `${num(p.sales)} vendas`}
                    </span>
                  )}
                </td>
                <td className={`r num ${p.gain == null ? "muted" : p.gain > 0 ? "good-text" : "tone-bad"}`}>
                  {p.gain == null ? "—" : `${p.gain > 0 ? "+" : ""}${num(p.gain)}`}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="small muted" style={{ margin: ".4rem 0 0" }}>
        Líquido: o preço justo do destino (mesmo shiny, potência, nível e TMs) depois da comissão. Custo: 1 pedra do tipo
        por evolução e 10 fragmentos de Mega Stone (shiny pede o fragmento shiny), pelo preço de hoje. &quot;A mais&quot; só sai
        com 5 vendas parecidas do destino. A pedra da mega não volta.
      </p>
    </section>
  );
}

function refineOf(v: unknown): Record<string, number> | undefined {
  return v && typeof v === "object" ? (v as Record<string, number>) : undefined;
}

function hpKind(hp: number | undefined, max: number): string {
  const f = (hp ?? 0) / max;
  return f >= 0.6 ? "hp-ok" : f >= 0.3 ? "hp-mid" : "hp-low";
}

/** Um número da ficha como selo; `tier` (1–5) pinta como os degraus do jogo, do cinza ao dourado. */
function Fig({ label, value, tier, kind, title }: { label: string; value: string; tier?: number | null; kind?: string; title?: string }) {
  return (
    <div className={`figure selo ${tier ? `tier-${tier}` : ""} ${kind ?? ""}`} title={title}>
      <span className="figure-value num">{value}</span>
      <span className="figure-label">{label}</span>
    </div>
  );
}

export function EvoLine({ s, level }: { s: { evolves_to: number | null; evolves_to_name: string | null; evolve_level: number | null; parents: { species_id: number; name: string | null }[] }; level?: number }) {
  const parts: React.ReactNode[] = [];
  if (s.parents.length) parts.push(<span key="p">Vem de {s.parents.map((p) => p.name ?? `#${p.species_id}`).join(" ou ")}. </span>);
  if (s.evolves_to != null) {
    const need = s.evolve_level;
    parts.push(
      <span key="n">
        Evolui para <b>{s.evolves_to_name ?? `#${s.evolves_to}`}</b>
        {need != null && <> no Nv {num(need)}</>}
        {need != null && level != null && (level >= need ? <span className="good-text"> · nível atingido</span> : <span className="muted"> · faltam {num(need - level)} níveis</span>)}
        .
      </span>,
    );
  } else parts.push(<span key="f" className="muted">Forma final.</span>);
  return <p className="small" style={{ margin: 0 }}>{parts}</p>;
}
