"use client";

import { useMemo, useState } from "react";
import { Badge, ErrorBox, Note } from "@/components/ui";
import { api, type Deliverable, type DeliverableSummary, errorText, fileUrl, type Task, useApi } from "@/lib/api";
import { CHECK, DELIVERABLE_STATUS, FLAG_ACTION, LANGUAGE, PLATFORM, TASK_STATUS, TASK_TYPE } from "@/lib/labels";

const CAPTION_MAX: Record<string, number> = { facebook: 63206, instagram: 2200, linkedin: 3000 };

function CheckRow({ c }: { c: NonNullable<Deliverable["qc_report"]>["checks"][number] }) {
  const icon = c.passed === null ? "👁" : c.passed ? "✓" : c.severity === "warning" ? "!" : "✗";
  const color = c.passed === null ? "text-blue-700" : c.passed ? "text-emerald-700" : c.severity === "warning" ? "text-amber-700" : "text-red-700";
  return (
    <li className="flex gap-2 text-xs">
      <span className={`w-4 shrink-0 text-center font-bold ${color}`}>{icon}</span>
      <span>
        <span className="font-semibold">{CHECK[c.name] ?? c.name}</span>
        {c.size && <span className="text-muted"> · {c.size}</span>}
        {c.evidence && (c.passed === false || c.passed === null) && <span className="block text-muted">{c.evidence}</span>}
      </span>
    </li>
  );
}

export default function DeliverableCard({ summary, tasks, onChange }: { summary: DeliverableSummary; tasks: Task[]; onChange: () => void }) {
  const version = `${summary.status}|${summary.assets.map((a) => a.url).join(",")}|${summary.flags.length}`;
  const { data: d, reload } = useApi<Deliverable>(`/deliverables/${summary.id}?v=${encodeURIComponent(version)}`);
  const [sizeIdx, setSizeIdx] = useState(0);
  const [mode, setMode] = useState<"phone" | "full">("phone");
  const [form, setForm] = useState({ headline: "", subline: "", cta: "", caption: "", hashtags: "" });
  const [remember, setRemember] = useState(false);
  const [reason, setReason] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [warnings, setWarnings] = useState<string[]>([]);

  // Refill the form whenever a new version of the post arrives from the server.
  const [seen, setSeen] = useState<Deliverable | null>(null);
  if (d && d !== seen) {
    setSeen(d);
    setForm({ headline: d.spec.headline, subline: d.spec.subline, cta: d.spec.cta, caption: d.spec.caption,
              hashtags: d.spec.hashtags.join(" ") });
  }

  const blocking = useMemo(() => {
    if (!d) return [] as string[];
    const fromQc = (d.qc_report?.checks ?? []).filter((c) => c.severity === "blocking" && c.passed === false).map((c) => c.name);
    return Array.from(new Set([...fromQc, ...d.flags.map((f) => f.check)]));
  }, [d]);

  const live = summary.live || summary.status === "generating" || summary.status === "editing";
  const asset = summary.assets[Math.min(sizeIdx, Math.max(summary.assets.length - 1, 0))];
  const captionLimit = Math.min(...(d?.spec.platforms.length ? d.spec.platforms : [d?.spec.platform ?? "facebook"]).map((p) => CAPTION_MAX[p] ?? 2200));
  const changed = d && (form.headline !== d.spec.headline || form.subline !== d.spec.subline || form.cta !== d.spec.cta ||
    form.caption !== d.spec.caption || form.hashtags !== d.spec.hashtags.join(" "));

  async function run(label: string, fn: () => Promise<unknown>) {
    setBusy(true);
    setErr(null);
    setMsg(null);
    try {
      await fn();
      setMsg(label);
      onChange();
      reload();
    } catch (e) {
      setErr(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  const save = () => run("সেভ হয়েছে। ডিজাইন আবার তৈরি হচ্ছে (ছবি একই থাকবে)।", async () => {
    const r = await api<{ warnings: { rule: string }[] }>(`/deliverables/${summary.id}`, {
      method: "PATCH",
      json: { headline: form.headline, subline: form.subline, cta: form.cta, caption: form.caption,
              hashtags: form.hashtags.split(/\s+/).filter(Boolean), remember },
    });
    setWarnings(r.warnings.map((w) => w.rule));
  });
  const regenerate = (part: "background" | "all") => run(part === "background" ? "নতুন ছবি তৈরি হচ্ছে।" : "নতুন লেখা ও ছবি তৈরি হচ্ছে।",
    () => api(`/deliverables/${summary.id}/regenerate`, { method: "POST", json: { part } }));
  const approve = () => run("অনুমোদিত। লাইব্রেরিতে রাখা হয়েছে।",
    () => api(`/deliverables/${summary.id}/approve`, { method: "POST", json: { note, override_reason: reason } }));
  const reject = () => run("বাদ দেওয়া হয়েছে।",
    () => api(`/deliverables/${summary.id}/reject`, { method: "POST", json: { note, remember: Boolean(note.trim()) } }));

  return (
    <section className="card">
      <header className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="font-bold">{summary.post} <span className="text-sm font-normal text-muted">· {LANGUAGE[summary.language] ?? summary.language}</span></h2>
          {d && <p className="text-xs text-muted">{d.spec.platforms.map((p) => PLATFORM[p] ?? p).join(", ")} · ছবি: {String(d.background?.provider ?? "—")}{d.regen_count > 0 && ` · স্বয়ংক্রিয় নতুন ছবি ${d.regen_count} বার`}</p>}
        </div>
        <Badge status={summary.status} label={DELIVERABLE_STATUS[summary.status] ?? summary.status} />
      </header>

      {live && (
        <div className="mb-4 flex flex-wrap gap-2">
          {tasks.slice(-3).map((t) => <Badge key={t.id} status={t.status} label={`${TASK_TYPE[t.type] ?? t.type}: ${TASK_STATUS[t.status] ?? t.status}`} />)}
        </div>
      )}

      <div className="grid gap-6 md:grid-cols-[minmax(0,340px)_1fr]">
        <div>
          {asset ? (
            <>
              <div className="mb-2 flex flex-wrap gap-1">
                {summary.assets.map((a, i) => (
                  <button key={a.id} onClick={() => setSizeIdx(i)}
                    className={`rounded-md px-2 py-1 text-xs font-semibold ${i === sizeIdx ? "bg-brand text-white" : "bg-paper text-muted"}`}>
                    {a.width}×{a.height}
                  </button>
                ))}
                <button onClick={() => setMode(mode === "phone" ? "full" : "phone")} className="ml-auto rounded-md bg-paper px-2 py-1 text-xs font-semibold text-muted">
                  {mode === "phone" ? "আসল সাইজ" : "ফোন ফ্রেম"}
                </button>
              </div>
              {mode === "phone" ? (
                <div className="mx-auto w-[300px] rounded-[2.2rem] border-[10px] border-slate-900 bg-slate-900 shadow-xl">
                  <div className="overflow-hidden rounded-[1.5rem] bg-white">
                    <div className="flex items-center gap-2 px-3 py-2 text-[11px] font-semibold"><span className="h-5 w-5 rounded-full bg-brand" />{d?.spec.platform ?? ""}</div>
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img src={fileUrl(asset.url)} alt={summary.headline} className="block w-full" />
                    <p className="line-clamp-3 px-3 py-2 text-[11px] text-slate-700">{d?.spec.caption}</p>
                  </div>
                </div>
              ) : (
                <div className="max-h-[640px] overflow-auto rounded-xl border border-line">
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img src={fileUrl(asset.url)} alt={summary.headline} style={{ width: asset.width, maxWidth: "none" }} />
                </div>
              )}
              <a href={fileUrl(asset.url)} download className="mt-2 block text-center text-xs font-semibold text-brand">এই সাইজ ডাউনলোড</a>
            </>
          ) : (
            <div className="grid aspect-[4/5] place-items-center rounded-xl border border-dashed border-line text-sm text-muted">
              {live ? "তৈরি হচ্ছে…" : "ছবি নেই"}
            </div>
          )}
        </div>

        <div className="space-y-4">
          {summary.flags.length > 0 && (
            <div className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-800">
              <div className="mb-1 font-semibold">নজর দিন</div>
              <ul className="space-y-1 text-xs">
                {summary.flags.map((f, i) => (
                  <li key={i}><b>{CHECK[f.check] ?? f.check}</b>{f.size ? ` (${f.size})` : ""}: {f.evidence} → {FLAG_ACTION[f.action] ?? f.action}</li>
                ))}
              </ul>
            </div>
          )}
          {summary.fallback_notes.length > 0 && (
            <Note kind="warn"><ul className="text-xs">{summary.fallback_notes.map((n, i) => <li key={i}>{n}</li>)}</ul></Note>
          )}
          {d?.qc_report && (
            <details className="rounded-xl border border-line p-3" open={blocking.length > 0}>
              <summary className="cursor-pointer text-sm font-semibold">মান যাচাই (QC) রিপোর্ট</summary>
              <ul className="mt-2 space-y-1.5">{d.qc_report.checks.map((c, i) => <CheckRow key={i} c={c} />)}</ul>
            </details>
          )}

          {d && (
            <fieldset disabled={live || busy || summary.status === "approved"} className="space-y-3">
              {(["headline", "subline", "cta"] as const).map((k) => (
                <div key={k}>
                  <label className="label">{k === "headline" ? "হেডলাইন" : k === "subline" ? "সাবলাইন" : "CTA"}</label>
                  <input className="input" value={form[k]} onChange={(e) => setForm({ ...form, [k]: e.target.value })} />
                </div>
              ))}
              <div>
                <div className="flex items-center justify-between">
                  <label className="label">ক্যাপশন</label>
                  <span className={`text-xs ${form.caption.length > captionLimit ? "text-red-600" : "text-muted"}`}>{form.caption.length}/{captionLimit}</span>
                </div>
                <textarea className="input min-h-24" value={form.caption} onChange={(e) => setForm({ ...form, caption: e.target.value })} />
              </div>
              <div>
                <label className="label">হ্যাশট্যাগ</label>
                <input className="input" value={form.hashtags} onChange={(e) => setForm({ ...form, hashtags: e.target.value })} />
              </div>
              <div className="flex flex-wrap items-center gap-3">
                <button className="btn btn-primary" onClick={save} disabled={!changed}>সেভ ও আবার ডিজাইন</button>
                <label className="flex items-center gap-2 text-xs text-muted">
                  <input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} /> এই পরিবর্তন মনে রাখো (পরের প্ল্যানে কাজে লাগবে)
                </label>
                <button className="btn btn-ghost" onClick={() => navigator.clipboard.writeText(`${form.caption}\n\n${form.hashtags}`)}>ক্যাপশন কপি</button>
              </div>
              {warnings.length > 0 && <p className="text-xs text-amber-700">সতর্কতা: {warnings.join(", ")} (QC আবার দেখবে)</p>}
              <div className="flex flex-wrap gap-2 border-t border-line pt-3">
                <button className="btn btn-ghost" onClick={() => regenerate("background")}>নতুন ছবি</button>
                <button className="btn btn-ghost" onClick={() => regenerate("all")}>নতুন লেখা + ছবি</button>
              </div>
              {summary.status === "pending_review" && (
                <div className="space-y-2 border-t border-line pt-3">
                  {blocking.length > 0 && (
                    <div>
                      <label className="label">কেন তবুও অনুমোদন করছেন? (লাগবেই)</label>
                      <textarea className="input min-h-14" value={reason} onChange={(e) => setReason(e.target.value)}
                        placeholder="যেমন: লেখা হাতে দেখে নিয়েছি, ঠিক আছে" />
                    </div>
                  )}
                  <input className="input" value={note} onChange={(e) => setNote(e.target.value)} placeholder="নোট (ঐচ্ছিক; বাদ দিলে পরের বারের জন্য মনে রাখা হবে)" />
                  <div className="flex flex-wrap gap-2">
                    <button className="btn btn-success" onClick={approve} disabled={blocking.length > 0 && !reason.trim()}>অনুমোদন করুন</button>
                    <button className="btn btn-danger" onClick={reject}>বাদ দিন</button>
                  </div>
                  <p className="text-xs text-muted">পোস্ট করার আগে দেখে নিন: Facebook/Instagram-এর AI-generated কন্টেন্ট লেবেলের নিয়ম। পোস্ট করা আপনি নিজে করবেন।</p>
                </div>
              )}
            </fieldset>
          )}
          {msg && <p className="text-sm font-semibold text-emerald-700">{msg}</p>}
          <ErrorBox>{err}</ErrorBox>
        </div>
      </div>
    </section>
  );
}
