export const rupees = (n: number | null | undefined) =>
  n == null ? "–" : "₹" + n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export const pct = (n: number | null | undefined, digits = 1) =>
  n == null ? "–" : `${n > 0 ? "+" : ""}${n.toFixed(digits)}%`;

export const MODE_LABEL = { swing: "Swing", recovery: "Recovery" } as const;

export const STATUS_LABEL: Record<string, string> = {
  open: "Open",
  win: "Win",
  loss: "Loss",
  timeout: "Time-out",
  no_data: "No data",
};

export const JOB_LABEL: Record<string, string> = {
  sync: "Sync Market Data",
  swing: "Find Swing Picks",
  recovery: "Find Recovery Picks",
  validate: "Check Past Picks",
};

/** "2026-10-16" -> days between that date and today (calendar days). */
export function daysOld(iso: string | null): number | null {
  if (!iso) return null;
  const then = new Date(iso + "T00:00:00");
  return Math.floor((Date.now() - then.getTime()) / 86_400_000);
}

export function nice(iso: string): string {
  return new Date(iso + (iso.length === 10 ? "T00:00:00" : "")).toLocaleDateString("en-IN", {
    day: "numeric", month: "short", year: "numeric",
  });
}
