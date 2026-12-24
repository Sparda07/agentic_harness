"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import DeliverableCard from "@/components/DeliverableCard";
import { Badge, Empty, ErrorBox, Note, PageTitle, Spinner } from "@/components/ui";
import { API, api, errorText, fileUrl, type Job, type Task, useApi, when } from "@/lib/api";
import { EVENT, JOB_STATUS, LANGUAGE, TASK_STATUS, TASK_TYPE } from "@/lib/labels";

const EVENT_TYPES = Object.keys(EVENT);
type LiveEvent = { id: number; type: string; data: Record<string, unknown> };

function eventLine(e: LiveEvent): string {
  const d = e.data;
  const parts = [EVENT[e.type] ?? e.type];
  if (typeof d.type === "string") parts.push(TASK_TYPE[d.type] ?? d.type);
  if (typeof d.step === "string") parts.push(d.step === "background" ? `ছবি: ${d.provider ?? ""}` : `ডিজাইন ${d.size ?? ""}`);
  if (typeof d.note === "string" && d.note) parts.push(d.note);
  if (typeof d.reason === "string") parts.push(d.reason);
  if (typeof d.error === "string") parts.push(d.error);
  if (typeof d.status === "string") parts.push(JOB_STATUS[d.status] ?? d.status);
  return parts.join(" · ");
}

function Steps({ tasks }: { tasks: Task[] }) {
  const plan = tasks.filter((t) => !t.deliverable_id);
  return (
    <ol className="space-y-1.5 text-sm">
      {plan.map((t) => (
        <li key={t.id} className="flex items-center justify-between gap-3">
          <span>{TASK_TYPE[t.type] ?? t.type}</span>
          <span className="flex items-center gap-2">
            {t.attempts > 1 && <span className="text-xs text-muted">চেষ্টা {t.attempts}</span>}
            <Badge status={t.status} label={TASK_STATUS[t.status] ?? t.status} />
          </span>
        </li>
      ))}
    </ol>
  );
}

export default function JobView() {
  const { id } = useParams<{ id: string }>();
  const { data: job, error, reload } = useApi<Job>(`/jobs/${id}`);
  const [log, setLog] = useState<LiveEvent[]>([]);
  const [waitFix, setWaitFix] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    const es = new EventSource(`${API}/jobs/${id}/events`);
    const onEvent = (ev: MessageEvent) => {
      const e: LiveEvent = { id: Number(ev.lastEventId), type: ev.type, data: JSON.parse(ev.data || "{}") };
      setLog((old) => (old.some((o) => o.id === e.id) ? old : [...old.slice(-59), e]));
      if (e.type === "task_waiting") setWaitFix(typeof e.data.fix_command === "string" ? e.data.fix_command : null);
      if (e.type === "task_succeeded" || e.type === "task_started") setWaitFix(null);
      if (timer.current) clearTimeout(timer.current);
      timer.current = setTimeout(reload, 250);
    };
    EVENT_TYPES.forEach((t) => es.addEventListener(t, onEvent));
    return () => {
      es.close();
      if (timer.current) clearTimeout(timer.current);
    };
  }, [id, reload]);

  async function cancel() {
    setActionError(null);
    try {
      await api(`/jobs/${id}/cancel`, { method: "POST" });
      reload();
    } catch (e) {
      setActionError(errorText(e));
    }
  }

  if (error) return <ErrorBox>{error}</ErrorBox>;
  if (!job) return <Spinner />;
  const running = ["running", "queued", "cancelling"].includes(job.status);
  const needsPlan = job.needs === "plan_form" || (job.status === "failed" && job.deliverables.length === 0);
  return (
    <>
      <PageTitle title={job.brief.product}
        sub={<>{job.brief.brand_id.toUpperCase()} · {LANGUAGE[job.brief.language]} · {job.brief.platforms.join(", ")} · শুরু {when(job.created_at)} · <span className="mono">{job.id}</span></>}
        right={
          <div className="flex flex-wrap items-center gap-2">
            <Badge status={job.status} label={JOB_STATUS[job.status] ?? job.status} />
            {running && <button className="btn btn-danger" onClick={cancel}>বাতিল করুন</button>}
            {job.deliverables.some((d) => d.assets.length) && <a className="btn btn-ghost" href={fileUrl(`/jobs/${id}/download`)}>ZIP ডাউনলোড</a>}
            <Link className="btn btn-ghost" href={`/manage?trace=${id}`}>Trace</Link>
          </div>
        } />
      <div className="space-y-3">
        <ErrorBox>{actionError}</ErrorBox>
        {job.needs && job.needs !== "plan_form" && (
          <Note kind="warn">
            অপেক্ষা করছে: {job.needs}
            {waitFix && <> — সমাধান: <span className="mono rounded bg-white px-1.5 py-0.5">{waitFix}</span></>}
            <div className="mt-1 text-xs">ঠিক হলে কাজটি নিজে থেকেই আবার চলবে (প্রতি ৩০ সেকেন্ডে চেষ্টা করে)।</div>
          </Note>
        )}
        {needsPlan && (
          <Note kind="warn">
            মডেল ঠিকমতো লেখা দিতে পারেনি। নিজে লিখে দিন, বাকিটা (ছবি, ডিজাইন, QC) হারনেস করবে।{" "}
            <Link href={`/jobs/${id}/plan`} className="font-semibold underline">লেখার ফর্ম খুলুন →</Link>
          </Note>
        )}
      </div>
      <div className="mt-6 grid gap-6 lg:grid-cols-[1fr_300px]">
        <div className="space-y-6">
          {job.deliverables.length === 0 && (
            <Empty>{running ? "পরিকল্পনা লেখা হচ্ছে… স্থানীয় মডেল কয়েক মিনিট নিতে পারে।" : "কোনো পোস্ট তৈরি হয়নি।"}</Empty>
          )}
          {job.deliverables.map((d) => (
            <DeliverableCard key={d.id} summary={d} tasks={job.tasks.filter((t) => t.deliverable_id === d.id)} onChange={reload} />
          ))}
        </div>
        <aside className="space-y-4">
          <div className="card">
            <h2 className="mb-3 font-bold">পরিকল্পনা</h2>
            <Steps tasks={job.tasks} />
            {!needsPlan && job.deliverables.length > 0 && (
              <Link href={`/jobs/${id}/plan`} className="mt-3 block text-xs font-semibold text-brand">সব লেখা নিজে বদলান →</Link>
            )}
          </div>
          <div className="card">
            <h2 className="mb-3 font-bold">লাইভ আপডেট</h2>
            {log.length === 0 ? <p className="text-xs text-muted">আপডেটের অপেক্ষায়…</p> : (
              <ul className="max-h-96 space-y-1.5 overflow-auto text-xs">
                {[...log].reverse().map((e) => (
                  <li key={e.id} className={e.type.includes("failed") ? "text-red-700" : "text-muted"}>{eventLine(e)}</li>
                ))}
              </ul>
            )}
          </div>
        </aside>
      </div>
    </>
  );
}
