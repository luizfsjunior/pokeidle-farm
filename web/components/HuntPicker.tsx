"use client";

import { useMemo, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { CommandStatus } from "@/components/CommandStatus";
import { dateTime, num } from "@/lib/format";
import { supabaseBrowser, usePanel } from "@/lib/query/hooks";
import { useCommand } from "@/lib/useCommand";

export type HuntOption = { slug: string; name: string | null; level: number };
export type HuntHold = { slug: string; until: string } | null;

/** Por quanto tempo a hunt escolhida fica travada. */
export const HOLD_HOURS: [number, string][] = [[0.5, "30 min"], [1, "1 h"], [2, "2 h"], [4, "4 h"], [8, "8 h"], [24, "24 h"]];
const SHOWN = 8;

/** Hunts favoritas da conta (tabela hunt_favorites, épico E4). */
function useFavorites(accountId: string) {
  const qc = useQueryClient();
  const key = ["hunt-favorites", accountId];
  const q = usePanel(key, async (sb) => {
    const { data, error } = await sb.from("hunt_favorites").select("slug").eq("account_id", accountId);
    if (error) throw error;
    return new Set((data ?? []).map((r: { slug: string }) => r.slug));
  }, { staleTime: 60_000 });
  const [err, setErr] = useState<string | null>(null);
  const toggle = async (slug: string) => {
    const sb = supabaseBrowser();
    const on = q.data?.has(slug) ?? false;
    setErr(null);
    // muda a tela já; volta se o banco recusar
    qc.setQueryData<Set<string>>(key, (old) => {
      const next = new Set(old ?? []);
      if (on) next.delete(slug); else next.add(slug);
      return next;
    });
    const { error } = on
      ? await sb.from("hunt_favorites").delete().eq("account_id", accountId).eq("slug", slug)
      : await sb.from("hunt_favorites").insert({ account_id: accountId, slug });
    if (error) setErr(error.message);
    void qc.invalidateQueries({ queryKey: key });
  };
  return { favs: q.data ?? new Set<string>(), toggle, err };
}

/**
 * Escolher a hunt pelo painel (comando hunt.select). A escolha fica travada pelo prazo: os plugins não trocam
 * até ele acabar (docs/design/painel-fase-3.md). Só lista as hunts até o nível do treinador (o jogo tranca o
 * resto); sem busca, mostra as mais altas, que são as que importam para XP.
 */
export function HuntPicker({ accountId, hunts, current, hold, trainerLevel, enabled }: {
  accountId: string;
  hunts: HuntOption[];
  current: string | null;
  hold: HuntHold;
  trainerLevel: number | null;
  enabled: boolean;
}) {
  const { send, cmd, error, busy } = useCommand();
  const { favs, toggle, err: favError } = useFavorites(accountId);
  const [query, setQuery] = useState("");
  const [slug, setSlug] = useState<string | null>(null);
  const [hours, setHours] = useState(2);
  const name = (s: string | null) => hunts.find((h) => h.slug === s)?.name ?? s ?? "—";
  const holding = hold && new Date(hold.until) > new Date();

  const options = useMemo(() => {
    const q = query.trim().toLowerCase();
    return hunts
      .filter((h) => trainerLevel == null || h.level <= trainerLevel)
      .filter((h) => !q || `${h.name ?? ""} ${h.slug}`.toLowerCase().includes(q) || String(h.level) === q)
      .filter((h) => q || !favs.has(h.slug)) // sem busca, as favoritas ficam na faixa de cima
      .sort((a, b) => b.level - a.level)
      .slice(0, q ? 30 : SHOWN);
  }, [hunts, query, trainerLevel, favs]);
  const favorites = useMemo(
    () => hunts.filter((h) => favs.has(h.slug)).sort((a, b) => b.level - a.level),
    [hunts, favs],
  );

  return (
    <div className="hunt-picker stack">
      {holding && (
        <p className="small" style={{ margin: 0 }}>
          Travada em <strong>{name(hold.slug)}</strong> até {dateTime(hold.until)}{" "}
          <button className="ghost small" disabled={busy} onClick={() => void send(accountId, "hunt.release")}>Soltar</button>
        </p>
      )}
      {favorites.length > 0 && (
        <div className="stack" style={{ gap: ".3rem" }}>
          <span className="small muted">Favoritas: toque no nome para ir, pelo prazo escolhido abaixo; na ★ para tirar das favoritas</span>
          <div className="chips">
            {favorites.map((h) => {
              const locked = trainerLevel != null && h.level > trainerLevel;
              const label = h.name ?? h.slug;
              return (
                <span key={h.slug} className="chip fav-chip">
                  <button type="button" className="fav-off" aria-label={`Tirar ${label} das favoritas`} title="Tirar das favoritas"
                    onClick={() => void toggle(h.slug)}>★</button>
                  <button type="button" className="fav-go" disabled={busy || !enabled || locked || h.slug === current}
                    title={locked ? `Pede nível ${num(h.level)}` : h.slug === current ? "A conta já está nela" : `Ir para ${label}`}
                    onClick={() => void send(accountId, "hunt.select", { slug: h.slug, hours })}>
                    <strong>{label}</strong> <span className="muted num">nv {num(h.level)}</span>
                  </button>
                </span>
              );
            })}
          </div>
        </div>
      )}
      <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Buscar hunt ou nível"
        aria-label="Buscar hunt" />
      <ul className="pick-list" role="listbox" aria-label="Hunts">
        {options.map((h) => (
          <li key={h.slug}>
            <button type="button" role="option" aria-selected={slug === h.slug} className={slug === h.slug ? "is-on" : undefined}
              onClick={() => setSlug(h.slug)}>
              <span>{h.name ?? h.slug}{h.slug === current && <span className="badge ready">agora</span>}</span>
              <span className="muted num">nv {num(h.level)}</span>
            </button>
            <button type="button" className={`ghost small fav-star${favs.has(h.slug) ? " is-on" : ""}`}
              aria-pressed={favs.has(h.slug)} aria-label={favs.has(h.slug) ? `Tirar ${h.name ?? h.slug} das favoritas` : `Marcar ${h.name ?? h.slug} como favorita`}
              onClick={() => void toggle(h.slug)}>{favs.has(h.slug) ? "★" : "☆"}</button>
          </li>
        ))}
        {options.length === 0 && <li className="muted small">Nenhuma hunt{trainerLevel != null ? ` até o nível ${num(trainerLevel)}` : ""}.</li>}
      </ul>
      <div className="row">
        <select value={hours} onChange={(e) => setHours(Number(e.target.value))} aria-label="Por quanto tempo">
          {HOLD_HOURS.map(([h, label]) => <option key={h} value={h}>por {label}</option>)}
        </select>
        <button className="small" disabled={busy || !slug || !enabled} onClick={() => slug && void send(accountId, "hunt.select", { slug, hours })}>
          {slug ? `Ir para ${name(slug)}` : "Escolha uma hunt"}
        </button>
      </div>
      <CommandStatus cmd={cmd} error={error ?? favError} />
      {!enabled && <p className="small muted" style={{ margin: 0 }}>A conta está desligada.</p>}
    </div>
  );
}
