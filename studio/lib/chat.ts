// The command box conversation, kept in the browser (localStorage) and read through useSyncExternalStore.
import { useSyncExternalStore } from "react";

export type Focus = { job_id?: string | null; deliverable_id?: string | null; brand_id?: string | null };
export type Msg = {
  id: string;
  role: "user" | "harness";
  text: string;
  job_id?: string | null;
  brand_id?: string | null;
  brand_name?: string | null;
  action?: string;
  error?: boolean;
};
export type Chat = { messages: Msg[]; focus: Focus };
export type CommandResult = {
  action: string; reply: string; job_id?: string; deliverable_id?: string; brand_id?: string; brand_name?: string;
};

const KEY = "harness.chat.v1";
const EMPTY: Chat = { messages: [], focus: {} };
const listeners = new Set<() => void>();
let raw: string | null = null;
let cache: Chat = EMPTY;

function read(): Chat {
  const r = typeof window === "undefined" ? null : window.localStorage.getItem(KEY);
  if (r !== raw) {
    raw = r;
    try {
      cache = r ? (JSON.parse(r) as Chat) : EMPTY;
    } catch {
      cache = EMPTY;
    }
  }
  return cache;
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  window.addEventListener("storage", listener);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", listener);
  };
}

export function updateChat(change: (c: Chat) => Chat) {
  const next = change(read());
  next.messages = next.messages.slice(-60);
  window.localStorage.setItem(KEY, JSON.stringify(next));
  listeners.forEach((l) => l());
}

export function clearChat() {
  window.localStorage.removeItem(KEY);
  listeners.forEach((l) => l());
}

export function useChat(): Chat {
  return useSyncExternalStore(subscribe, read, () => EMPTY);
}

export function newId(): string {
  return crypto.randomUUID();
}
