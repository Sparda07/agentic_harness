"use client";

import { Empty, ErrorBox, PageTitle, Spinner } from "@/components/ui";
import { fileUrl, useApi, when } from "@/lib/api";

type Item = {
  deliverable_id: string; brand: { id: string; name: string }; approved_at: string; headline: string; caption: string;
  hashtags: string[]; files: { file: string; width: number; height: number; platform: string; url: string }[]; provenance_url: string;
};

export default function LibraryView() {
  const { data, error } = useApi<Item[]>("/library");
  return (
    <>
      <PageTitle title="লাইব্রেরি" sub="অনুমোদিত পোস্ট। প্রতিটির সাথে provenance.json থাকে: কোন মডেল, কোন ছবি, কোন QC।" />
      <ErrorBox>{error}</ErrorBox>
      {!data && !error && <Spinner />}
      {data && data.length === 0 && <Empty>এখনো কোনো পোস্ট অনুমোদন করা হয়নি।</Empty>}
      <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
        {data?.map((it) => {
          const main = it.files.find((f) => f.height > f.width) ?? it.files[0];
          return (
            <div key={it.deliverable_id} className="card p-0">
              {main && (
                // eslint-disable-next-line @next/next/no-img-element
                <img src={fileUrl(main.url)} alt={it.headline} className="aspect-[4/5] w-full rounded-t-2xl object-cover" />
              )}
              <div className="space-y-2 p-4">
                <div className="font-semibold">{it.headline}</div>
                <div className="text-xs text-muted">{it.brand?.name} · {when(it.approved_at)}</div>
                <p className="line-clamp-3 text-xs text-slate-700">{it.caption}</p>
                <div className="flex flex-wrap gap-2 pt-1 text-xs">
                  {it.files.map((f) => <a key={f.file} className="font-semibold text-brand" href={fileUrl(f.url)} download>{f.width}×{f.height}</a>)}
                  <a className="text-muted" href={fileUrl(it.provenance_url)} target="_blank">provenance</a>
                  <button className="text-muted" onClick={() => navigator.clipboard.writeText(`${it.caption}\n\n${(it.hashtags ?? []).join(" ")}`)}>ক্যাপশন কপি</button>
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </>
  );
}
