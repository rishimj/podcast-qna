import { ArrowLeft, Download, ExternalLink, FileText, Loader2, Table2, X } from "lucide-react";
import { useEffect, useState } from "react";
import { episodeTitle, type Artifact, type Passage } from "../api";
import { EpisodeMeta } from "./Brand";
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

/** Caption transcripts break every few words. Join those lines, keeping blank-line paragraphs. */
const reflow = (text: string) => text.trim().split(/\n\s*\n/).map((p) => p.replace(/\s*\n\s*/g, " ")).join("\n\n");

export type PanelView =
  | { kind: "artifact"; id: string }
  | { kind: "passage"; passage: Passage | null; error?: string; from?: string };

export function ArtifactPanel({ artifacts, view, onSelect, onCite, onClose }: {
  artifacts: Artifact[];
  view: PanelView;
  onSelect: (id: string) => void;
  onCite: OnCite;
  onClose: () => void;
}) {
  const [versionPick, setVersionPick] = useState<Record<string, number>>({});
  const current = view.kind === "artifact" ? artifacts.find((a) => a.artifact_id === view.id) : undefined;

  useEffect(() => {
    const close = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", close);
    return () => document.removeEventListener("keydown", close);
  }, [onClose]);

  return (
    <aside aria-label="Documents and sources"
           className="fixed z-40 lg:z-20 inset-0 lg:left-auto lg:top-16 lg:w-[46vw] flex flex-col bg-ink-900 lg:bg-ink-900/80 backdrop-blur-xl lg:border-l border-white/[0.06]">
      <div className="flex-none flex items-center gap-2 pl-4 pr-3 h-14 border-b border-white/[0.05]">
        <div className="flex-1 min-w-0 flex gap-1 overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
          {view.kind === "passage" && !view.from && <span className="px-2 text-sm text-ink-400">Source</span>}
          {view.kind === "passage" && view.from && (
            <button type="button" onClick={() => onSelect(view.from!)} className="flex items-center gap-1.5 px-2 py-1.5 text-sm text-ink-400 hover:text-white transition-colors">
              <ArrowLeft className="w-4 h-4" /> Back to the document
            </button>
          )}
          {view.kind === "artifact" && artifacts.map((a) => {
            const Icon = a.kind === "table" ? Table2 : FileText;
            return (
              <button key={a.artifact_id} type="button" onClick={() => onSelect(a.artifact_id)} title={a.title}
                      className={`flex-none max-w-[200px] flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs transition-colors ${
                        current?.artifact_id === a.artifact_id ? "bg-amber-400/[0.12] text-amber-200" : "text-ink-400 hover:text-ink-100 hover:bg-white/[0.04]"}`}>
                <Icon className="w-3.5 h-3.5 shrink-0" /><span className="truncate">{a.title}</span>
              </button>
            );
          })}
        </div>
        <button type="button" className="icon-btn shrink-0" onClick={onClose} aria-label="Close panel"><X className="w-4 h-4" /></button>
      </div>

      {view.kind === "passage" && (
        <div className="flex-1 min-h-0 overflow-y-auto px-5 sm:px-8 py-7">
          {view.error && <p className="text-sm text-red-300">{view.error}</p>}
          {!view.passage && !view.error && <Loader2 className="w-5 h-5 animate-spin text-amber-400" aria-label="Loading" />}
          {view.passage && (
            <div className="animate-fade-up">
              <p className="text-[11px] uppercase tracking-[0.18em] text-amber-400/80 mb-1.5">From the transcript</p>
              <h2 className="font-display text-3xl leading-tight text-white">{episodeTitle(view.passage)}</h2>
              <EpisodeMeta show={view.passage.show} date={view.passage.published_on} className="text-sm text-ink-500 mt-1.5" />
              <blockquote className="mt-6 border-l-2 border-amber-400/40 pl-5 text-[15px] leading-relaxed text-ink-200 whitespace-pre-line">{reflow(view.passage.text)}</blockquote>
              {view.passage.source_url && /^https?:\/\//.test(view.passage.source_url) && (
                <a href={view.passage.source_url} target="_blank" rel="noreferrer noopener"
                   className="mt-6 inline-flex items-center gap-2 px-4 py-2 text-sm rounded-xl btn-ghost hover:text-amber-100">
                  <ExternalLink className="w-4 h-4" /> Open the episode
                </a>
              )}
            </div>
          )}
        </div>
      )}

      {current && (() => {
        const chosen = current.versions.find((v) => v.version === versionPick[current.artifact_id]) ?? current.versions[current.versions.length - 1];
        const { markdown, table } = chosen.content;
        // Reports usually open with their own title; don't show it twice.
        const body = markdown?.replace(/^\s*#\s+(.+)\n/, (line, heading: string) => (heading.trim() === current.title.trim() ? "" : line));
        return (
          <div key={current.artifact_id} className="flex-1 min-h-0 overflow-y-auto px-5 sm:px-8 py-7">
            <h2 className="font-display text-3xl sm:text-4xl leading-tight text-white text-balance">{current.title}</h2>
            <div className="flex items-center gap-2 mt-4 mb-6">
              <button type="button" className="flex items-center gap-2 px-3.5 py-1.5 text-xs rounded-lg btn-ghost hover:text-amber-100"
                      onClick={() => markdown !== undefined
                        ? download(`${current.title}.md`, markdown, "text/markdown")
                        : table && download(`${current.title}.csv`, toCsv(table), "text/csv")}>
                <Download className="w-3.5 h-3.5" /> Download
              </button>
              {current.versions.length > 1 && (
                <select value={chosen.version} aria-label="Version" className="px-2.5 py-1.5 text-xs rounded-lg btn-ghost"
                        onChange={(e) => setVersionPick({ ...versionPick, [current.artifact_id]: Number(e.target.value) })}>
                  {current.versions.map((v) => <option key={v.version} value={v.version} className="bg-ink-900">Version {v.version}</option>)}
                </select>
              )}
            </div>
            {body !== undefined && <Markdown text={body} onCite={onCite} />}
            {table && (
              <div className="data-table">
                <table>
                  <thead><tr>{table.columns.map((c, i) => <th key={i}>{c}</th>)}</tr></thead>
                  <tbody>{table.rows.map((row, i) => <tr key={i}>{row.map((v, j) => <td key={j}>{v ?? ""}</td>)}</tr>)}</tbody>
                </table>
              </div>
            )}
          </div>
        );
      })()}
    </aside>
  );
}
