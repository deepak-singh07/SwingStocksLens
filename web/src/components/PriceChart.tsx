import { useEffect, useState } from "react";
import { api } from "../api";
import type { ChartPoint } from "../types";
import { rupees } from "../format";

interface Props {
  symbol: string;
  entry: number;
  target: number;
  stop: number;
  pickDate: string;
}

const W = 760;
const H = 300;
const PAD = { left: 56, right: 12, top: 12, bottom: 24 };

/** Close line with the 50 and 200 day averages, and the pick's entry /
 * target / stop drawn as levels. Plain SVG: no charting library needed. */
export function PriceChart({ symbol, entry, target, stop, pickDate }: Props) {
  const [points, setPoints] = useState<ChartPoint[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setPoints(null);
    api.chart(symbol).then((c) => setPoints(c.points)).catch((e) => setError(e.message));
  }, [symbol]);

  if (error) return <p className="muted">Chart unavailable: {error}</p>;
  if (!points) return <p className="muted">Loading chart…</p>;
  if (points.length < 2) return <p className="muted">Not enough price history to draw a chart.</p>;

  const values = points.flatMap((p) => [p.close, p.ma50, p.ma200].filter((v): v is number => v != null));
  values.push(entry, target, stop);
  const lo = Math.min(...values), hi = Math.max(...values);
  const x = (i: number) => PAD.left + (i / (points.length - 1)) * (W - PAD.left - PAD.right);
  const y = (v: number) => PAD.top + (1 - (v - lo) / (hi - lo || 1)) * (H - PAD.top - PAD.bottom);

  const line = (pick: (p: ChartPoint) => number | null) => {
    let d = "", pen = false;
    points.forEach((p, i) => {
      const v = pick(p);
      if (v == null) { pen = false; return; }
      d += `${pen ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`;
      pen = true;
    });
    return d;
  };

  const ticks = Array.from({ length: 5 }, (_, i) => lo + ((hi - lo) * i) / 4);
  const pickIndex = points.findIndex((p) => p.date >= pickDate);
  const levels = [
    { v: target, cls: "lv-target", label: "Target" },
    { v: entry, cls: "lv-entry", label: "Entry" },
    { v: stop, cls: "lv-stop", label: "Stop" },
  ];

  return (
    <div>
      <svg viewBox={`0 0 ${W} ${H}`} className="chart" role="img" aria-label={`${symbol} price chart`}>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={PAD.left} x2={W - PAD.right} y1={y(t)} y2={y(t)} className="grid" />
            <text x={PAD.left - 6} y={y(t) + 4} textAnchor="end" className="axis">{t.toFixed(0)}</text>
          </g>
        ))}
        {levels.map((l) => (
          <g key={l.label}>
            <line x1={PAD.left} x2={W - PAD.right} y1={y(l.v)} y2={y(l.v)} className={`level ${l.cls}`} />
            <text x={PAD.left + 4} y={y(l.v) - 3} className={`level-label ${l.cls}`}>
              {l.label} {rupees(l.v)}
            </text>
          </g>
        ))}
        {pickIndex >= 0 && <line x1={x(pickIndex)} x2={x(pickIndex)} y1={PAD.top} y2={H - PAD.bottom} className="pick-day" />}
        <path d={line((p) => p.ma200)} className="ma200" fill="none" />
        <path d={line((p) => p.ma50)} className="ma50" fill="none" />
        <path d={line((p) => p.close)} className="close-line" fill="none" />
        <text x={PAD.left} y={H - 6} className="axis">{points[0].date}</text>
        <text x={W - PAD.right} y={H - 6} textAnchor="end" className="axis">{points[points.length - 1].date}</text>
      </svg>
      <div className="legend">
        <span><i className="sw close-line" /> Close</span>
        <span><i className="sw ma50" /> 50-day average</span>
        <span><i className="sw ma200" /> 200-day average</span>
        <span><i className="sw pick-day" /> Pick day</span>
      </div>
    </div>
  );
}
