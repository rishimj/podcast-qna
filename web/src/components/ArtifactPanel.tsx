import { useState } from "react";
import type { Artifact, Passage } from "../api";
import { Markdown, type OnCite } from "./Markdown";

function toCsv(table: NonNullable<Artifact["versions"][number]["content"]["table"]>): string {
  const cell = (v: unknown) => {
    const s = v === null || v === undefined ? "" : String(v);
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  return [table.columns, ...table.rows].map((row) => row.map(cell).join(",")).join("\n");
}

function download(filename: string, body: string, type: string) {
  const url = URL.createObjectURL(new Blob([body], { type }));
  const link = Object.assign(document.createElement("a"), { href: url, download: filename });
  link.click();
  URL.revokeObjectURL(url);
}

export type PanelView = { kind: "artifact"; id: string } | { kind: "passage"; passage: Passage | null; error?: string };

export function ArtifactPanel({ artifacts, view, onSelect, onCite, onClose }: {
  artifacts: Artifact[];
  view: PanelView | null;
  onSelect: (id: string) => void;
  onCite: OnCite;
  onClose: () => void;
}) {
  const [versionPick, setVersionPick] = useState<Record<string, number>>({});
  const current = view?.kind === "artifact" ? artifacts.find((a) => a.artifact_id === view.id) : undefined;

  return (
    <aside className="panel" aria-label="Artifacts">
      <div className="panel-tabs">
        {artifacts.map((a) => (
          <button key={a.artifact_id} type="button" onClick={() => onSelect(a.artifact_id)}
                  className={`tab ${current?.artifact_id === a.artifact_id ? "tab-on" : ""}`}>{a.title}</button>
        ))}
        <button type="button" className="icon-btn panel-close" onClick={onClose} aria-label="Close panel">×</button>
      </div>

      {view?.kind === "passage" && (
        <div className="panel-body">
          {view.error && <p className="error-text">{view.error}</p>}
          {!view.passage && !view.error && <p className="muted">Loading passage…</p>}
          {view.passage && (
            <>
              <h2 className="panel-title">{view.passage.title}</h2>
              <p className="muted">{view.passage.show ?? "Unknown show"} · {view.passage.published_on ?? "no date"}
                {" · "}passage {view.passage.chunk_index}
                {view.passage.source_url && <> · <a href={view.passage.source_url} target="_blank" rel="noreferrer noopener">source</a></>}
              </p>
              <blockquote className="passage">{view.passage.text}</blockquote>
            </>
          )}
        </div>
      )}

      {current && (() => {
        const latest = current.versions[current.versions.length - 1];
        const chosen = current.versions.find((v) => v.version === versionPick[current.artifact_id]) ?? latest;
        const { markdown, table } = chosen.content;
        return (
          <div className="panel-body">
            <div className="panel-toolbar">
              <h2 className="panel-title">{current.title}</h2>
              {current.versions.length > 1 && (
                <select className="input select" value={chosen.version} aria-label="Version"
                        onChange={(e) => setVersionPick({ ...versionPick, [current.artifact_id]: Number(e.target.value) })}>
                  {current.versions.map((v) => <option key={v.version} value={v.version}>v{v.version}</option>)}
                </select>
              )}
              <button type="button" className="btn" onClick={() => markdown !== undefined
                ? download(`${current.title}.md`, markdown, "text/markdown")
                : table && download(`${current.title}.csv`, toCsv(table), "text/csv")}>
                Download
              </button>
            </div>
            {markdown !== undefined && <Markdown text={markdown} onCite={onCite} />}
            {table && (
              <div className="table-wrap">
                <table>
                  <thead><tr>{table.columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
                  <tbody>{table.rows.map((row, i) => (
                    <tr key={i}>{row.map((v, j) => <td key={j}>{v ?? ""}</td>)}</tr>
                  ))}</tbody>
                </table>
              </div>
            )}
          </div>
        );
      })()}
    </aside>
  );
}
