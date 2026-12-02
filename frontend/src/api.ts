import type { ParsedArtwork, SessionState } from "./types";

async function req<T>(url: string, init?: RequestInit): Promise<T> {
  const r = await fetch(url, init);
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`;
    try {
      const j = await r.json();
      if (j.detail) msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail);
    } catch {
      /* not JSON */
    }
    throw new Error(msg);
  }
  return r.json() as Promise<T>;
}

const json = (body: unknown): RequestInit => ({
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  health: () => req<{ ok: boolean; provider: string; model: string | null; region: string }>("/api/health"),
  sample: () => req<{ email: string; artwork: string; spec: string }>("/api/sample"),
  createSession: (form: FormData) => req<{ id: string }>("/api/sessions", { method: "POST", body: form }),
  session: (id: string) => req<SessionState>(`/api/sessions/${id}`),
  artwork: (id: string) => req<ParsedArtwork>(`/api/sessions/${id}/artwork`),
  imageUrl: (id: string) => `/api/sessions/${id}/image`,
  answers: (id: string, answers: Record<string, string>) =>
    req<SessionState>(`/api/sessions/${id}/answers`, { method: "POST", ...json({ answers }) }),
  patchRow: (id: string, rowId: string, patch: { status?: string; new_value?: string }) =>
    req<SessionState>(`/api/sessions/${id}/rows/${rowId}`, { method: "PATCH", ...json(patch) }),
  acceptAll: (id: string) => req<SessionState>(`/api/sessions/${id}/rows/accept_all`, { method: "POST" }),
  addDnc: (id: string, element_id: string, reason: string) =>
    req<SessionState>(`/api/sessions/${id}/dnc`, { method: "POST", ...json({ element_id, reason }) }),
  removeDnc: (id: string, element_id: string) =>
    req<SessionState>(`/api/sessions/${id}/dnc/${encodeURIComponent(element_id)}`, { method: "DELETE" }),
  finalise: (id: string) => req<SessionState>(`/api/sessions/${id}/finalise`, { method: "POST" }),
  exportUrl: (id: string, kind: "pdf" | "xlsx") => `/api/sessions/${id}/export.${kind}`,
  runUrl: (id: string, cursor: number) => `/api/sessions/${id}/run?start=1&cursor=${cursor}`,
};
