"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { Badge } from "@/components/ui";
import { API, api, errorText, fileUrl, type Deliverable, type DeliverableSummary, type Job, useApi } from "@/lib/api";
import { CHECK, DELIVERABLE_STATUS, JOB_STATUS } from "@/lib/labels";

const EVENTS = ["job_created", "task_started", "task_succeeded", "task_failed", "task_waiting", "deliverable_ready",
  "deliverable_regenerating", "deliverable_edited", "deliverable_approved", "deliverable_rejected", "deliverables_added",
  "job_completed"];
const BN = (n: number) => String(n).replace(/\d/g, (d) => "০১২৩৪৫৬৭৮৯"[Number(d)]);

function Post({ d, n, selected, onSelect, onChanged }: {
  d: DeliverableSummary; n: number; selected: boolean; onSelect: () => void; onChanged: () => void;
}) {
  const ready = d.status === "pending_review" || d.status === "approved";
  const { data: full, reload } = useApi<Deliverable>(ready ? `/deliverables/${d.id}` : null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [seen, setSeen] = useState(d.status + d.assets.map((a) => a.url).join());
  const key = d.status + d.assets.map((a) => a.url).join();
  if (key !== seen) {
    setSeen(key);
    reload();
  }
  // The feed size (1080x1350) when there is one; the Story file is a download, not the preview.
  const img = [...d.assets].sort((a, b) => Number(b.height / b.width <= 1.5) - Number(a.height / a.width <= 1.5)
    || b.height - a.height)[0];
  const tags = [d.design_name, d.slides ? `স্লাইড ${BN(d.slide)}/${BN(d.slides)}` : "", d.story ? "স্টোরিসহ" : "",
    d.variant_of ? "বিকল্প" : ""].filter(Boolean);
  const blocking = (full?.qc_report?.checks ?? []).filter((c) => c.severity === "blocking" && c.passed === false);

  async function act(path: string, body: unknown = {}) {
    setBusy(true);
    setError(null);
    onSelect();
    try {
      await api(path, { method: "POST", json: body });
      onChanged();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  async function copy() {
    const s = full?.spec;
    if (!s) return;
    await navigator.clipboard.writeText([s.caption, (s.hashtags ?? []).join(" ")].filter(Boolean).join("\n\n"));
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  }

  return (
    <div onClick={onSelect}
      className={`cursor-pointer overflow-hidden rounded-2xl border bg-white transition ${selected ? "border-brand ring-2 ring-brand/30" : "border-line hover:border-slate-300"}`}>
      <div className="relative aspect-[4/5] bg-paper">
        {img ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={fileUrl(img.url)} alt={d.headline} className="h-full w-full object-cover" />
        ) : (
          <div className="flex h-full items-center justify-center text-sm text-muted">
            <span className="mr-2 h-4 w-4 animate-spin rounded-full border-2 border-brand border-t-transparent" />
            {DELIVERABLE_STATUS[d.status] ?? d.status}
          </div>
        )}
        <span className="absolute bottom-2 right-2 grid h-7 w-7 place-items-center rounded-full bg-black/70 text-sm font-bold text-white">{BN(n)}</span>
        {d.live && img && <span className="absolute inset-0 grid place-items-center bg-white/50 text-sm font-semibold text-brand">আবার তৈরি হচ্ছে…</span>}
      </div>
      <div className="space-y-2 p-3">
        <div className="flex items-start justify-between gap-2">
          <p className="text-sm font-semibold leading-snug">{d.headline || "…"}</p>
          <Badge status={d.status} label={DELIVERABLE_STATUS[d.status] ?? d.status} />
        </div>
        {tags.length > 0 && (
          <div className="flex flex-wrap gap-1">
            {tags.map((t) => <span key={t} className="rounded-full bg-paper px-2 py-0.5 text-[11px] font-medium text-muted">{t}</span>)}
          </div>
        )}
        {blocking.length > 0 && (
          <p className="text-xs text-red-700">সমস্যা: {blocking.map((c) => CHECK[c.name] ?? c.name).join(", ")}</p>
        )}
        {full?.spec?.caption && (
          <p className="line-clamp-3 whitespace-pre-line text-xs text-muted">{full.spec.caption}</p>
        )}
        {error && <p className="text-xs text-red-700">{error}</p>}
        <div className="flex flex-wrap gap-1.5" onClick={(e) => e.stopPropagation()}>
          {d.status === "pending_review" && (
            <>
              <button className="btn btn-success !px-3 !py-1 text-xs" disabled={busy || blocking.length > 0}
                onClick={() => act(`/deliverables/${d.id}/approve`)}>সেভ</button>
              <button className="btn btn-ghost !px-3 !py-1 text-xs" disabled={busy}
                onClick={() => act(`/deliverables/${d.id}/regenerate`, { part: "background" })}>নতুন ছবি</button>
              <button className="btn btn-ghost !px-3 !py-1 text-xs" disabled={busy}
                onClick={() => act(`/deliverables/${d.id}/reject`)}>বাদ</button>
            </>
          )}
          {full?.spec?.caption && (
            <button className="btn btn-ghost !px-3 !py-1 text-xs" onClick={copy}>{copied ? "কপি হয়েছে ✓" : "ক্যাপশন কপি"}</button>
          )}
          {d.status === "approved" && <span className="text-xs font-semibold text-emerald-700">লাইব্রেরিতে আছে ✓</span>}
        </div>
      </div>
    </div>
  );
}

export default function JobCard({ jobId, live, focusId, onFocus }: {
  jobId: string; live: boolean; focusId?: string | null; onFocus: (deliverableId: string | null) => void;
}) {
  const { data: job, error, reload } = useApi<Job>(`/jobs/${jobId}`);
  const [waiting, setWaiting] = useState<string | null>(null);
  const [now, setNow] = useState(0);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const running = !!job && ["queued", "running", "cancelling"].includes(job.status);
  const anyLive = !!job && job.deliverables.some((d) => d.live);

  useEffect(() => {
    if (!live) return;
    const es = new EventSource(`${API}/jobs/${jobId}/events`);
    const onEvent = (ev: MessageEvent) => {
      const data = JSON.parse(ev.data || "{}");
      if (ev.type === "task_waiting") setWaiting(typeof data.reason === "string" ? data.reason : "অপেক্ষা করছে");
      if (ev.type === "task_started" || ev.type === "task_succeeded") setWaiting(null);
      if (timer.current) clearTimeout(timer.current);
      timer.current = setTimeout(reload, 200);
    };
    EVENTS.forEach((t) => es.addEventListener(t, onEvent));
    return () => {
      es.close();
      if (timer.current) clearTimeout(timer.current);
    };
  }, [jobId, live, reload]);

  useEffect(() => {
    if (!live || !(running || anyLive)) return;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [live, running, anyLive]);

  if (error) return <p className="text-sm text-red-700">{error}</p>;
  if (!job) return <p className="text-sm text-muted">লোড হচ্ছে…</p>;
  const seconds = now ? Math.max(0, Math.round((now - new Date(job.created_at).getTime()) / 1000)) : 0;
  const posts = job.deliverables;
  const step = job.tasks.find((t) => t.status === "running" && !t.deliverable_id)?.type;

  return (
    <div className="mt-2 space-y-3">
      <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
        <Badge status={job.status} label={JOB_STATUS[job.status] ?? job.status} />
        {running && posts.length === 0 && <span>{step === "plan.concepts" ? "আইডিয়া ভাবছি…" : "লেখা তৈরি হচ্ছে…"}</span>}
        {running && seconds > 0 && <span>{BN(seconds)} সেকেন্ড</span>}
        {waiting && <span className="text-amber-700">{waiting}</span>}
        {job.needs && <span className="text-amber-700">{job.needs}</span>}
        <span className="ml-auto flex gap-3">
          {posts.some((d) => d.status === "approved") && (
            <a className="font-semibold text-brand" href={fileUrl(`/jobs/${job.id}/download`)}>ZIP ডাউনলোড</a>
          )}
          <Link className="font-semibold text-brand" href={`/jobs/${job.id}`}>বিস্তারিত →</Link>
        </span>
      </div>
      {posts.length > 0 && (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {posts.map((d, i) => (
            <Post key={d.id} d={d} n={i + 1} selected={focusId === d.id}
              onSelect={() => onFocus(d.id)} onChanged={reload} />
          ))}
        </div>
      )}
    </div>
  );
}
