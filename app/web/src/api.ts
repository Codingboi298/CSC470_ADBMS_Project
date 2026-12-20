import { useCallback, useEffect, useRef, useState } from "react";

export type Role = "CUSTOMER" | "DRIVER" | "DISPATCHER" | "HUB" | "COMPLIANCE" | "FLEET" | "FINANCE" | "MANAGER" | "EXECUTIVE" | "ADMIN";
export type Session = { token: string; role: Role; username: string; company: string | null; driver: string | null; city: string | null; hub_id: number | null };

// Kept per browser tab, so that several people can be signed in side by side during a demo
const KEY = "crlp.session";
export const readSession = (): Session | null => JSON.parse(sessionStorage.getItem(KEY) ?? "null");
export function saveSession(session: Session | null) {
  if (session) sessionStorage.setItem(KEY, JSON.stringify(session));
  else sessionStorage.removeItem(KEY);
  window.dispatchEvent(new Event("crlp-session"));
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code?: string,
  ) {
    super(message);
  }
}

async function request(method: string, path: string, body?: unknown): Promise<Response> {
  const session = readSession();
  let answer: Response;
  try {
    answer = await fetch(path, {
      method,
      headers: { ...(body === undefined ? {} : { "Content-Type": "application/json" }), ...(session ? { Authorization: `Bearer ${session.token}` } : {}) },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError("The server cannot be reached. Please check that it is running.", 0);
  }
  if (answer.ok) return answer;
  const detail = await answer.json().catch(() => ({}));
  if (answer.status === 401 && session) saveSession(null); // the session has ended: back to the sign-in page
  throw new ApiError(explain(detail.detail), answer.status, detail.code);
}

/** The server's own sentence. For a wrongly filled form FastAPI sends a list, which becomes one sentence here. */
function explain(detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && detail.length) return `Please check "${String(detail[0].loc?.at(-1)).replaceAll("_", " ")}": ${detail[0].msg}.`;
  return "The server could not answer. Please try again.";
}

export async function call<T = unknown>(method: "GET" | "POST" | "PUT", path: string, body?: unknown): Promise<T> {
  const answer = await request(method, path, body);
  const text = await answer.text();
  return (text ? JSON.parse(text) : null) as T;
}

/** Opens a page of the API that needs a sign-in, such as the certificate, in a new tab. */
export async function openPage(path: string) {
  const tab = window.open("", "_blank"); // opened before waiting, or the browser blocks it
  try {
    const html = await (await request("GET", path)).text();
    const url = URL.createObjectURL(new Blob([html], { type: "text/html" }));
    if (tab) tab.location.href = url;
  } catch (problem) {
    tab?.close();
    throw problem;
  }
}

export type Loaded<T> = { data: T | null; error: ApiError | null; loading: boolean; refresh: () => Promise<void> };

/** Loads an address, and again every few seconds while the tab is visible.
 *  Old data stays on screen when a refresh fails, and while another page of the same list loads. */
export function useApi<T>(path: string | null, everyMs = 0): Loaded<T> {
  const [state, setState] = useState<{ data: T | null; from: string | null; error: ApiError | null }>({ data: null, from: null, error: null });
  const current = useRef(path);
  current.current = path;
  const refresh = useCallback(async () => {
    if (path === null) return;
    try {
      const data = await call<T>("GET", path);
      if (current.current === path) setState({ data, from: path, error: null });
    } catch (problem) {
      if (current.current === path) setState((old) => ({ ...(old.from === path ? old : { data: null, from: path }), error: problem as ApiError }));
    }
  }, [path]);
  useEffect(() => {
    void refresh();
    if (!everyMs || path === null) return;
    let busy = false;
    const timer = setInterval(async () => {
      if (busy || document.hidden) return;
      busy = true;
      await refresh();
      busy = false;
    }, everyMs);
    return () => clearInterval(timer);
  }, [path, everyMs, refresh]);
  const usable = path !== null && state.from?.split("?")[0] === path.split("?")[0];
  return { data: usable ? state.data : null, error: usable ? state.error : null, loading: path !== null && state.from !== path, refresh };
}

/** Runs one action at a time and keeps the answer of the server for the user. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const run = useCallback(async (work: () => Promise<string | void>) => {
    setBusy(true);
    setError(null);
    setDone(null);
    try {
      setDone((await work()) ?? null);
      return true;
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : String(problem));
      return false;
    } finally {
      setBusy(false);
    }
  }, []);
  const clear = useCallback(() => {
    setError(null);
    setDone(null);
  }, []);
  return { busy, error, done, run, clear };
}
