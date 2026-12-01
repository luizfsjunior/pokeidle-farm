"use client";

import { CommandStatus } from "@/components/CommandStatus";
import { Hint } from "@/components/Page";
import { num } from "@/lib/format";
import { qualityTierChances, TYPE_PT } from "@/lib/pokemon";
import { useCommand } from "@/lib/useCommand";

/** Um pokémon da conta contra a espécie (worker/src/pokeidle_farm/model/captor.py). */
type Captor = {
  pokemon_id: number; species_id: number; name: string | null; level: number; shiny: boolean; slot: number | null;
  fight_s: number | null; kills_per_hour: number; damage_per_hour: number; hp: number;
  best_move: string | null; best_type: string | null; best_eff: number;
};
type CaptorResult = {
  species_id: number; hunt: string; hunt_name: string | null; hunt_level: number; locked: boolean;
  season: string | null; candidates: number; ranking: Captor[];
};

const sec = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 1 });
const pct = new Intl.NumberFormat("pt-BR", { style: "percent", maximumFractionDigits: 0 });

function effText(e: number): string {
  if (e === 0) return "não pega";
  if (e > 1.01) return `super efetivo ×${sec.format(e)}`;
  if (e < 0.99) return `pouco efetivo ×${sec.format(e)}`;
  return "neutro";
}

/**
 * Melhor captor (épico E3; docs/design/melhor-captor.md): qual pokémon da conta derruba essa espécie mais rápido.
 * A bola só vai no selvagem derrubado, então quem derruba mais rápido tenta mais vezes por hora. O worker simula
 * na hora (comando captor.rank), com os pokémon que o jogo mandou da conta.
 */
export function BestCaptor({ accountId, speciesId, speciesName, hunt, title = "Melhor captor", inHunt = false }: {
  accountId: string; speciesId: number; speciesName: string;
  hunt?: string; // a gaveta da hunt (épico F2) simula aquela hunt; sem ela, o worker usa a mais alta liberada
  title?: string;
  inHunt?: boolean; // na gaveta da hunt: o texto fala de abates, sem a tabela de qualidade da captura
}) {
  const { send, cmd, error, busy } = useCommand();
  const done = cmd?.status === "done" && cmd.params?.species_id === speciesId && (hunt == null || cmd.params?.hunt === hunt)
    ? (cmd.result as unknown as CaptorResult) : null;
  const tiers = qualityTierChances();
  return (
    <div className="dex-section stack" style={{ gap: ".4rem" }}>
      <div className="with-hint"><h3 style={{ margin: 0 }}>{title}</h3><Hint>
        {inHunt
          ? "Quem derruba mais rápido faz mais abates por hora, e mais XP e ouro. "
          : "A bola só vai no selvagem derrubado: quem derruba mais rápido tenta mais vezes por hora. "}
        O worker simula a hunt de {speciesName} com até 30 pokémon da conta (a equipe primeiro, depois os de nível mais
        alto) e ordena pelo tempo de luta por selvagem. Conta tipos, golpes, recargas, potência, shiny e o dia sazonal
        (com o Shield do Novato).
      </Hint></div>
      <div>
        <button type="button" className="small" disabled={busy || !accountId}
          onClick={() => void send(accountId, "captor.rank", hunt ? { species_id: speciesId, hunt } : { species_id: speciesId })}>
          {done ? "Calcular de novo" : "Calcular"}
        </button>
      </div>
      {(!done || busy) && <CommandStatus cmd={cmd} error={error} />}
      {done && (
        <>
          <p className="small muted" style={{ margin: 0 }}>
            Em {done.hunt_name ?? done.hunt} (nv {num(done.hunt_level)}){done.locked ? ", ainda trancada para a conta" : ""}
            {done.season ? ` · dia de ${TYPE_PT[done.season] ?? done.season}` : ""} · {num(done.candidates)} pokémon da conta
          </p>
          {done.ranking.length === 0 ? (
            <p className="small muted" style={{ margin: 0 }}>Nenhum pokémon da conta com ficha completa para simular.</p>
          ) : (
            <div className="table-scroll">
              <table className="moves">
                <thead><tr><th scope="col">Pokémon</th><th scope="col">Luta</th><th scope="col">Abates/h</th><th scope="col">Melhor golpe</th></tr></thead>
                <tbody>
                  {done.ranking.slice(0, 5).map((r, i) => (
                    <tr key={`${r.pokemon_id}-${i}`}>
                      <td>
                        {i === 0 && <span aria-label="o melhor">★ </span>}
                        {r.name ?? `#${r.species_id}`}{r.shiny ? " ✨" : ""} <span className="muted num">nv {num(r.level)}</span>
                        {r.slot != null && <span className="muted"> · equipe</span>}
                      </td>
                      <td className="num" title="Tempo médio de luta por selvagem, sem a caminhada">
                        {r.fight_s == null ? "não derruba" : `${sec.format(r.fight_s)} s`}
                      </td>
                      <td className="num" title={`Perde ~${num(r.damage_per_hour, { compact: true })} de HP por hora (HP ${num(r.hp)})`}>
                        {num(r.kills_per_hour)}
                      </td>
                      <td className="small">
                        {r.best_move ?? "—"}
                        {r.best_type && <span className="muted"> · {effText(r.best_eff)}</span>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
      {!inHunt && <details className="more">
        <summary>Chance de cada faixa de qualidade</summary>
        <table className="moves">
          <thead><tr><th scope="col">Qualidade</th><th scope="col">Chance</th><th scope="col">Capturas para sair uma</th></tr></thead>
          <tbody>
            {tiers.map((c, i) => (
              <tr key={i}>
                <td>t{i + 1}</td>
                <td className="num">{pct.format(c)}</td>
                <td className="num">{c > 0 ? `~${num(Math.ceil(1 / c))}` : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="small muted" style={{ margin: ".3rem 0 0" }}>
          A qualidade sai no nascimento, a mesma tabela para toda espécie (BANDAS_QUALIDADE do jogo); a bola não muda a faixa.
        </p>
      </details>}
    </div>
  );
}
