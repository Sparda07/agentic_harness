"use client";

import Link from "next/link";
import { useEffect } from "react";
import HealthStrip from "@/components/HealthStrip";
import { Badge, Empty, ErrorBox, PageTitle, Spinner } from "@/components/ui";
import { type JobRow, useApi, when } from "@/lib/api";
import { DELIVERABLE_STATUS, JOB_STATUS, LANGUAGE, PLATFORM } from "@/lib/labels";

export default function HomeView() {
  const { data: jobs, error, reload } = useApi<JobRow[]>("/jobs");
  useEffect(() => {
    const t = setInterval(reload, 5000);
    return () => clearInterval(t);
  }, [reload]);
  return (
    <>
      <PageTitle title="সব কাজ" sub="প্রতিটি কমান্ড বা ব্রিফ থেকে একটি কাজ (job)। খুলে প্রিভিউ, এডিট আর অনুমোদন করুন।"
        right={<Link href="/" className="btn btn-primary">+ নতুন কমান্ড</Link>} />
      <HealthStrip />
      <ErrorBox>{error}</ErrorBox>
      {!jobs && !error && <Spinner />}
      {jobs && jobs.length === 0 && <Empty>এখনো কোনো কাজ নেই। <Link className="font-semibold text-brand" href="/new">প্রথম পোস্ট বানান</Link>।</Empty>}
      {jobs && jobs.length > 0 && (
        <div className="overflow-hidden rounded-2xl border border-line bg-white">
          <table className="w-full text-sm">
            <thead className="bg-paper text-left text-xs uppercase tracking-wide text-muted">
              <tr><th className="px-4 py-3">বিষয়</th><th className="px-4 py-3">ভাষা · প্ল্যাটফর্ম</th><th className="px-4 py-3">পোস্ট</th><th className="px-4 py-3">অবস্থা</th><th className="px-4 py-3">সময়</th></tr>
            </thead>
            <tbody>
              {jobs.map((j) => (
                <tr key={j.id} className="border-t border-line hover:bg-paper">
                  <td className="px-4 py-3">
                    <Link href={`/jobs/${j.id}`} className="font-semibold text-ink hover:text-brand">{j.product}</Link>
                    <div className="text-xs text-muted">{j.brand_id.toUpperCase()} · <span className="mono">{j.id}</span></div>
                  </td>
                  <td className="px-4 py-3 text-muted">{LANGUAGE[j.language] ?? j.language} · {j.platforms.map((p) => PLATFORM[p] ?? p).join(", ")}</td>
                  <td className="px-4 py-3">
                    <div className="flex flex-wrap gap-1">
                      {Object.entries(j.deliverables).map(([s, n]) => <Badge key={s} status={s} label={`${DELIVERABLE_STATUS[s] ?? s} ${n}`} />)}
                      {Object.keys(j.deliverables).length === 0 && <span className="text-xs text-muted">—</span>}
                    </div>
                  </td>
                  <td className="px-4 py-3">
                    <Badge status={j.status} label={JOB_STATUS[j.status] ?? j.status} />
                    {j.needs && <div className="mt-1 max-w-56 text-xs text-amber-700">{j.needs}</div>}
                  </td>
                  <td className="px-4 py-3 text-xs text-muted">{when(j.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
