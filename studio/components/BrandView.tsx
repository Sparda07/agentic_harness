"use client";

import { useParams } from "next/navigation";
import type { ReactNode } from "react";
import { ErrorBox, PageTitle, Spinner } from "@/components/ui";
import { fileUrl, useApi } from "@/lib/api";

type Brand = {
  id: string; profile_version: number; audience: string; data_policy: string;
  identity: { company_name: string; brand_name: string; description: string; products: string[]; facts: string[] };
  visual: { colors: Record<string, string>; gradient: string[]; fonts: Record<string, string>; template_id: string; footer: string };
  voice: { tone_words: string[]; style: string; avoid_words: string[]; emoji_policy: string };
  guidelines: { do: string[]; dont: string[]; banned_words: string[]; required_lines: string[] };
  visual_style: { style_words: string; negative_words: string };
};

function Section({ title, children }: { title: string; children: ReactNode }) {
  return <div className="card"><h2 className="mb-3 font-bold">{title}</h2>{children}</div>;
}

function List({ items }: { items: string[] }) {
  if (!items.length) return <p className="text-sm text-muted">—</p>;
  return <ul className="list-disc space-y-1 pl-5 text-sm">{items.map((x, i) => <li key={i}>{x}</li>)}</ul>;
}

export default function BrandView() {
  const { id } = useParams<{ id: string }>();
  const { data: b, error } = useApi<Brand>(`/brands/${id}`);
  if (error) return <ErrorBox>{error}</ErrorBox>;
  if (!b) return <Spinner />;
  return (
    <>
      <PageTitle title={b.identity.brand_name} sub={`${b.identity.company_name} · প্রোফাইল ভার্সন ${b.profile_version} · ডেটা নীতি: ${b.data_policy}`} />
      <div className="grid gap-5 md:grid-cols-2">
        <Section title="লোগো ও রঙ">
          <div className="mb-4 flex flex-wrap items-center gap-4">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={fileUrl(`/brands/${id}/logo/light`)} alt="logo" className="h-14 rounded bg-white p-1" />
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={fileUrl(`/brands/${id}/logo/dark`)} alt="logo on dark" className="h-14 rounded p-1" style={{ background: b.visual.colors.primary }} />
          </div>
          <div className="flex flex-wrap gap-3">
            {Object.entries(b.visual.colors).map(([k, v]) => (
              <div key={k} className="text-center text-xs">
                <div className="mb-1 h-10 w-16 rounded-lg border border-line" style={{ background: v }} />{k}<div className="mono text-muted">{v}</div>
              </div>
            ))}
          </div>
          <p className="mt-3 text-sm">ফন্ট: {b.visual.fonts.display} / {b.visual.fonts.bangla} · টেমপ্লেট: {b.visual.template_id}</p>
          <p className="text-sm">ফুটার: {b.visual.footer || "—"}</p>
        </Section>
        <Section title="নিশ্চিত তথ্য (Facts)"><List items={b.identity.facts} /><p className="hint">লেখায় শুধু এই তথ্যগুলোর সংখ্যা/ঠিকানা ব্যবহার করা যায়।</p></Section>
        <Section title="ভয়েস">
          <p className="text-sm"><b>টোন:</b> {b.voice.tone_words.join(", ")}</p>
          <p className="mt-1 text-sm">{b.voice.style}</p>
          <p className="mt-2 text-sm"><b>এড়িয়ে চলুন:</b> {b.voice.avoid_words.join(", ") || "—"}</p>
        </Section>
        <Section title="নিয়ম">
          <p className="text-sm font-semibold">করুন</p><List items={b.guidelines.do} />
          <p className="mt-2 text-sm font-semibold">করবেন না</p><List items={b.guidelines.dont} />
          <p className="mt-2 text-sm font-semibold">নিষিদ্ধ শব্দ</p><List items={b.guidelines.banned_words} />
        </Section>
        <Section title="ছবির স্টাইল (AI-তে যায়)">
          <p className="text-sm">{b.visual_style.style_words}</p>
          <p className="mt-2 text-xs text-muted">বাদ: {b.visual_style.negative_words}</p>
          <p className="hint">ছবির প্রম্পটে ব্র্যান্ডের নাম, ফোন বা দাম যায় না।</p>
        </Section>
      </div>
    </>
  );
}
