// Pure helpers for showing a research note: its summary, numbered citations and
// grouped evidence. The note is markdown with citation tags like [M:TCS:pe]
// (measurement) or [E:TCS:2026-10-03:1] (announcement); the engine stores the
// full ids, never the short aliases the model wrote with.

export const TAG = /\[((?:M|E):[^\]\s,]+)\]/g;
/** A run of adjacent tags, e.g. "[M:X:pe][M:X:roe] ", shown as one group of footnote numbers. */
export const TAG_RUN = /(?:\[(?:M|E):[^\]\s,]+\]\s*)+/g;

export interface Section {
  title: string;
  items: string[];
}

export function stripTags(text: string): string {
  return text.replace(TAG, "").replace(/\s+([.,;:!?])/g, "$1").replace(/\s{2,}/g, " ").trim();
}

/** "## Heading" starts a section; every following non-empty line is one item (a paragraph or bullet). */
export function parseSections(text: string): Section[] {
  const sections: Section[] = [];
  for (const raw of text.split(/\n+/)) {
    const line = raw.trim();
    if (!line) continue;
    if (line.startsWith("#")) {
      sections.push({ title: line.replace(/^#+\s*/, ""), items: [] });
    } else {
      if (sections.length === 0) sections.push({ title: "", items: [] });
      sections[sections.length - 1].items.push(line.replace(/^[-*]\s+/, ""));
    }
  }
  return sections;
}

/** The first sentence of a section, without citation tags, cut at a word if it is very long. */
export function firstSentence(items: string[], max = 240): string {
  const plain = stripTags(items[0] ?? "");
  const end = plain.search(/[.!?](\s|$)/);
  const sentence = end >= 0 ? plain.slice(0, end + 1) : plain;
  if (sentence.length <= max) return sentence;
  return sentence.slice(0, max).replace(/\s+\S*$/, "") + "…";
}

export interface Glance {
  bull?: string;
  bear?: string;
  watch?: string;
}

/**
 * The summary card: the opening sentence of "Why it could move", "Evidence
 * against" and "What to watch". The note is asked to open each section with a
 * sentence that stands alone. A note without those sections falls back to its
 * first sentence.
 */
export function glanceOf(thesis: string | null): Glance {
  if (!thesis) return {};
  const sections = parseSections(thesis);
  const pick = (re: RegExp) => {
    const section = sections.find((s) => re.test(s.title) && s.items.length > 0);
    return section ? firstSentence(section.items) : undefined;
  };
  const glance = { bull: pick(/why|move/i), bear: pick(/against|risk/i), watch: pick(/watch/i) };
  if (!glance.bull && !glance.bear && !glance.watch) {
    const first = sections.find((s) => s.items.length > 0);
    return first ? { bull: firstSentence(first.items) } : {};
  }
  return glance;
}

/** Footnote numbers in order of first appearance, so the same measurement keeps one number. */
export function refNumbers(thesis: string | null): Map<string, number> {
  const refs = new Map<string, number>();
  for (const match of (thesis ?? "").matchAll(TAG)) {
    if (!refs.has(match[1])) refs.set(match[1], refs.size + 1);
  }
  return refs;
}

const WORDS: Record<string, string> = {
  pe: "P/E", roe: "ROE", roce: "ROCE", sma: "DMA", dma: "DMA", ath: "all-time high", pct: "%", vs: "vs",
};

export function isAnnouncement(id: string): boolean {
  return id.startsWith("E:");
}

/** "M:ABC:return_6m_pct" -> "Return 6m (%)"; "E:ABC:2026-10-29:1" -> "ABC 2026-10-29". */
export function labelOf(id: string): string {
  if (isAnnouncement(id)) return id.split(":").slice(1, 3).join(" ");
  const tokens = id.split(":").slice(2).join(":").split("_");
  const unit = tokens[tokens.length - 1] === "pct";
  const words = (unit ? tokens.slice(0, -1) : tokens).map((t) => WORDS[t] ?? t);
  const text = words.join(" ").replace(/\s%\s/g, " % ") + (unit ? " (%)" : "");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export const GROUP_ORDER = [
  "Price & levels", "Trend", "Momentum", "Volume & delivery", "Valuation & fundamentals", "Sector & market", "Other",
  "Announcements",
] as const;

const GROUPS: [string, RegExp][] = [
  ["Sector & market", /^(sector_|pct_stocks_|nifty|market_(?!cap))/],
  ["Volume & delivery", /(volume|delivery|vol_)/],
  ["Valuation & fundamentals", /^(pe|roe|roce|debt|promoter|sales|profit|market_cap|eps|pledge|days_since_results)/],
  ["Trend", /(sma|dma|higher_low|base|stage|trend)/],
  ["Momentum", /^(return_|breakout|close_above|rsi)/],
  ["Price & levels", /^(close|down_from|high|low)/],
];

export function groupOf(id: string): string {
  if (isAnnouncement(id)) return "Announcements";
  const name = id.split(":").slice(2).join(":");
  return GROUPS.find(([, re]) => re.test(name))?.[0] ?? "Other";
}

// ---------- the crisp view of a note ----------
// The model writes a full note (about 300 words); the page shows a tightened
// version by default: at most a few points per section, each cut to a short line,
// with the lead sentence first. Nothing is lost: "Show full wording" restores the
// complete sentences, and every point links to the evidence behind it.

export const CRISP = { points: 3, causePoints: 2, words: 28, reviewWords: 180 } as const;

export interface Point {
  text: string;
  ids: string[]; // the measurements / announcements this sentence cites
  lead: boolean;
  cut: boolean; // the shown text is shorter than the sentence
}

export interface NoteSection {
  title: string;
  points: Point[];
  hidden: number; // sentences left out of this view
}

/**
 * Splits an item into sentences. Tags that follow the full stop ("... today. [M:X:pe] Next
 * one.") belong to the sentence before it, so they are moved in front of the stop first.
 */
export function sentencesOf(item: string): string[] {
  const out: string[] = [];
  const tidy = item
    .replace(/([.!?])\s*((?:\[(?:M|E):[^\]\s,]+\]\s*)+)/g, (_m, stop: string, tags: string) => ` ${tags.trim()}${stop} `)
    .replace(/\s{2,}/g, " ")
    .trim();
  for (const part of tidy.split(/(?<=[.!?])\s+/)) {
    if (out.length > 0 && stripTags(part) === "") out[out.length - 1] += " " + part;
    else out.push(part);
  }
  return out;
}

/** At most `maxWords` words, ending at a clause where one is near the end, else with an ellipsis. */
export function tighten(text: string, maxWords: number = CRISP.words): { text: string; cut: boolean } {
  const words = text.trim().split(/\s+/).filter(Boolean);
  if (words.length <= maxWords) return { text: words.join(" "), cut: false };
  const head = words.slice(0, maxWords).join(" ");
  const clause = Math.max(head.lastIndexOf(", "), head.lastIndexOf("; "), head.lastIndexOf(": "), head.lastIndexOf(" — "));
  if (clause > head.length * 0.5) return { text: head.slice(0, clause).replace(/[,;:—\s]+$/, "") + ".", cut: true };
  return { text: head.replace(/[,;:—\s]+$/, "") + "…", cut: true };
}

export function citedIds(sentence: string): string[] {
  return [...new Set([...sentence.matchAll(TAG)].map((m) => m[1]))];
}

export function crispSections(text: string | null, showAll = false): NoteSection[] {
  if (!text) return [];
  return parseSections(text)
    .filter((s) => s.items.length > 0)
    .map((section) => {
      const sentences = section.items.flatMap(sentencesOf);
      const limit = /cause/i.test(section.title) ? CRISP.causePoints : CRISP.points;
      const shown = showAll ? sentences : sentences.slice(0, limit);
      return {
        title: section.title,
        hidden: sentences.length - shown.length,
        points: shown.map((sentence, i) => {
          const plain = stripTags(sentence);
          const tight = showAll ? { text: plain, cut: false } : tighten(plain);
          return { text: tight.text, cut: tight.cut, ids: citedIds(sentence), lead: i === 0 };
        }),
      };
    });
}

/** The reviewer's unsupported claims, each tightened and the whole list kept within a word budget. */
export function capClaims(claims: string[], budget: number = CRISP.reviewWords): { shown: string[]; hidden: number } {
  const shown: string[] = [];
  let used = 0;
  for (const claim of claims) {
    const tight = tighten(claim, 30).text;
    const words = tight.split(/\s+/).length;
    if (shown.length > 0 && used + words > budget) break;
    shown.push(tight);
    used += words;
  }
  return { shown, hidden: claims.length - shown.length };
}
