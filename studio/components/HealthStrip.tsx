"use client";

import Link from "next/link";
import { useEffect } from "react";
import { Dot } from "@/components/ui";
import { type Health, useApi } from "@/lib/api";

export default function HealthStrip() {
  const { data: h, error, reload } = useApi<Health>("/system/health");
  useEffect(() => {
    const t = setInterval(reload, 15000);
    return () => clearInterval(t);
  }, [reload]);
  if (error) return <div className="mb-6 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">{error}</div>;
  if (!h) return <div className="mb-6 h-12 rounded-xl border border-line bg-white" />;
  const items = [
    { ok: !!h.planner_hosted?.ok, label: "লেখা: Cloudflare", tip: h.planner_hosted?.ok ? "" : `ব্যবহার হচ্ছে না: ${h.planner_hosted?.message ?? ""}` },
    { ok: h.model.ok, label: `ব্যাকআপ মডেল ${h.model.name}`, tip: h.model.fix },
    { ok: h.worker.ok, label: "Worker", tip: "start.ps1 দিয়ে worker চালু করুন" },
    { ok: h.cloudflare_configured, label: "Cloudflare", tip: "টোকেন নেই: টেমপ্লেট ব্যাকগ্রাউন্ড ব্যবহার হবে" },
    { ok: h.edge.ok, label: "Edge (রেন্ডার)", tip: "Microsoft Edge পাওয়া যায়নি" },
  ];
  const problems = items.filter((i) => !i.ok);
  return (
    <div className="mb-6 rounded-xl border border-line bg-white px-4 py-3">
      <div className="flex flex-wrap items-center gap-x-5 gap-y-2 text-sm">
        {items.map((i) => (
          <span key={i.label} className="flex items-center gap-2"><Dot ok={i.ok} />{i.label}</span>
        ))}
        <span className="ml-auto text-xs text-muted">RAM খালি {h.ram_available_gb}/{h.ram_total_gb} GB · ডিস্ক খালি {h.disk_free_gb} GB</span>
        <Link href="/manage" className="text-xs font-semibold text-brand">বিস্তারিত →</Link>
      </div>
      {problems.length > 0 && (
        <ul className="mt-2 space-y-1 text-xs text-red-700">
          {problems.filter((p) => p.tip).map((p) => <li key={p.label}>{p.label}: <span className="mono">{p.tip}</span></li>)}
        </ul>
      )}
    </div>
  );
}
