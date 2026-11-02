import type { ChartPoint, JobEventName, PickDetail, PickSummary, RunDetail, RunSummary, Started, Status } from "./types";

/** Spring Boot answers problems as {"message": "..."}; show that, not a status code. */
async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, init);
  } catch {
    throw new Error("Can't reach the app server. Is it running?");
  }
  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    try {
      const body = await response.json();
      if (body?.message) message = body.message;
    } catch {
      // not JSON: keep the generic message
    }
    throw new Error(message);
  }
  return response.json() as Promise<T>;
}

const post = <T,>(path: string, body?: unknown) =>
  request<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });

export const api = {
  status: () => request<Status>("/api/status"),
  sync: () => post<{ jobId: number }>("/api/data/sync"),
  findSwing: () => post<Started>("/api/picks/swing"),
  findRecovery: () => post<Started>("/api/picks/recovery"),
  checkPast: () => post<Started>("/api/picks/validate"),
  runs: () => request<RunSummary[]>("/api/runs"),
  run: (id: number) => request<RunDetail>(`/api/runs/${id}`),
  picks: (status?: string) => request<PickSummary[]>(`/api/picks${status ? `?status=${status}` : ""}`),
  pick: (id: number) => request<PickDetail>(`/api/picks/${id}`),
  feedback: (id: number, rating: number) => post<{ rating: number }>(`/api/picks/${id}/feedback`, { rating }),
  chart: (symbol: string, days = 250) =>
    request<{ symbol: string; points: ChartPoint[] }>(`/api/stocks/${encodeURIComponent(symbol)}/chart?days=${days}`),
};

const EVENTS: JobEventName[] = [
  "progress", "shortlist_ready", "step_start", "text", "text_reset", "pick_ready", "judge_score", "error", "done",
];

/**
 * Follows one job. The server replays everything from the start, so opening
 * this late (or after a refresh) still shows the whole story. Returns a
 * function that stops listening.
 */
export function followJob(jobId: number, onEvent: (name: JobEventName, data: any) => void): () => void {
  const source = new EventSource(`/api/jobs/${jobId}/stream`);
  for (const name of EVENTS) {
    source.addEventListener(name, (e) => {
      const data = JSON.parse((e as MessageEvent).data);
      onEvent(name, data);
      // done, or a fatal error, ends the stream: stop the browser's auto-reconnect.
      if (name === "done" || (name === "error" && data.fatal)) source.close();
    });
  }
  source.onerror = () => {
    // A closed stream also lands here; only report a drop if we never finished.
    if (source.readyState === EventSource.CLOSED) return;
    // The browser reconnects by itself and the server replays the job from its first
    // event, so the panel starts over rather than showing everything twice.
    onEvent("reconnecting", {});
  };
  return () => source.close();
}
