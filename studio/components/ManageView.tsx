"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { Badge, Dot, ErrorBox, PageTitle, Spinner, Tabs } from "@/components/ui";
import { api, errorText, type Health, type JobRow, useApi, when } from "@/lib/api";
import { JOB_STATUS, TASK_STATUS, TASK_TYPE } from "@/lib/labels";

type Tab = "queue" | "tools" | "models" | "guardrails" | "usage" | "traces" | "prompts" | "system";
const TABS: { id: Tab; label: string }[] = [
  { id: "queue", label: "কাজ ও কিউ" }, { id: "tools", label: "Tools" }, { id: "models", label: "মডেল" },
  { id: "guardrails", label: "Guardrails" }, { id: "usage", label: "ব্যবহার (Usage)" }, { id: "traces", label: "Traces" },
  { id: "prompts", label: "Prompts" }, { id: "system", label: "সিস্টেম" },
];

function Json({ value }: { value: unknown }) {
  return <pre className="mono max-h-80 overflow-auto rounded-lg bg-slate-950 p-3 text-[11px] leading-relaxed text-slate-100">{JSON.stringify(value, null, 2)}</pre>;
}

function QueueTab() {
  const { data, reload } = useApi<{ lanes: Record<string, number>; counts: { lane: string; status: string; n: number }[];
    running: { id: string; job_id: string; type: string; lane: string; attempts: number; worker_id: string; lease_until: string }[] }>("/system/queue");
  const { data: jobs } = useApi<JobRow[]>("/jobs?limit=20");
  useEffect(() => {
    const t = setInterval(reload, 3000);
    return () => clearInterval(t);
  }, [reload]);
  if (!data) return <Spinner />;
  return (
    <div className="space-y-5">
      <div className="grid gap-3 sm:grid-cols-4">
        {Object.entries(data.lanes).map(([lane, cap]) => {
          const running = data.running.filter((r) => r.lane === lane).length;
          const waiting = data.counts.filter((c) => c.lane === lane && c.status !== "running").reduce((s, c) => s + c.n, 0);
          return (
            <div key={lane} className="card">
              <div className="text-xs uppercase text-muted">lane {lane}</div>
              <div className="mt-1 text-2xl font-bold">{running}/{cap}</div>
              <div className="text-xs text-muted">চলছে · লাইনে {waiting}</div>
            </div>
          );
        })}
      </div>
      <div className="card">
        <h3 className="mb-2 font-bold">এখন যা চলছে</h3>
        {data.running.length === 0 ? <p className="text-sm text-muted">কিছু চলছে না।</p> : (
          <ul className="space-y-1 text-sm">
            {data.running.map((r) => (
              <li key={r.id}>{TASK_TYPE[r.type] ?? r.type} · <Link className="text-brand" href={`/jobs/${r.job_id}`}>{r.job_id}</Link> · চেষ্টা {r.attempts} · <span className="mono text-xs text-muted">{r.worker_id}</span></li>
            ))}
          </ul>
        )}
      </div>
      <div className="card">
        <h3 className="mb-2 font-bold">সাম্প্রতিক কাজ</h3>
        <ul className="divide-y divide-line text-sm">
          {jobs?.map((j) => (
            <li key={j.id} className="flex items-center justify-between py-2">
              <Link className="hover:text-brand" href={`/jobs/${j.id}`}>{j.product} <span className="mono text-xs text-muted">{j.id}</span></Link>
              <Badge status={j.status} label={JOB_STATUS[j.status] ?? j.status} />
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

type ToolRow = { name: string; description: string; lane: string; enabled: boolean; permission: string; sends_out: string;
  has_handler: boolean; adapters: { name: string; enabled: boolean; permission: string }[] };

function ToolsTab() {
  const { data, reload } = useApi<ToolRow[]>("/system/tools");
  const [err, setErr] = useState<string | null>(null);
  async function toggle(name: string, enabled: boolean, adapter?: string) {
    setErr(null);
    try {
      await api(`/system/tools/${name}`, { method: "PATCH", json: { enabled, adapter } });
      reload();
    } catch (e) {
      setErr(errorText(e));
    }
  }
  if (!data) return <Spinner />;
  return (
    <div className="space-y-3">
      <ErrorBox>{err}</ErrorBox>
      {data.map((t) => (
        <div key={t.name} className="card">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <div className="font-bold">{TASK_TYPE[t.name] ?? t.name} <span className="mono text-xs text-muted">{t.name}</span></div>
              <p className="text-sm text-muted">{t.description}</p>
              <p className="mt-1 text-xs text-muted">lane {t.lane} · বাইরে যায়: {t.sends_out} · অনুমতি: {t.permission}{!t.has_handler && " · handler নেই"}</p>
            </div>
            <label className="flex items-center gap-2 text-sm font-semibold">
              <input type="checkbox" checked={t.enabled} onChange={(e) => toggle(t.name, e.target.checked)} /> চালু
            </label>
          </div>
          {t.adapters.length > 1 && (
            <div className="mt-3 flex flex-wrap gap-2">
              {t.adapters.map((a) => (
                <label key={a.name} className={`flex items-center gap-2 rounded-lg border px-3 py-1.5 text-xs ${a.permission === "disabled" ? "border-line text-muted" : "border-line"}`}>
                  <input type="checkbox" checked={a.enabled && a.permission !== "disabled"} disabled={a.permission === "disabled"}
                    onChange={(e) => toggle(t.name, e.target.checked, a.name)} />
                  {a.name}{a.permission === "disabled" && " (tools.yaml-এ বন্ধ)"}
                </label>
              ))}
            </div>
          )}
        </div>
      ))}
      <p className="text-xs text-muted">প্রতিটি পরিবর্তন সেটিং হিস্টরিতে লেখা হয় (সিস্টেম ট্যাব)। বন্ধ tool থাকলে নতুন কাজ শুরু হবে না।</p>
    </div>
  );
}

function ModelsTab() {
  const { data } = useApi<Record<string, { engine: string; model: string; options: Record<string, unknown>; ready: boolean; message: string; fix: string; digest: string }>>("/system/models");
  if (!data) return <Spinner />;
  return (
    <div className="space-y-3">
      {Object.entries(data).map(([role, m]) => (
        <div key={role} className="card">
          <div className="flex items-center gap-2 font-bold"><Dot ok={m.ready} /> {role}: {m.model} <span className="text-xs font-normal text-muted">({m.engine})</span></div>
          {!m.ready && <p className="mt-1 text-sm text-red-700">{m.message} — <span className="mono">{m.fix}</span></p>}
          {m.digest && <p className="mono mt-1 text-xs text-muted">digest {m.digest.slice(0, 12)}</p>}
          <div className="mt-2"><Json value={m.options} /></div>
        </div>
      ))}
      <p className="text-xs text-muted">মডেল বদলাতে config/models.yaml সম্পাদনা করুন। কোড কখনো সরাসরি মডেলের নাম জানে না, শুধু role।</p>
    </div>
  );
}

function GuardrailsTab() {
  const { data } = useApi<{ rules: Record<string, unknown>; events: { id: string; job_id: string; checkpoint: string; rule: string; result: string; evidence: unknown; override_reason: string | null; at: string }[] }>("/system/guardrails");
  if (!data) return <Spinner />;
  return (
    <div className="grid gap-5 lg:grid-cols-2">
      <div className="card"><h3 className="mb-2 font-bold">নিয়ম (config/guardrails.yaml)</h3><Json value={data.rules} /></div>
      <div className="card">
        <h3 className="mb-2 font-bold">সাম্প্রতিক ঘটনা (শেষ ১০০)</h3>
        {data.events.length === 0 ? <p className="text-sm text-muted">কিছু ঘটেনি।</p> : (
          <ul className="max-h-[480px] space-y-2 overflow-auto text-xs">
            {data.events.map((e) => (
              <li key={e.id} className="rounded-lg border border-line p-2">
                <div className="flex justify-between"><b>{e.checkpoint} · {e.rule}</b><Badge status={e.result === "override" ? "pending_review" : "failed"} label={e.result} /></div>
                <div className="text-muted">{when(e.at)} · <Link className="text-brand" href={`/jobs/${e.job_id}`}>{e.job_id}</Link></div>
                {e.override_reason && <div>কারণ: {e.override_reason}</div>}
                {e.evidence != null && <div className="mono mt-1 break-all text-muted">{JSON.stringify(e.evidence)}</div>}
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

function UsageTab() {
  const { data } = useApi<{ resets: string; providers: Record<string, { label: string; units_today: number; allocation: number | null; per: string | null; images_today: number; cache_hits_today: number; failures_today: number }>; planner: { calls_today: number; tokens_in: number; tokens_out: number; hosted?: { calls_today: number; tokens_in: number; tokens_out: number; units_today: number }; local?: { calls_today: number; tokens_in: number; tokens_out: number } }; speech?: { calls_today: number; units_today: number } }>("/system/usage");
  if (!data) return <Spinner />;
  return (
    <div className="space-y-3">
      {Object.entries(data.providers).map(([name, p]) => {
        const share = p.allocation ? Math.min(100, (p.units_today / p.allocation) * 100) : 0;
        return (
          <div key={name} className="card">
            <div className="flex flex-wrap justify-between gap-2"><b>{p.label}</b><span className="text-xs text-muted">আজ ছবি {p.images_today} · cache {p.cache_hits_today} · ব্যর্থ {p.failures_today}</span></div>
            {p.allocation ? (
              <>
                <div className="mt-2 h-3 overflow-hidden rounded-full bg-paper">
                  <div className={`h-full ${share >= 90 ? "bg-red-500" : share >= 70 ? "bg-amber-500" : "bg-emerald-500"}`} style={{ width: `${share}%` }} />
                </div>
                <p className="mt-1 text-xs text-muted">{p.units_today} / {p.allocation} units প্রতি {p.per === "day" ? "দিন" : p.per} · ৯০%-এ থামবে · রিসেট {data.resets}</p>
              </>
            ) : <p className="mt-1 text-xs text-muted">দৈনিক সীমা নেই (লোকাল বা টেমপ্লেট)</p>}
          </div>
        );
      })}
      <div className="card"><b>লেখার মডেল</b>
        <p className="text-sm text-muted">Cloudflare: আজ {data.planner.hosted?.calls_today ?? 0} কল · {data.planner.hosted?.units_today ?? 0} নিউরন (ছবির সাথে একই দৈনিক সীমা)</p>
        <p className="text-sm text-muted">ল্যাপটপ (Ollama): আজ {data.planner.local?.calls_today ?? data.planner.calls_today} কল · খরচ নেই</p>
        <p className="text-sm text-muted">ভয়েস (Whisper): আজ {data.speech?.calls_today ?? 0} বার · {data.speech?.units_today ?? 0} নিউরন</p>
      </div>
    </div>
  );
}

type TraceData = { tasks: { id: string; type: string; status: string; attempts: number; error: string | null; created_at: string; updated_at: string; files: string[]; deliverable_id: string | null }[];
  provider_calls: { id: string; task_id: string; provider: string; model_version: string; outcome: string; latency_ms: number; units_used: number; tokens_in: number | null; tokens_out: number | null; detail: string | null }[];
  guardrail_events: { id: string; rule: string; result: string; checkpoint: string }[] };

function TracesTab({ initial }: { initial: string }) {
  const { data: jobs } = useApi<JobRow[]>("/jobs?limit=30");
  const [jobId, setJobId] = useState(initial);
  const { data } = useApi<TraceData>(jobId ? `/jobs/${jobId}/trace` : null);
  const [file, setFile] = useState<{ name: string; body: unknown } | null>(null);
  async function open(taskId: string, name: string) {
    setFile({ name, body: await api(`/jobs/${jobId}/tasks/${taskId}/files/${name}`) });
  }
  return (
    <div className="space-y-4">
      <select className="input max-w-md" value={jobId} onChange={(e) => { setJobId(e.target.value); setFile(null); }}>
        <option value="">একটি কাজ বাছুন…</option>
        {jobs?.map((j) => <option key={j.id} value={j.id}>{j.product} · {j.id}</option>)}
      </select>
      {jobId && !data && <Spinner />}
      {data && (
        <div className="grid gap-5 lg:grid-cols-2">
          <div className="card">
            <h3 className="mb-2 font-bold">ধাপগুলো</h3>
            <ul className="space-y-2 text-sm">
              {data.tasks.map((t) => {
                const calls = data.provider_calls.filter((c) => c.task_id === t.id);
                return (
                  <li key={t.id} className="rounded-lg border border-line p-2">
                    <div className="flex justify-between gap-2"><b>{TASK_TYPE[t.type] ?? t.type}</b><Badge status={t.status} label={TASK_STATUS[t.status] ?? t.status} /></div>
                    <div className="text-xs text-muted">{t.deliverable_id ?? "plan"} · চেষ্টা {t.attempts} · {when(t.updated_at)}</div>
                    {t.error && <div className="text-xs text-red-700">{t.error}</div>}
                    {calls.map((c) => (
                      <div key={c.id} className="mono mt-1 text-[11px] text-muted">
                        {c.provider} · {c.model_version} · {c.outcome} · {c.latency_ms} ms{c.units_used ? ` · ${c.units_used} units` : ""}{c.tokens_in ? ` · ${c.tokens_in}→${c.tokens_out} tok` : ""}
                      </div>
                    ))}
                    {t.files.length > 0 && (
                      <div className="mt-1 flex flex-wrap gap-2">
                        {t.files.map((f) => <button key={f} className="text-xs font-semibold text-brand" onClick={() => open(t.id, f)}>{f}</button>)}
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
          </div>
          <div className="space-y-4">
            {file && <div className="card"><h3 className="mb-2 font-bold">{file.name}</h3><Json value={file.body} /></div>}
            <div className="card">
              <h3 className="mb-2 font-bold">Guardrail ঘটনা</h3>
              {data.guardrail_events.length === 0 ? <p className="text-sm text-muted">নেই।</p> :
                <ul className="text-xs">{data.guardrail_events.map((g) => <li key={g.id}>{g.checkpoint} · {g.rule} · {g.result}</li>)}</ul>}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function PromptsTab() {
  const { data } = useApi<{ name: string; version: string; text: string }[]>("/system/prompts");
  if (!data) return <Spinner />;
  return (
    <div className="space-y-3">
      {data.map((p) => (
        <details key={p.name} className="card">
          <summary className="cursor-pointer font-bold">{p.name} <span className="text-xs font-normal text-muted">v{p.version}</span></summary>
          <pre className="mono mt-3 max-h-96 overflow-auto whitespace-pre-wrap text-xs">{p.text}</pre>
        </details>
      ))}
      <p className="text-xs text-muted">প্রম্পট বদলাতে config/prompts-এ নতুন ভার্সনের ফাইল যোগ করুন; পুরনো কাজের trace পুরনো ভার্সন দেখাবে।</p>
    </div>
  );
}

function SystemTab() {
  const { data: h } = useApi<Health>("/system/health");
  const { data: hist } = useApi<{ id: number; key: string; value: unknown; previous: unknown; changed_by: string; changed_at: string }[]>("/system/settings/history");
  if (!h) return <Spinner />;
  const rows: [string, boolean, string][] = [
    ["Ollama", h.ollama.ok, h.ollama.ok ? "চলছে" : `${h.ollama.message} — ${h.ollama.fix}`],
    [`মডেল ${h.model.name}`, h.model.ok, h.model.ok ? "তৈরি" : `${h.model.message} — ${h.model.fix}`],
    ["Worker", h.worker.ok, h.worker.last_seen ? `শেষ দেখা ${when(h.worker.last_seen)}` : "কখনো চলেনি"],
    ["Microsoft Edge (রেন্ডার)", h.edge.ok, h.edge.ok ? "পাওয়া গেছে" : "পাওয়া যায়নি"],
    ["Cloudflare টোকেন", h.cloudflare_configured, h.cloudflare_configured ? "Windows Credential Manager-এ আছে" : "নেই: টেমপ্লেট ব্যাকগ্রাউন্ড ব্যবহার হবে"],
  ];
  return (
    <div className="grid gap-5 lg:grid-cols-2">
      <div className="card">
        <h3 className="mb-3 font-bold">অবস্থা</h3>
        <ul className="space-y-2 text-sm">
          {rows.map(([k, ok, v]) => <li key={k} className="flex gap-2"><Dot ok={ok} /><b className="w-44 shrink-0">{k}</b><span className="text-muted">{v}</span></li>)}
        </ul>
        <p className="mt-3 text-sm text-muted">RAM {h.ram_available_gb}/{h.ram_total_gb} GB খালি · ডিস্ক {h.disk_free_gb} GB খালি · API {h.listening}</p>
      </div>
      <div className="card">
        <h3 className="mb-3 font-bold">সেটিং হিস্টরি</h3>
        {!hist?.length ? <p className="text-sm text-muted">কোনো পরিবর্তন নেই।</p> : (
          <ul className="space-y-1 text-xs">
            {hist.map((s) => <li key={s.id}><span className="mono">{s.key}</span>: {JSON.stringify(s.previous)} → <b>{JSON.stringify(s.value)}</b> · {s.changed_by} · {when(s.changed_at)}</li>)}
          </ul>
        )}
      </div>
    </div>
  );
}

export default function ManageView() {
  const params = useSearchParams();
  const traceId = params.get("trace") ?? "";
  const [tab, setTab] = useState<Tab>(traceId ? "traces" : "queue");
  return (
    <>
      <PageTitle title="ম্যানেজমেন্ট কনসোল" sub="কিউ, টুল, মডেল, গার্ডরেইল, ব্যবহার আর প্রতিটি কাজের ধাপে ধাপে trace।" />
      <Tabs tabs={TABS} value={tab} onChange={setTab} />
      {tab === "queue" && <QueueTab />}
      {tab === "tools" && <ToolsTab />}
      {tab === "models" && <ModelsTab />}
      {tab === "guardrails" && <GuardrailsTab />}
      {tab === "usage" && <UsageTab />}
      {tab === "traces" && <TracesTab initial={traceId} />}
      {tab === "prompts" && <PromptsTab />}
      {tab === "system" && <SystemTab />}
    </>
  );
}
