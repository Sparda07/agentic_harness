"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { type FormEvent, type ReactNode, useRef, useState } from "react";
import { ErrorBox, Note, PageTitle } from "@/components/ui";
import { api, ApiError, errorText, type FieldError, useApi } from "@/lib/api";
import { FIELD, LANGUAGE, OBJECTIVE, PLATFORM } from "@/lib/labels";

type BrandRow = { id: string; brand_name: string; company_name?: string };

const START = {
  brand_id: "su", product: "", objective: "leads", audience: "", platforms: ["facebook", "instagram"], language: "bn",
  tone: "", message: "", cta: "", locked_text: "", visual_source: "ai_scene", post_count: 1,
};

function Field({ name, errors, children, hint }: { name: string; errors: FieldError[]; children: ReactNode; hint?: string }) {
  const mine = errors.filter((e) => e.field === name || e.field.startsWith(`${name}.`));
  return (
    <div>
      <label className="label">{FIELD[name] ?? name}</label>
      {children}
      {hint && <p className="hint">{hint}</p>}
      {mine.map((e, i) => <p key={i} className="field-error">{e.message}</p>)}
    </div>
  );
}

export default function BriefForm() {
  const router = useRouter();
  const { data: brands } = useApi<BrandRow[]>("/brands");
  const [f, setF] = useState(START);
  const [errors, setErrors] = useState<FieldError[]>([]);
  const [problem, setProblem] = useState<string | null>(null);
  const [duplicate, setDuplicate] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const keyRef = useRef<string | null>(null);
  const campaignRef = useRef<string | null>(null);

  const set = <K extends keyof typeof START>(k: K, v: (typeof START)[K]) => {
    setF((old) => ({ ...old, [k]: v }));
    campaignRef.current = null;
    keyRef.current = null;
  };

  async function submit(e: FormEvent | null, force = false) {
    e?.preventDefault();
    if (busy && !force) return;
    setBusy(true);
    setErrors([]);
    setProblem(null);
    setDuplicate(null);
    // One key per brief: a double click or a retry returns the same job.
    keyRef.current ??= crypto.randomUUID();
    try {
      if (!campaignRef.current) {
        const body = {
          ...f, tone: f.tone.trim() || null, post_count: Number(f.post_count),
          locked_text: f.locked_text.split("\n").map((s) => s.trim()).filter(Boolean),
        };
        const c = await api<{ campaign_id: string }>("/campaigns", { method: "POST", json: body });
        campaignRef.current = c.campaign_id;
      }
      const j = await api<{ job_id: string }>(`/campaigns/${campaignRef.current}/jobs${force ? "?force=true" : ""}`,
        { method: "POST", headers: { "Idempotency-Key": force ? crypto.randomUUID() : keyRef.current } });
      router.push(`/jobs/${j.job_id}`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 409 && typeof err.body.job_id === "string") setDuplicate(err.body.job_id);
      else if (err instanceof ApiError && err.fieldErrors.length) setErrors(err.fieldErrors);
      else setProblem(errorText(err));
      setBusy(false);
    }
  }

  const toggle = (p: string) => set("platforms", f.platforms.includes(p) ? f.platforms.filter((x) => x !== p) : [...f.platforms, p]);

  return (
    <>
      <PageTitle title="নতুন পোস্টের ব্রিফ" sub="ছবি AI বানাবে, লেখা ও লোগো টেমপ্লেট বসাবে। মূল বার্তা আর CTA আপনার কথামতোই থাকবে।" />
      <form onSubmit={(e) => submit(e)} className="grid gap-6 lg:grid-cols-[1fr_320px]">
        <div className="card space-y-5">
          <div className="grid gap-5 sm:grid-cols-2">
            <Field name="brand_id" errors={errors}>
              <select className="input" value={f.brand_id} onChange={(e) => set("brand_id", e.target.value)}>
                {(brands ?? [{ id: "su", brand_name: "Sonargaon University" }]).map((b) => <option key={b.id} value={b.id}>{b.brand_name}</option>)}
              </select>
            </Field>
            <Field name="objective" errors={errors}>
              <select className="input" value={f.objective} onChange={(e) => set("objective", e.target.value)}>
                {Object.entries(OBJECTIVE).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
            </Field>
          </div>
          <Field name="product" errors={errors} hint="যেমন: Spring 2027 আন্ডারগ্র্যাজুয়েট ভর্তি">
            <input className="input" value={f.product} maxLength={300} onChange={(e) => set("product", e.target.value)} />
          </Field>
          <Field name="audience" errors={errors} hint="যেমন: HSC পাস শিক্ষার্থী ও অভিভাবক, ঢাকা">
            <input className="input" value={f.audience} maxLength={500} onChange={(e) => set("audience", e.target.value)} />
          </Field>
          <Field name="message" errors={errors} hint="পোস্ট দেখে মানুষ যে একটা কথা মনে রাখবে">
            <textarea className="input min-h-20" value={f.message} maxLength={500} onChange={(e) => set("message", e.target.value)} />
          </Field>
          <div className="grid gap-5 sm:grid-cols-2">
            <Field name="cta" errors={errors} hint="যেমন: আজই আবেদন করো">
              <input className="input" value={f.cta} maxLength={120} onChange={(e) => set("cta", e.target.value)} />
            </Field>
            <Field name="tone" errors={errors} hint="খালি রাখলে ব্র্যান্ডের টোন">
              <input className="input" value={f.tone} maxLength={300} onChange={(e) => set("tone", e.target.value)} />
            </Field>
          </div>
          <Field name="locked_text" errors={errors} hint="প্রতি লাইনে একটি। তারিখ, ফোন, অফার: যা হুবহু থাকতে হবে।">
            <textarea className="input min-h-16" value={f.locked_text} onChange={(e) => set("locked_text", e.target.value)} />
          </Field>
        </div>
        <div className="space-y-5">
          <div className="card space-y-5">
            <Field name="platforms" errors={errors}>
              <div className="flex flex-wrap gap-2">
                {Object.entries(PLATFORM).map(([k, v]) => (
                  <label key={k} className={`cursor-pointer rounded-lg border px-3 py-1.5 text-sm ${f.platforms.includes(k) ? "border-brand bg-brand-soft font-semibold text-brand" : "border-line"}`}>
                    <input type="checkbox" className="sr-only" checked={f.platforms.includes(k)} onChange={() => toggle(k)} />{v}
                  </label>
                ))}
              </div>
            </Field>
            <Field name="language" errors={errors}>
              <div className="flex flex-wrap gap-2">
                {Object.entries(LANGUAGE).map(([k, v]) => (
                  <label key={k} className={`cursor-pointer rounded-lg border px-3 py-1.5 text-sm ${f.language === k ? "border-brand bg-brand-soft font-semibold text-brand" : "border-line"}`}>
                    <input type="radio" className="sr-only" checked={f.language === k} onChange={() => set("language", k)} />{v}
                  </label>
                ))}
              </div>
            </Field>
            <Field name="visual_source" errors={errors}>
              <select className="input" value={f.visual_source} onChange={(e) => set("visual_source", e.target.value)}>
                <option value="ai_scene">AI ছবি (Cloudflare, ফ্রি দৈনিক কোটা)</option>
                <option value="template_only">শুধু টেমপ্লেট (AI ছাড়া)</option>
              </select>
            </Field>
            <Field name="post_count" errors={errors} hint="প্রতি ভাষায় এতগুলো আলাদা পোস্ট">
              <select className="input" value={f.post_count} onChange={(e) => set("post_count", Number(e.target.value))}>
                {[1, 2, 3].map((n) => <option key={n} value={n}>{n}</option>)}
              </select>
            </Field>
          </div>
          {duplicate && (
            <Note kind="warn">
              এই একই ব্রিফ নিয়ে একটি কাজ এখনো চলছে। <Link href={`/jobs/${duplicate}`} className="font-semibold underline">সেটি খুলুন</Link>
              {" "}অথবা <button type="button" className="font-semibold underline" onClick={() => submit(null, true)}>তবুও নতুন করে চালান</button>।
            </Note>
          )}
          <ErrorBox>{problem}</ErrorBox>
          {errors.length > 0 && <ErrorBox>ফর্মে কিছু ভুল আছে, লাল লেখা দেখুন।</ErrorBox>}
          <button type="submit" className="btn btn-primary w-full py-3" disabled={busy}>
            {busy ? "শুরু হচ্ছে…" : "পোস্ট তৈরি শুরু করুন"}
          </button>
          <p className="text-xs text-muted">প্ল্যান লিখতে স্থানীয় মডেল (qwen3:4b) কয়েক মিনিট নিতে পারে। পেজটি খোলা রাখলে প্রতিটি ধাপ লাইভ দেখা যাবে।</p>
        </div>
      </form>
    </>
  );
}
