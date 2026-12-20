import { accessToken } from "./auth";
import type { JobView, Recipe, RecipeSummary, ScaledIngredient, Transcript } from "./types";

export class ApiError extends Error {
  status: number;
  code: string;
  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

const SAFE = new Set(["GET"]);

async function req<T>(method: string, path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  const token = await accessToken();
  const headers: Record<string, string> = { "content-type": "application/json" };
  if (token) headers.authorization = `Bearer ${token}`;
  // Only idempotent GETs are retried (once, on network/5xx errors).
  for (let attempt = 0; ; attempt++) {
    let r: Response;
    try {
      r = await fetch(`/api/v1${path}`, { method, headers, signal, body: body === undefined ? undefined : JSON.stringify(body) });
    } catch (e) {
      if (SAFE.has(method) && attempt === 0 && !signal?.aborted) continue;
      throw new ApiError(0, "NETWORK", "Network problem — check your connection.");
    }
    if (r.status >= 500 && SAFE.has(method) && attempt === 0) continue;
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new ApiError(r.status, data.error ?? "ERROR", data.message ?? "Something went wrong.");
    return data as T;
  }
}

export const CONSENT_VERSION = "2026-12-v1";

export const api = {
  presign: (kind: "audio" | "image", ext: string, size_bytes: number, job_id?: string) =>
    req<{ job_id: string; upload_url: string; content_type: string }>("POST", "/uploads/presign", { kind, ext, size_bytes, job_id }),
  upload: async (url: string, contentType: string, blob: Blob, onProgress?: (p: number) => void) =>
    new Promise<void>((resolve, reject) => {
      const x = new XMLHttpRequest();
      x.open("PUT", url);
      x.setRequestHeader("content-type", contentType);
      x.upload.onprogress = (e) => e.lengthComputable && onProgress?.(e.loaded / e.total);
      x.onload = () => (x.status < 300 ? resolve() : reject(new ApiError(x.status, "UPLOAD", "Upload failed.")));
      x.onerror = () => reject(new ApiError(0, "UPLOAD", "Upload failed."));
      x.send(blob);
    }),
  startJob: (job_id: string) =>
    req<JobView>("POST", "/jobs", { job_id, consent_version: CONSENT_VERSION, consent_scopes: ["audio_processing", "ai_extraction"] }),
  job: (id: string, signal?: AbortSignal) => req<JobView>("GET", `/jobs/${id}`, undefined, signal),
  recipes: (cursor?: string) =>
    req<{ items: RecipeSummary[]; next_cursor: string | null }>("GET", `/recipes${cursor ? `?cursor=${encodeURIComponent(cursor)}` : ""}`),
  recipe: (id: string, signal?: AbortSignal) => req<Recipe>("GET", `/recipes/${id}`, undefined, signal),
  transcript: (id: string, signal?: AbortSignal) => req<Transcript>("GET", `/recipes/${id}/transcript`, undefined, signal),
  patch: (id: string, expected_version: number, changes: Partial<Pick<Recipe, "title" | "servings" | "description">>) =>
    req<Recipe>("PATCH", `/recipes/${id}`, { expected_version, ...changes }),
  remove: (id: string) => req<{ deleted: boolean }>("DELETE", `/recipes/${id}`),
  clarify: (id: string, clarification_id: string, answer: string, expected_version: number) =>
    req<Recipe>("POST", `/recipes/${id}/clarifications`, { clarification_id, answer, expected_version }),
  scale: (id: string, target_servings: number) =>
    req<{ factor: string; ingredients: ScaledIngredient[] }>("POST", `/recipes/${id}/scale`, { target_servings }),
};
