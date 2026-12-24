"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";
import { ErrorBox, Note, PageTitle, Spinner } from "@/components/ui";
import { api, errorText, type FieldError, type Spec, useApi } from "@/lib/api";
import { LANGUAGE } from "@/lib/labels";

type Plan = { concept: { title: string; hook: string; idea: string }; deliverables: Spec[] };

export default function PlanForm() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const { data, error } = useApi<Plan>(`/jobs/${id}/plan`);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [errors, setErrors] = useState<FieldError[]>([]);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [seen, setSeen] = useState<Plan | null>(null);
  if (data && data !== seen) {
    setSeen(data);
    setPlan(data);
  }

  if (error) return <ErrorBox>{error}</ErrorBox>;
  if (!plan) return <Spinner />;

  const update = (i: number, patch: Partial<Spec>) =>
    setPlan({ ...plan, deliverables: plan.deliverables.map((d, j) => (j === i ? { ...d, ...patch } : d)) });

  async function submit() {
    if (!plan) return;
    setBusy(true);
    setErrors([]);
    setProblem(null);
    try {
      await api(`/jobs/${id}/plan`, { method: "POST", json: plan });
      router.push(`/jobs/${id}`);
    } catch (e) {
      const fe = e instanceof Error && "fieldErrors" in e ? (e as { fieldErrors: FieldError[] }).fieldErrors : [];
      if (fe.length) setErrors(fe);
      else setProblem(errorText(e));
      setBusy(false);
    }
  }

  return (
    <>
      <PageTitle title="পোস্টের লেখা নিজে দিন" sub={<>মডেলের বদলে আপনার লেখা ব্যবহার হবে। ছবি, ডিজাইন আর QC হারনেস করবে। <Link className="text-brand" href={`/jobs/${id}`}>← কাজে ফিরুন</Link></>} />
      <div className="space-y-6">
        {plan.deliverables.map((d, i) => (
          <div key={d.id} className="card space-y-3">
            <h2 className="font-bold">{d.id} <span className="text-sm font-normal text-muted">· {LANGUAGE[d.language]} · {d.platforms.join(", ")} · {d.size}</span></h2>
            <div className="grid gap-3 sm:grid-cols-2">
              <div><label className="label">হেডলাইন (সর্বোচ্চ ৬০ অক্ষর)</label>
                <input className="input" value={d.headline} onChange={(e) => update(i, { headline: e.target.value })} /></div>
              <div><label className="label">CTA (সর্বোচ্চ ৪০)</label>
                <input className="input" value={d.cta} onChange={(e) => update(i, { cta: e.target.value })} /></div>
            </div>
            <div><label className="label">সাবলাইন (সর্বোচ্চ ১১০)</label>
              <input className="input" value={d.subline} onChange={(e) => update(i, { subline: e.target.value })} /></div>
            <div><label className="label">ক্যাপশন</label>
              <textarea className="input min-h-24" value={d.caption} onChange={(e) => update(i, { caption: e.target.value })} /></div>
            <div><label className="label">হ্যাশট্যাগ</label>
              <input className="input" value={d.hashtags.join(" ")} onChange={(e) => update(i, { hashtags: e.target.value.split(/\s+/).filter(Boolean) })} /></div>
            <div className="grid gap-3 sm:grid-cols-[200px_1fr]">
              <div><label className="label">ছবির উৎস</label>
                <select className="input" value={d.visual_source} onChange={(e) => update(i, { visual_source: e.target.value as Spec["visual_source"] })}>
                  <option value="template_only">শুধু টেমপ্লেট</option>
                  <option value="ai_scene">AI ছবি</option>
                </select></div>
              {d.visual_source === "ai_scene" && (
                <div><label className="label">ছবির বর্ণনা (English, শেষে &quot;no text&quot;)</label>
                  <input className="input" value={d.image_prompt}
                    placeholder="students walking on a sunny campus, photographic, no text, no letters, no logos"
                    onChange={(e) => update(i, { image_prompt: e.target.value })} /></div>
              )}
            </div>
          </div>
        ))}
        {errors.length > 0 && (
          <Note kind="warn"><ul className="space-y-1 text-sm">{errors.map((e, i) => <li key={i}>{e.message}</li>)}</ul></Note>
        )}
        <ErrorBox>{problem}</ErrorBox>
        <button className="btn btn-primary" onClick={submit} disabled={busy}>{busy ? "জমা হচ্ছে…" : "জমা দিন ও তৈরি শুরু করুন"}</button>
      </div>
    </>
  );
}
