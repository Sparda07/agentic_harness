"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import JobCard from "@/components/JobCard";
import { API, api, ApiError, errorText, type Health, useApi } from "@/lib/api";
import { clearChat, type CommandResult, type Msg, newId, updateChat, useChat } from "@/lib/chat";
import { MAX_SECONDS, type Recording, startRecording } from "@/lib/voice";

const EXAMPLES = [
  "সোনারগাঁও ইউনিভার্সিটির স্প্রিং ২০২৭ ভর্তির পোস্ট বানাও",
  "রহিম বেকারির নতুন চকলেট কেকের পোস্ট, ফোন 01712-345678",
  "ঈদের শুভেচ্ছা পোস্ট বানাও",
  "নতুন বছরের পোস্ট ইংরেজিতে, ২টা",
  "ভর্তির ৪ স্লাইডের ক্যারোসেল বানাও, স্টোরিসহ",
];
const FOLLOW_UPS = ["আরও সুন্দর করো", "ডিজাইন বদলাও", "ছবি বদলাও", "হেডলাইন ছোট করো", "স্টোরি সাইজও দাও", "সেভ করো"];

function StatusLine() {
  const { data: h, error, reload } = useApi<Health>("/system/health");
  useEffect(() => {
    const t = setInterval(reload, 30000);
    return () => clearInterval(t);
  }, [reload]);
  if (error) return <p className="text-xs text-red-700">{error}</p>;
  if (!h) return null;
  const problems: string[] = [];
  if (!h.worker.ok) problems.push("Worker চলছে না: start.ps1 আবার চালান");
  if (!h.planner_hosted?.ok && !h.model.ok) problems.push(`লেখার মডেল নেই: ${h.model.fix || h.model.message}`);
  if (!h.edge.ok) problems.push("Microsoft Edge পাওয়া যায়নি");
  if (problems.length) return <p className="text-xs font-semibold text-red-700">{problems.join(" · ")}</p>;
  return (
    <p className="text-xs text-muted">
      সব ঠিক আছে · লেখা: {h.planner_hosted?.ok ? "Cloudflare (দ্রুত)" : "ল্যাপটপের মডেল (ধীর)"} · ছবি: {h.cloudflare_configured ? "Cloudflare" : "টেমপ্লেট"}
    </p>
  );
}

// The command bar is sticky at the bottom and covers the last part of the list, so scroll to the end of the page
// itself, not to the end of the list.
const toEnd = (behavior: ScrollBehavior) =>
  window.scrollTo({ top: document.documentElement.scrollHeight, behavior });

export default function CommandView() {
  const chat = useChat();
  const [text, setText] = useState("");
  const [pending, setPending] = useState(false);
  const [mic, setMic] = useState<"idle" | "recording" | "working">("idle");
  const recording = useRef<Recording | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const { focus, messages } = chat;
  // One card per job, under the newest message about it, so a follow-up's result is where the user is looking.
  const cardAt = new Map<string, string>();
  for (const m of messages) if (m.job_id) cardAt.set(m.job_id, m.id);

  useEffect(() => {
    toEnd("smooth");
  }, [messages.length, pending]);

  // A post card grows after it loads (picture, text, buttons). Keep the newest reply in view while it does,
  // unless the user has scrolled up to read something; sending a command sticks to the bottom again.
  const list = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  useEffect(() => {
    let lastY = window.scrollY;
    const onScroll = () => {
      const atBottom = window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 150;
      if (window.scrollY < lastY - 10 && !atBottom) stick.current = false;
      if (atBottom) stick.current = true;
      lastY = window.scrollY;
    };
    const grown = new ResizeObserver(() => {
      if (stick.current) toEnd("instant");
    });
    if (list.current) grown.observe(list.current);
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      grown.disconnect();
      window.removeEventListener("scroll", onScroll);
    };
  }, []);

  function say(m: Omit<Msg, "id">) {
    if (m.role === "user") stick.current = true;
    updateChat((c) => ({ ...c, messages: [...c.messages, { id: newId(), ...m }] }));
  }

  async function send(raw: string) {
    const command = raw.trim();
    if (!command || pending) return;
    setText("");
    say({ role: "user", text: command });
    setPending(true);
    try {
      const r = await api<CommandResult>("/command", {
        method: "POST",
        json: { text: command, command_id: newId(), job_id: focus.job_id, deliverable_id: focus.deliverable_id, brand_id: focus.brand_id },
      });
      // Every reply about a job carries it, so the post card moves down under the newest reply.
      say({ role: "harness", text: r.reply, job_id: r.job_id ?? null, action: r.action,
        brand_id: r.brand_id, brand_name: r.brand_name });
      updateChat((c) => {
        const newJob = !!r.job_id && r.job_id !== c.focus.job_id;
        return {
          ...c,
          focus: {
            job_id: r.job_id ?? c.focus.job_id,
            deliverable_id: r.deliverable_id ?? (newJob ? null : c.focus.deliverable_id),
            brand_id: r.brand_id ?? c.focus.brand_id,
          },
        };
      });
    } catch (e) {
      say({ role: "harness", text: errorText(e), error: true });
    } finally {
      setPending(false);
    }
  }

  async function stopAndSend() {
    const rec = recording.current;
    recording.current = null;
    if (!rec) return;
    setMic("working");
    try {
      const wav = await rec.stop();
      const res = await fetch(`${API}/voice`, { method: "POST", body: wav, headers: { "Content-Type": "audio/wav" } });
      const body = await res.json();
      if (!res.ok) throw new ApiError(res.status, body);
      if (body.text) await send(body.text);
      else say({ role: "harness", text: "কিছু শোনা যায়নি; আবার বলুন।", error: true });
    } catch (e) {
      say({ role: "harness", text: errorText(e), error: true });
    } finally {
      setMic("idle");
    }
  }

  async function toggleMic() {
    if (recording.current) return stopAndSend();
    if (mic !== "idle") return;
    try {
      recording.current = await startRecording(() => void stopAndSend());  // auto-stop after MAX_SECONDS
      setMic("recording");
    } catch {
      say({ role: "harness", text: "মাইক্রোফোন চালু করা যায়নি। ব্রাউজারে মাইকের অনুমতি দিন।", error: true });
    }
  }

  async function uploadLogo(file: File) {
    const brand = focus.brand_id;
    if (!brand || brand === "general") {
      say({ role: "harness", text: "কোন ব্র্যান্ডের লোগো? আগে সেই ব্র্যান্ডের নাম বলে একটা পোস্ট বানান, তারপর লোগো দিন।", error: true });
      return;
    }
    say({ role: "user", text: `📎 লোগো: ${file.name}` });
    try {
      const r = await api<{ colors_from_logo?: Record<string, string> | null }>(`/brands/${brand}/logo`,
        { method: "POST", body: file, headers: { "Content-Type": file.type || "image/png" } });
      say({ role: "harness", text: r?.colors_from_logo
        ? "লোগো যোগ হলো, আর লোগোর রং দেখে ব্র্যান্ডের রংও ঠিক করে দিলাম। পরের পোস্ট থেকে দেখা যাবে। রং বদলাতে চাইলে বলুন, যেমন \"রং নীল করো\"।"
        : "লোগো যোগ হলো। পরের পোস্ট থেকে লোগো বসবে।" });
    } catch (e) {
      say({ role: "harness", text: errorText(e), error: true });
    }
  }

  const focusName = [...messages].reverse().find((m) => m.brand_id === focus.brand_id && m.brand_name !== undefined)?.brand_name;

  return (
    <div className="mx-auto flex min-h-[calc(100vh-8rem)] max-w-4xl flex-col">
      <div ref={list} className="flex-1 space-y-4 pb-4">
        {messages.length === 0 && (
          <div className="rounded-2xl border border-line bg-white p-6 text-center">
            <h1 className="text-xl font-bold">কী বানাতে চান?</h1>
            <p className="mt-1 text-sm text-muted">লিখে বা 🎤 চেপে বাংলায় বলুন। ব্র্যান্ডের নাম বললে সেই ব্র্যান্ডের রং আর লোগো বসবে; না বললে সাধারণ ডিজাইন। 🎤-এর রেকর্ড করা কথা লেখায় বদলাতে Cloudflare-এ পাঠানো হয়।</p>
            <div className="mt-4 flex flex-wrap justify-center gap-2">
              {EXAMPLES.map((e) => (
                <button key={e} className="rounded-full border border-line bg-paper px-3 py-1.5 text-sm hover:border-brand" onClick={() => send(e)}>{e}</button>
              ))}
            </div>
          </div>
        )}
        {messages.map((m) => (
          <div key={m.id} className={m.role === "user" ? "flex justify-end" : ""}>
            <div className={m.role === "user"
              ? "max-w-[80%] rounded-2xl rounded-br-sm bg-brand px-4 py-2 text-white"
              : `rounded-2xl rounded-bl-sm border px-4 py-3 ${m.error ? "border-red-200 bg-red-50 text-red-800" : "border-line bg-white"}`}>
              <p className="whitespace-pre-line text-sm">{m.text}</p>
              {m.job_id && cardAt.get(m.job_id) === m.id && (
                <JobCard jobId={m.job_id} live={m.job_id === focus.job_id} focusId={focus.deliverable_id}
                  onFocus={(did) => updateChat((c) => ({ ...c, focus: { ...c.focus, job_id: m.job_id, deliverable_id: did, brand_id: m.brand_id ?? c.focus.brand_id } }))} />
              )}
            </div>
          </div>
        ))}
        {pending && <p className="text-sm text-muted">ভাবছি…</p>}
      </div>

      <div className="sticky bottom-0 space-y-2 border-t border-line bg-paper/95 pb-4 pt-3 backdrop-blur">
        {messages.length > 0 && (
          <div className="flex flex-wrap items-center gap-2 text-xs">
            {focus.job_id && FOLLOW_UPS.map((f) => (
              <button key={f} className="rounded-full border border-line bg-white px-3 py-1 hover:border-brand" onClick={() => send(f)} disabled={pending}>{f}</button>
            ))}
            <span className="ml-auto text-muted">
              {focusName ? <>ব্র্যান্ড: <Link className="font-semibold text-brand" href={`/brands/${focus.brand_id}`}>{focusName}</Link> · </> : null}
              <button className="font-semibold text-brand" onClick={() => clearChat()}>নতুন করে শুরু</button>
            </span>
          </div>
        )}
        <form className="flex items-center gap-2" onSubmit={(e) => { e.preventDefault(); void send(text); }}>
          <button type="button" title="লোগো দিন" className="btn btn-ghost !px-3" onClick={() => fileInput.current?.click()}>📎</button>
          <input ref={fileInput} type="file" accept="image/png,image/jpeg,image/webp" className="hidden"
            onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) void uploadLogo(f); }} />
          <input className="input flex-1 !py-3 text-base" value={text} onChange={(e) => setText(e.target.value)}
            placeholder={mic === "recording" ? `শুনছি… থামাতে 🎤 চাপুন (সর্বোচ্চ ${MAX_SECONDS} সেকেন্ড)` : "যেমন: ঈদের শুভেচ্ছা পোস্ট বানাও"}
            disabled={pending || mic !== "idle"} />
          <button type="button" title="বাংলায় বলুন (রেকর্ড Cloudflare-এ লেখায় বদলানো হয়)" onClick={toggleMic} disabled={pending || mic === "working"}
            className={`btn !px-4 ${mic === "recording" ? "btn-danger animate-pulse" : "btn-ghost"}`}>
            {mic === "working" ? "…" : mic === "recording" ? "■" : "🎤"}
          </button>
          <button type="submit" className="btn btn-primary !px-5" disabled={pending || !text.trim()}>পাঠাও</button>
        </form>
        <div className="flex items-center justify-between">
          <StatusLine />
          <Link href="/new" className="text-xs text-muted hover:text-brand">বিস্তারিত ফর্ম দিয়ে বানাতে চাইলে →</Link>
        </div>
      </div>
    </div>
  );
}
