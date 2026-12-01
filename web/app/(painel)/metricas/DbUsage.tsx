"use client";

import type { SupabaseClient } from "@supabase/supabase-js";
import { LdBlock } from "@/components/Loading";
import { Bar, ErrorNote } from "@/components/Page";
import { ago, num } from "@/lib/format";
import { usePanel } from "@/lib/query/hooks";

/** O que db_usage() devolve (supabase/migrations/20261201160000_uso_do_banco.sql). */
type DbUsage = {
  db_bytes: number;
  limit_bytes: number;
  measured_at: string;
  tables: { name: string; bytes: number }[];
  event_types_24h: { type: string; rows: number }[];
  events_24h: number;
};

// a partir daqui o card fica amarelo e depois vermelho (o plano grátis para nos 500 MB)
const WARN = 0.7;
const CRITICAL = 0.85;

const mb = (bytes: number) => `${num(Math.round(bytes / (1024 * 1024)))} MB`;

async function loadDbUsage(sb: SupabaseClient): Promise<{ usage: DbUsage | null; err: string | null }> {
  const { data, error } = await sb.rpc("db_usage");
  return { usage: (data ?? null) as DbUsage | null, err: error?.message ?? null };
}

/** Card "Banco": tamanho atual do Supabase contra o limite, as maiores tabelas e o que mais grava. */
export function DbUsageCard() {
  const { data } = usePanel(["db-usage"], loadDbUsage, { staleTime: 5 * 60_000 });
  if (!data) return <LdBlock h={160} />;
  if (!data.usage) return <ErrorNote message={data.err ?? "Sem dados do banco"} />;
  const u = data.usage;
  const share = u.db_bytes / u.limit_bytes;
  const tone = share >= CRITICAL ? "critical" : share >= WARN ? "gold" : "good";
  const maxTable = Math.max(...u.tables.map((t) => t.bytes), 1);
  const maxType = Math.max(...u.event_types_24h.map((t) => t.rows), 1);
  return (
    <section className="panel db-usage">
      <div className="panel-head">
        <h2>Banco</h2>
        <span className="panel-meta">
          {mb(u.db_bytes)} de {mb(u.limit_bytes)} · {num(Math.round(share * 100))}% · medido {ago(u.measured_at)}
        </span>
      </div>
      <div className="panel-body stack">
        <div className="db-usage-total">
          <Bar value={u.db_bytes} max={u.limit_bytes} tone={tone} />
          {share >= WARN && (
            <p className="small">
              Perto do limite do plano grátis: veja o maior tipo de evento abaixo e a retenção em
              docs/design/retencao-eventos.md.
            </p>
          )}
        </div>
        <div className="db-usage-grid">
          <table>
            <thead><tr><th>Maiores tabelas</th><th className="r">Tamanho</th></tr></thead>
            <tbody>
              {u.tables.map((t) => (
                <tr key={t.name}>
                  <td><Bar value={t.bytes} max={maxTable} label={t.name} /></td>
                  <td className="r">{mb(t.bytes)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <table>
            <thead>
              <tr><th>Eventos nas últimas 24 h</th><th className="r">{num(u.events_24h)}</th></tr>
            </thead>
            <tbody>
              {u.event_types_24h.map((t) => (
                <tr key={t.type}>
                  <td><Bar value={t.rows} max={maxType} tone="link" label={t.type} /></td>
                  <td className="r">{num(t.rows)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}
