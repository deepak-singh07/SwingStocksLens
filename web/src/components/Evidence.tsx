import { GROUP_ORDER, groupOf, isAnnouncement, labelOf } from "../notes";

/**
 * Every number and announcement the note cites, once each, grouped by kind and
 * numbered. Collapsed until asked for; clicking the "i" on a point in the note
 * opens it and highlights the rows behind that point.
 */
export function Evidence({ refs, values, active, open, onToggle }: {
  refs: Map<string, number>;
  values: Map<string, string | null>;
  active: string[];
  open: boolean;
  onToggle: (open: boolean) => void;
}) {
  const groups = new Map<string, [string, number][]>();
  for (const [id, n] of refs) {
    const group = groupOf(id);
    groups.set(group, [...(groups.get(group) ?? []), [id, n]]);
  }
  const numbers = [...refs.keys()].filter((id) => !isAnnouncement(id)).length;
  const news = refs.size - numbers;

  return (
    <details className="panel" open={open} onToggle={(e) => onToggle((e.target as HTMLDetailsElement).open)}>
      <summary>
        <b>Evidence</b>{" "}
        <span className="muted">
          {numbers} measurement{numbers === 1 ? "" : "s"}{news > 0 ? `, ${news} announcement${news === 1 ? "" : "s"}` : ""} cited
        </span>
      </summary>
      {GROUP_ORDER.filter((g) => groups.has(g)).map((group) => (
        <div className="evidence-group" key={group}>
          <h4>{group}</h4>
          <table className="evidence">
            <tbody>
              {groups.get(group)!.map(([id, n]) => (
                <tr key={id} id={`ref-${n}`} className={active.includes(id) ? "flash" : ""}>
                  <td className="ref">{n}</td>
                  <td>{labelOf(id)}</td>
                  <td className={isAnnouncement(id) ? "wrap" : "num"}>{values.get(id) ?? "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
    </details>
  );
}
