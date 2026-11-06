import { useState } from "react";
import { crispSections, labelOf } from "../notes";

/** What a point's "i" button shows on hover: each cited measurement with its value. */
function sourcesTitle(ids: string[], values: Map<string, string | null>): string {
  return ids
    .map((id) => {
      const value = values.get(id);
      return `${labelOf(id)}${value != null ? `: ${value.length > 120 ? value.slice(0, 120) + "…" : value}` : ""}`;
    })
    .join("\n");
}

/**
 * A finished note, crisp by default: a few short points per section, the lead
 * sentence in bold, and a small "i" on each point that shows (hover) and opens
 * (click) the evidence behind it. "Show full wording" gives the complete
 * sentences the model wrote. `values` has what each citation was checked against.
 */
export function Note({ text, values, onCite }: {
  text: string;
  values: Map<string, string | null>;
  onCite: (ids: string[]) => void;
}) {
  const [full, setFull] = useState(false);
  const sections = crispSections(text, full);
  const trimmed = crispSections(text, false).some((s) => s.hidden > 0 || s.points.some((p) => p.cut));

  return (
    <div className="prose">
      {sections.map((section, s) => (
        <div key={s}>
          {section.title && <h4>{section.title}</h4>}
          <ul className="points">
            {section.points.map((point, i) => (
              <li key={i} className={point.lead ? "lead" : ""}>
                {point.text}
                {point.ids.length > 0 && (
                  <button
                    className="src"
                    title={sourcesTitle(point.ids, values)}
                    aria-label={`Show the ${point.ids.length} source${point.ids.length === 1 ? "" : "s"} for this point`}
                    onClick={() => onCite(point.ids)}
                  >
                    i
                  </button>
                )}
              </li>
            ))}
          </ul>
        </div>
      ))}
      {(trimmed || full) && (
        <button className="link" onClick={() => setFull(!full)}>
          {full ? "Show the short version" : "Show full wording"}
        </button>
      )}
    </div>
  );
}

/** The same note while it is still being written: tags stay as typed. */
export function Streaming({ text }: { text: string }) {
  return <pre className="stream">{text}</pre>;
}
