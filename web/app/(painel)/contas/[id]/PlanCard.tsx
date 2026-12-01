import { Bar, Hint } from "@/components/Page";
import type { ActiveCapture } from "@/components/Capture";
import type { HuntHold } from "@/components/HuntPicker";
import { ago, dateTime, hours1, num } from "@/lib/format";

type Stone = { name: string; chance: number; gems: number | null; sold_week: number | null; per_week: number; counted_week: number };
export type GemOption = {
  slug: string;
  name: string | null;
  level: number;
  kills_per_hour: number;
  kph_source: "measured" | "measured_season" | "model" | "level" | "near_level" | "default";
  gems_per_hour: number;
  capped_gems_per_hour: number;
  stones: Stone[];
};
export type XpOption = {
  slug: string; name: string | null; level: number; kills_per_hour: number; kph_source: GemOption["kph_source"];
  xp_per_kill: number; xp_source: "bonus" | "measured" | "formula"; xp_per_hour: number;
};
/** Foco Outland (docs/design/foco-outland.md): uma hunt da Outland no plano. */
export type OutlandPick = {
  slug: string; name: string | null; level: number; kills_per_hour: number; kph_source: GemOption["kph_source"];
  gems_per_hour: number; drops_per_day: number;
};
/** Um bônus e se o número do plano o contou (worker/src/pokeidle_farm/bonus_tags.py). */
export type BonusTag = {
  id: string; label: string; effect: string | null; until: string | null;
  status: "counted" | "missing" | "na"; note: string;
};
export type GemsPlanData = {
  at: string;
  /** Os bônus valendo e se entraram no número (épico E; plano gravado antes de 01/12 vem sem). */
  bonuses?: BonusTag[];
  loot_mult?: number | null;
  objective?: "gems" | "xp" | "outland";
  /** Foco Outland antes do 150 (ou sem hunt segura lá): o plano é o do XP. */
  outland_locked?: boolean;
  outland_tier?: number | null;
  tier_mult?: number;
  active_level?: number | null;
  reason: string;
  dry_run: boolean;
  acting: boolean;
  current_hunt: string | null;
  target: GemOption | null;
  here: GemOption | null;
  options: GemOption[];
  month_gems_24h: number;
  degraded?: string[]; // o plano "sem_catalogo" vem sem
  /** Foco XP: buscando a pedra da próxima evolução (docs/design/foco-xp-pedra.md). */
  stone_hunt?: StoneHunt | null;
};
export type StoneHunt = {
  stone: string; evolve_level: number; active_level: number | null; hunt: string; name: string | null;
  chance: number; stones_per_hour: number; hours_expected: number;
};
export type ProgressPhase = {
  from_level: number; to_level: number; hunt: string; species_id: number; species: string | null; hours: number;
  kills_per_hour: number; xp_per_hour: number; potions_per_hour: number; net_gold_per_hour: number;
  stone?: string | null; // fase de busca da pedra de evolução
};
/** Evento `progress.plan` (docs/design/simulador-2-progressao.md): plano até o marco no foco XP. */
export type ProgressPlanData = {
  at: string; goal: number; hours: number; eta?: string; stuck_at: number | null; trainer_level: number;
  phases: ProgressPhase[];
  evolutions: { level: number; to: number; to_name?: string | null; stone: string; farm_hours?: number }[];
};

const KPH_SOURCE: Record<GemOption["kph_source"], string> = {
  measured: "medido",
  measured_season: "medido, ajustado ao dia sazonal",
  model: "previsto (simulador)",
  level: "estimado pelo nível",
  near_level: "estimado (nível próximo)",
  default: "estimado (padrão)",
};
const XP_SOURCE: Record<XpOption["xp_source"], string> = {
  bonus: "fórmula do jogo × bônus de XP de agora",
  measured: "medida na hunt",
  formula: "fórmula × bônus medido da conta",
};

const STATUS: Record<BonusTag["status"], { mark: string; text: string; cls: string }> = {
  counted: { mark: "✓", text: "contado", cls: "is-counted" },
  missing: { mark: "✗", text: "não contado", cls: "is-missing" },
  na: { mark: "–", text: "não muda este plano", cls: "is-na" },
};

/** Etiquetas de bônus (épico E): o que está valendo e se o número do plano contou. */
export function BonusTags({ tags }: { tags: BonusTag[] | undefined }) {
  if (!tags) return null; // plano antigo: o worker ainda não gravava
  if (tags.length === 0) return <p className="small muted" style={{ margin: 0 }}>Nenhum bônus valendo agora.</p>;
  return (
    <div className="stack" style={{ gap: ".3rem" }}>
      <div className="chips bonus-tags" aria-label="Bônus no plano">
        {tags.map((t) => {
          const st = STATUS[t.status];
          return (
            <span key={t.id} className={`chip ${st.cls}`} title={`${st.text}: ${t.note}`}>
              <span aria-label={st.text}>{st.mark}</span> <strong>{t.label}</strong>
              {t.effect && <span>{t.effect}</span>}
              {t.until && <span className="muted">até {dateTime(t.until)}</span>}
            </span>
          );
        })}
      </div>
      <details className="more">
        <summary>Como cada bônus entra</summary>
        <ul className="small" style={{ margin: ".3rem 0 0", paddingLeft: "1.1rem" }}>
          {tags.map((t) => (
            <li key={t.id}><strong>{t.label}</strong> ({STATUS[t.status].text}): {t.note}</li>
          ))}
        </ul>
      </details>
    </div>
  );
}

/**
 * Plano do foco XP (docs/design/foco-xp.md): a hunt de mais XP/h agora e o plano até o marco. O foco por pedras
 * saiu (docs/design/painel-ux-v2.md): conta ainda nele não mostra plano, o card "Fazendo agora" avisa.
 */
export function PlanCard({ plan, progress: raw = null, huntSlug = null, hold = null, capture = null }: {
  plan: GemsPlanData | null;
  progress?: ProgressPlanData | null;
  huntSlug?: string | null; // a hunt de agora (do perfil): a do plano pode estar velha
  hold?: HuntHold;
  capture?: ActiveCapture | null;
}) {
  // conta que já passou do marco (ex.: nível 381 com marco 150): o plano até ele não diz mais nada
  const progress = raw && raw.trainer_level < raw.goal ? raw : null;
  if (plan?.objective === "xp") return <XpCard plan={plan} progress={progress} huntSlug={huntSlug} hold={hold} capture={capture} />;
  if (plan?.objective === "outland") return <OutlandPlanCard plan={plan} huntSlug={huntSlug} hold={hold} capture={capture} />;
  return progress ? <section className="card stack"><ProgressPlan progress={progress} /></section> : null;
}

/** Foco XP (docs/design/foco-xp.md): a hunt de mais XP/h e as melhores opções. */
function XpCard({ plan, progress, huntSlug, hold, capture }: {
  plan: GemsPlanData; progress: ProgressPlanData | null; huntSlug: string | null; hold: HuntHold; capture: ActiveCapture | null;
}) {
  const target = plan.target as unknown as XpOption | null;
  const here = huntSlug ?? plan.current_hunt;
  const acting = !plan.dry_run && plan.acting;
  const holding = hold && new Date(hold.until) > new Date() ? hold : null;
  // por que a conta não está na hunt alvo
  const why = !target || target.slug === here ? null
    : !acting ? "o plano está em ensaio (não troca)"
    : capture ? `a captura de ${capture.species_name ?? "uma espécie"} segura a hunt`
    : holding ? `a hunt manual segura até ${dateTime(holding.until)}`
    : "trocando: espera uma folga no combate";
  const stale = Date.now() - new Date(plan.at).getTime() > 30 * 60_000;
  const options = (plan.options as unknown as XpOption[]) ?? [];
  const maxXp = Math.max(0, ...options.slice(0, 5).map((o) => o.xp_per_hour));
  return (
    <section className="card stack">
      <div className="spread">
        <div className="with-hint"><h2 style={{ margin: 0 }}>Plano de XP</h2><Hint>
          O ritmo é o medido na hunt, projetado para o nível do pokémon ativo; hunt nunca medida usa o simulador de combate.
          XP por abate: a fórmula do jogo (0,6 × nível² + 8) × os bônus de XP valendo agora, listados nas etiquetas. Os
          bônus multiplicam todas as hunts por igual: mudam o XP/h, não a hunt escolhida.
        </Hint></div>
        <span className={`small ${stale ? "warn-text" : "muted"}`}>plano {ago(plan.at)}{plan.active_level ? ` · ativo nível ${plan.active_level}` : ""}</span>
      </div>
      <p className="small" style={{ margin: 0 }}>
        <span className={`badge ${acting ? "ready" : ""}`}>{acting ? "Agindo" : "Em ensaio"}</span>{" "}
        Agora em {here ?? "—"} · alvo{" "}
        {target ? `${target.name ?? target.slug} (~${num(target.xp_per_hour, { compact: true })} XP/h)` : "nenhum"}
        {why && <span className="warn-text"> · {why}</span>}
        {(plan.degraded?.length ?? 0) > 0 && <span className="error"> · {plan.degraded?.join(", ")}</span>}
      </p>
      <BonusTags tags={plan.bonuses} />
      {plan.outland_locked && (
        <p className="small" style={{ margin: 0 }}>
          <strong>Foco Outland:</strong> a Outland abre no nível 150 do treinador. Até lá, a conta sobe de nível como no foco XP.
        </p>
      )}
      {plan.stone_hunt && (
        <p className="small" style={{ margin: 0 }}>
          <strong>Buscando {plan.stone_hunt.stone}</strong> para evoluir no {plan.stone_hunt.evolve_level}:{" "}
          {plan.stone_hunt.name ?? plan.stone_hunt.hunt}, ~{hours1(plan.stone_hunt.stones_per_hour)}{" "}
          por hora (~{hours1(plan.stone_hunt.hours_expected)} h para cair uma). Quando cair, evolui e volta para a hunt de XP.
        </p>
      )}
      <div className="table-scroll">
        <table>
          <thead><tr><th>Hunt</th><th>Nível</th><th>Abates/h</th><th>XP/abate</th><th>XP/h</th></tr></thead>
          <tbody>
            {options.slice(0, 5).map((o) => (
              <tr key={o.slug}>
                <td>{o.name ?? o.slug}</td>
                <td>{o.level}</td>
                <td title={KPH_SOURCE[o.kph_source]}>{num(o.kills_per_hour)}</td>
                <td title={XP_SOURCE[o.xp_source]}>{num(o.xp_per_kill)}</td>
                <td><Bar value={o.xp_per_hour} max={maxXp} tone="link" label={<strong>{num(o.xp_per_hour, { compact: true })}</strong>} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {progress && <ProgressPlan progress={progress} />}
    </section>
  );
}


const two = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 2 });

/** Foco Outland (docs/design/foco-outland.md): a hunt da Outland onde o ativo abate mais rápido. */
function OutlandPlanCard({ plan, huntSlug, hold, capture }: {
  plan: GemsPlanData; huntSlug: string | null; hold: HuntHold; capture: ActiveCapture | null;
}) {
  const target = plan.target as unknown as OutlandPick | null;
  const here = huntSlug ?? plan.current_hunt;
  const acting = !plan.dry_run && plan.acting;
  const holding = hold && new Date(hold.until) > new Date() ? hold : null;
  const why = !target || target.slug === here ? null
    : !acting ? "o plano está em ensaio (não troca)"
    : capture ? `a captura de ${capture.species_name ?? "uma espécie"} segura a hunt`
    : holding ? `a hunt manual segura até ${dateTime(holding.until)}`
    : "trocando: espera uma folga no combate";
  const stale = Date.now() - new Date(plan.at).getTime() > 30 * 60_000;
  const options = (plan.options as unknown as OutlandPick[]) ?? [];
  const maxKph = Math.max(0, ...options.slice(0, 5).map((o) => o.kills_per_hour));
  return (
    <section className="card stack">
      <div className="spread">
        <div className="with-hint"><h2 style={{ margin: 0 }}>Plano da Outland</h2><Hint>
          Os drops raros (fragmentos de Key, Shiny Stone e Bicycle, Boss Token) e o tier são os mesmos em toda a Outland, então
          a hunt boa é a de mais abates por hora para o pokémon ativo. Gemas/h = abates/h × chance × multiplicador do tier
          (× o Loot Boost enquanto ele vale) ×
          mediana das vendas reais × 0,85. O tier sobe sozinho (plugin Tier da Outland).
        </Hint></div>
        <span className={`small ${stale ? "warn-text" : "muted"}`}>plano {ago(plan.at)}{plan.active_level ? ` · ativo nível ${plan.active_level}` : ""}</span>
      </div>
      <p className="small" style={{ margin: 0 }}>
        <span className={`badge ${acting ? "ready" : ""}`}>{acting ? "Agindo" : "Em ensaio"}</span>{" "}
        Agora em {here ?? "—"} · alvo{" "}
        {target ? `${target.name ?? target.slug} (~${num(target.kills_per_hour)} abates/h)` : "nenhum"}
        {why && <span className="warn-text"> · {why}</span>}
        {(plan.degraded?.length ?? 0) > 0 && <span className="error"> · {plan.degraded?.join(", ")}</span>}
      </p>
      <p className="small muted" style={{ margin: 0 }}>
        Outland {plan.outland_tier ?? 1} (×{two.format(plan.tier_mult ?? 1)}) · ~{two.format(target?.gems_per_hour ?? 0)} gemas/h · ~
        {num(plan.month_gems_24h ?? 0)} gemas por mês a 24 h
        {plan.loot_mult && plan.loot_mult > 1 ? ` (com o Loot Boost ×${two.format(plan.loot_mult)}, enquanto durar)` : ""}
      </p>
      <BonusTags tags={plan.bonuses} />
      <div className="table-scroll">
        <table>
          <thead><tr><th>Hunt</th><th>Abates/h</th><th>Drops/dia</th><th>Gemas/h</th></tr></thead>
          <tbody>
            {options.slice(0, 5).map((o) => (
              <tr key={o.slug}>
                <td>{o.name ?? o.slug}</td>
                <td title={KPH_SOURCE[o.kph_source]}>
                  <Bar value={o.kills_per_hour} max={maxKph} tone="link" label={<strong>{num(o.kills_per_hour)}</strong>} />
                </td>
                <td>{two.format(o.drops_per_day)}</td>
                <td>{two.format(o.gems_per_hour)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

/** Plano até o marco (camada 2 do simulador): fases, evoluções e previsão de chegada. */
function ProgressPlan({ progress }: { progress: ProgressPlanData }) {
  return (
    <div className="stack">
      <div className="spread">
        <div className="with-hint"><h3 style={{ margin: 0 }}>Até o nível {progress.goal}</h3><Hint>
          Simulação nível a nível: a melhor hunt que se paga em ouro (abates − poções), com os bônus de XP até expirarem e as
          evoluções. Sem a pedra, conta o tempo esperado numa hunt que a dropa. Não conta idas ao Centro.
        </Hint></div>
        <span className="muted small">plano {ago(progress.at)}</span>
      </div>
      <p className="small" style={{ margin: 0 }}>
        {progress.stuck_at != null ? (
          <span className="error">Travado no nível {progress.stuck_at}: nenhuma hunt se paga em ouro com o time atual.</span>
        ) : (
          <>
            <strong>~{hours1(progress.hours)} h</strong> de farm
            {progress.eta ? ` · previsão ${dateTime(progress.eta)}` : ""}
            {progress.evolutions.length > 0 &&
              ` · evolui ${progress.evolutions
                .map((e) => `${e.to_name ?? e.to} no ${e.level}${e.farm_hours ? ` (~${hours1(e.farm_hours)} h buscando ${e.stone})` : ""}`)
                .join(", ")}`}
          </>
        )}
      </p>
      {progress.stuck_at == null && progress.phases.length > 0 && <PhaseStrip progress={progress} />}
      <details className="more">
      <summary>Ver as fases</summary>
      <div className="table-scroll">
        <table>
          <thead>
            <tr><th>Níveis</th><th>Hunt</th><th>Ativo</th><th>Horas</th><th>XP/h</th><th>Poções/h</th><th>Ouro/h</th></tr>
          </thead>
          <tbody>
            {progress.phases.map((p) => (
              <tr key={`${p.from_level}-${p.hunt}-${p.stone ?? ""}`}>
                <td>{p.from_level}–{p.to_level}</td>
                <td>{p.hunt}{p.stone ? <span className="muted"> · busca {p.stone}</span> : null}</td>
                <td>{p.species ?? p.species_id}</td>
                <td>{hours1(p.hours)}</td>
                <td>{num(p.xp_per_hour, { compact: true })}</td>
                <td>{num(p.potions_per_hour)}</td>
                <td>{num(p.net_gold_per_hour, { compact: true })}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      </details>
    </div>
  );
}

/** As fases até o marco numa faixa: a largura é o tempo de cada uma. */
function PhaseStrip({ progress }: { progress: ProgressPlanData }) {
  const total = progress.phases.reduce((t, p) => t + p.hours, 0) || 1;
  const first = progress.phases[0];
  return (
    <div className="stack" style={{ gap: ".3rem" }}>
      <div className="phases" role="img" aria-label={`${progress.phases.length} fases até o nível ${progress.goal}`}>
        {progress.phases.map((p) => (
          <span key={`${p.from_level}-${p.hunt}-${p.stone ?? ""}`} style={{ flexGrow: (p.hours / total) * 100, flexBasis: 0 }}
            title={`${p.from_level}–${p.to_level}: ${p.hunt}, ${hours1(p.hours)} h`}>
            {p.hours / total > 0.12 ? p.hunt : ""}
          </span>
        ))}
      </div>
      <div className="phases-legend"><span>nível {first?.from_level}</span><span>{progress.goal}</span></div>
    </div>
  );
}
