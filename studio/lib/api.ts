import { useCallback, useEffect, useState } from "react";

export const API = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";

export type FieldError = { field: string; message: string; rule?: string };

export class ApiError extends Error {
  status: number;
  body: Record<string, unknown>;
  constructor(status: number, body: Record<string, unknown>) {
    super(typeof body.detail === "string" ? body.detail : typeof body.message === "string" ? body.message : `HTTP ${status}`);
    this.status = status;
    this.body = body;
  }
  get fieldErrors(): FieldError[] {
    return Array.isArray(this.body.errors) ? (this.body.errors as FieldError[]) : [];
  }
}

export async function api<T>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const { json, headers, ...rest } = init;
  let res: Response;
  try {
    res = await fetch(`${API}${path}`, {
      ...rest,
      headers: { ...(json !== undefined ? { "Content-Type": "application/json" } : {}), ...(headers ?? {}) },
      body: json !== undefined ? JSON.stringify(json) : rest.body,
      cache: "no-store",
    });
  } catch {
    throw new ApiError(0, { message: "API সার্ভারে যোগাযোগ করা যাচ্ছে না (127.0.0.1:8000)। start.ps1 দিয়ে চালু করুন।" });
  }
  const text = await res.text();
  let body: Record<string, unknown> = {};
  try {
    body = text ? JSON.parse(text) : {};
  } catch {
    body = { message: text };
  }
  if (!res.ok) throw new ApiError(res.status, body);
  return body as T;
}

export function errorText(e: unknown): string {
  if (e instanceof ApiError) {
    const fields = e.fieldErrors;
    if (fields.length) return fields.map((f) => `${f.field}: ${f.message}`).join(" · ");
    return e.message;
  }
  return e instanceof Error ? e.message : String(e);
}

export function useApi<T>(path: string | null) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    if (!path) return;
    let alive = true;
    api<T>(path)
      .then((d) => {
        if (alive) {
          setData(d);
          setError(null);
        }
      })
      .catch((e) => alive && setError(errorText(e)));
    return () => {
      alive = false;
    };
  }, [path, tick]);
  const reload = useCallback(() => setTick((t) => t + 1), []);
  return { data, error, reload, loading: data === null && error === null };
}

export function fileUrl(path: string) {
  return `${API}${path}`;
}

export function when(iso?: string | null) {
  if (!iso) return "";
  return new Date(iso).toLocaleString("bn-BD", { dateStyle: "medium", timeStyle: "short" });
}

// Shapes returned by the API ------------------------------------------------
export type Asset = { id: string; width: number; height: number; platform: string; url: string };
export type Flag = { check: string; size: string | null; action: string; evidence: string };
export type DeliverableSummary = {
  id: string; post: string; language: string; status: string; headline: string; flags: Flag[];
  fallback_notes: string[]; assets: Asset[]; live: boolean;
  design: string; design_name: string; story: boolean; slide: number; slides: number; variant_of: string;
};
export type Check = { name: string; severity: "blocking" | "warning" | "human" | "info"; passed: boolean | null; evidence: string; size?: string | null };
export type Spec = {
  id: string; platform: string; platforms: string[]; size: string; language: string; headline: string; subline: string;
  cta: string; visual_source: "ai_scene" | "template_only"; image_prompt: string; negative_prompt: string;
  caption: string; hashtags: string[]; template_id?: string; story?: boolean; variant_of?: string;
  slide?: number; slides?: number;
};
export type Deliverable = DeliverableSummary & {
  job_id: string; spec: Spec; qc_report: { checks: Check[] } | null; background: Record<string, unknown> | null;
  regen_count: number; reviews: { action: string; note: string | null; at: string }[];
};
export type Task = {
  id: string; type: string; lane: string; status: string; attempts: number; error: string | null; error_kind: string | null;
  deliverable_id: string | null; created_at: string; updated_at: string;
};
export type Brief = {
  brand_id: string; product: string; objective: string; audience: string; platforms: string[]; language: string;
  tone: string | null; message: string; cta: string; locked_text: string[]; visual_source: string; post_count: number;
  carousel?: number; story?: boolean; template_id?: string;
};
export type Job = {
  id: string; status: string; needs: string | null; created_at: string; updated_at: string; campaign_id: string;
  brief: Brief; steps_used: number; tasks: Task[]; deliverables: DeliverableSummary[]; last_event_id: number;
};
export type JobRow = {
  id: string; status: string; needs: string | null; created_at: string; brand_id: string; product: string;
  language: string; platforms: string[]; deliverables: Record<string, number>;
};
export type Health = {
  ollama: { ok: boolean; message: string; fix: string };
  model: { ok: boolean; name: string; message: string; fix: string };
  planner_hosted?: { ok: boolean; name: string | null; message: string };
  edge: { ok: boolean };
  worker: { ok: boolean; last_seen: string | null };
  disk_free_gb: number; ram_total_gb: number; ram_available_gb: number; cloudflare_configured: boolean; listening: string;
};
