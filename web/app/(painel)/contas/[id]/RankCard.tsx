import { Stat } from "@/components/Page";
import { ago, num } from "@/lib/format";
import { BALL_NAMES } from "@/lib/sprites";
import type { QueueItem, RankSummary } from "@/lib/rank";
import { bandOf, nextMilestone } from "@/lib/topcatch";

const REASON: Record<string, string> = {
  start: "subida",
  week: "lista da semana",
  captured: "captura do alvo",
  captured_other: "captura de outra da fila",
  level_up: "subiu de nível",
  timeout: "tempo esgotado no alvo",
  week_rollover: "virada da semana",
  ball_changed: "troca de bola",
  switch_failed: "troca de hunt falhou",
  switch_cap: "teto de trocas por hora",
  sem_catalogo: "sem catálogo",
};

const minutes = (q: QueueItem | null) => (q ? `${num(q.hours * 60)} min` : "—");
const label = (q: QueueItem) => q.name ?? q.slug;

/**
 * Card "Top Catch da semana" (docs/design/fase-3b-metricas-e-card.md e, para o F1,
 * docs/design/top-catch-e-melhor-ativo.md). Espécies, marco e hunts faltando saem sempre; posição e fila só
 * com o plugin rank ligado.
 */
export function RankCard({ rank }: { rank: RankSummary }) {
  const { plan, position, mode, rules } = rank;
  const names = new Map((plan?.queue ?? []).map((q) => [q.species_id, label(q)]));
  const n = rank.species ?? rank.caught.length;
  const next = nextMilestone(rules, n);
  const band = position?.inside ? bandOf(rules, position.position) : null;
  // com o restock em outro foco o plugin não age: só observa e grava o que faria
  const observing = plan && !plan.dryRun && plan.degraded.includes("restock_focus");
  const problems = (plan?.degraded ?? []).filter((d) => !(observing && d === "restock_focus"));

  return (
    <section className="card stack">
      <div className="spread">
        <h2 style={{ margin: 0 }}>Top Catch da semana</h2>
        <span className="muted small">semana de {rank.week.split("-").reverse().join("/")}</span>
      </div>
      <div className="stats">
        <Stat label="Espécies na semana" value={num(n)} />
        <Stat
          label="Próximo marco"
          value={next ? `${num(next.at)} (faltam ${num(next.at - n)})` : rules.milestones.length ? "todos feitos" : "—"}
        />
        <Stat
          label="Posição"
          value={
            !position ? "—"
              : position.inside ? `${num(position.position)}º${band?.diamonds ? ` · ${num(band.diamonds)} 💎` : ""}`
              : `fora do top 100 (faltam ${num(position.missing)})`
          }
        />
        {rank.missingHunts != null && <Stat label="Hunts com espécie nova" value={num(rank.missingHunts)} />}
        {rank.pluginOn && <Stat label="Espécies por hora ativa" value={num(rank.ratePerHour)} />}
        {rank.pluginOn && (
          <Stat
            label="Modo"
            value={plan?.dryRun ? "ensaio" : observing ? "observando" : mode?.mode === "fallback" ? "fallback (fila acabou)" : mode?.mode === "active" ? "ativo" : "—"}
          />
        )}
      </div>
      {next && next.prizes.length > 0 && (
        <p className="small" style={{ margin: 0 }}>
          <strong>No marco de {num(next.at)}:</strong> {next.prizes.join(", ")}
        </p>
      )}
      {rank.caught.length > 0 && (
        <p className="small" style={{ margin: 0 }}>
          <strong>Pontuaram:</strong> {rank.caught.map((c) => c.name ?? `#${c.speciesId}`).join(", ")}
        </p>
      )}
      {!rank.pluginOn && (
        <p className="small muted" style={{ margin: 0 }}>
          A posição e a fila de hunts por tempo até a captura vêm do plugin rank. Ligado com o restock em outro
          foco, ele só observa: pede o placar e calcula a fila, sem trocar de hunt.
        </p>
      )}
      {rank.pluginOn && (
        <>
          {plan && (
            <p className="small" style={{ margin: 0 }}>
              <strong>Agora:</strong> {plan.current ?? "—"} → alvo{" "}
              {plan.target ? `${label(plan.target)} (~${minutes(plan.target)})` : "nenhum"}
              {plan.ballId != null && ` · ${BALL_NAMES[String(plan.ballId)] ?? `bola ${plan.ballId}`}`}
              <span className="muted"> · {REASON[plan.reason] ?? plan.reason}, {ago(plan.at)}</span>
            </p>
          )}
          {plan && plan.queue.length > 0 && (
            <div className="small">
              <strong>Hunts com espécie nova, pela captura mais rápida</strong> <span className="muted">({num(plan.queueLen)} na fila)</span>
              <ol style={{ margin: ".25rem 0 0", paddingLeft: "1.25rem" }}>
                {plan.queue.slice(0, 5).map((q) => (
                  <li key={q.slug}>{label(q)} <span className="muted">· {q.slug} · ~{minutes(q)}</span></li>
                ))}
              </ol>
            </div>
          )}
          {plan && plan.skipped.length > 0 && (
            <p className="small" style={{ margin: 0 }}>
              <strong>Puladas:</strong> {plan.skipped.map((id) => names.get(id) ?? `#${id}`).join(", ")}
            </p>
          )}
          {(rank.failures.length > 0 || problems.length > 0) && (
            <div className="small">
              <strong>Problemas</strong>
              <ul style={{ margin: ".25rem 0 0", paddingLeft: "1.25rem" }}>
                {problems.map((d) => <li key={d} className="error">degradado: {d}</li>)}
                {rank.failures.map((f) => (
                  <li key={f.at}>troca para {f.slug ?? "—"} falhou ({f.reason ?? "?"}), {ago(f.at)}</li>
                ))}
              </ul>
            </div>
          )}
        </>
      )}
    </section>
  );
}
