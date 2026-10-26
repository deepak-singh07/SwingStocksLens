import type { Cite } from "../types";

const TAG = /\[((?:M|E):[^\]\s,]+)\]/g;

/** A cited number or announcement: shows what it is, and the value on hover. */
export function Chip({ id, value }: { id: string; value?: string | null }) {
  const isAnnouncement = id.startsWith("E:");
  const label = isAnnouncement ? id.split(":").slice(1, 3).join(" ") : id.split(":").slice(2).join(":");
  const title = value != null ? `${id}\n${value}` : id;
  return (
    <span className={`chip ${isAnnouncement ? "chip-news" : "chip-num"}`} title={title}>
      {label}
      {!isAnnouncement && value != null && <b>{value}</b>}
    </span>
  );
}

function inline(text: string, values: Map<string, string | null>, key: string) {
  const parts: React.ReactNode[] = [];
  let last = 0;
  for (const match of text.matchAll(TAG)) {
    if (match.index! > last) parts.push(text.slice(last, match.index));
    parts.push(<Chip key={`${key}-${match.index}`} id={match[1]} value={values.get(match[1])} />);
    last = match.index! + match[0].length;
  }
  if (last < text.length) parts.push(text.slice(last));
  return parts;
}

/**
 * The thesis is plain markdown with citation tags like [M:TCS:pe]. Only
 * headings and paragraphs are used, so a tiny renderer is enough; tags turn
 * into evidence chips carrying the value the note was checked against.
 */
export function Markdown({ text, cites }: { text: string; cites: Cite[] }) {
  const values = new Map(cites.map((c) => [c.id, c.value]));
  return (
    <div className="prose">
      {text.split(/\n+/).map((line, i) => {
        const t = line.trim();
        if (!t) return null;
        if (t.startsWith("#")) return <h4 key={i}>{t.replace(/^#+\s*/, "")}</h4>;
        const body = t.replace(/^[-*]\s+/, "");
        return <p key={i}>{inline(body, values, String(i))}</p>;
      })}
    </div>
  );
}

/** The same note while it is still being written: tags stay as typed. */
export function Streaming({ text }: { text: string }) {
  return <pre className="stream">{text}</pre>;
}
