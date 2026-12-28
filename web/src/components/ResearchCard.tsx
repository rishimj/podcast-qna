import { AlertCircle, BookOpen, Check, CheckCircle2, FileText, Loader2, X } from "lucide-react";
import { useEffect, useState } from "react";
import { API_BASE } from "../api";
import { Waveform } from "./Brand";
import { useEpisodeTitles } from "./Markdown";

type Reader = { episode_id: number; title: string; status: "queued" | "reading" | "read" | "failed" | "reused";
  discussed?: boolean; findings?: number };
type Grade = { revision: number; coverage: number; faithfulness: number; disagreements: number;
  citation_problems: string[]; passed: boolean };
type Done = { report_artifact_id: string; table_artifact_ids: string[]; title: string; revisions: number;
  cost_usd: number; unresolved_problems: string[] };

type State = {
  stage: "starting" | "planning" | "reading" | "writing" | "checking" | "done" | "failed" | "lost";
  approach?: string;
  readers: Reader[];
  grades: Grade[];
  done?: Done;
  error?: string;
};

const EMPTY: State = { stage: "starting", readers: [], grades: [] };

const STAGES = [
  { key: "planning", label: "Plan" },
  { key: "reading", label: "Read" },
  { key: "writing", label: "Write" },
  { key: "checking", label: "Check" },
] as const;

// Follows a research run over server-sent events. EventSource reconnects on its own and sends
// Last-Event-ID, so the server replays only what was missed.
export function ResearchCard({ runId, question, onOpenArtifact }: {
  runId: string;
  question: string;
  onOpenArtifact: (artifactId: string, automatic?: boolean) => void;
}) {
  const [state, setState] = useState<State>(EMPTY);
  const titles = useEpisodeTitles();
  const [cancelling, setCancelling] = useState(false);

  useEffect(() => {
    setState(EMPTY); // a new stream replays the run from its first event
    const source = new EventSource(`${API_BASE}/api/v2/research/${runId}/events`);
    const on = (kind: string, handle: (data: any) => void) =>
      source.addEventListener(kind, (e) => handle(JSON.parse((e as MessageEvent).data)));

    on("started", () => setState((s) => ({ ...s, stage: "planning" })));
    on("plan", (d) => setState((s) => ({
      ...s, stage: "reading", approach: d.approach,
      readers: d.episodes.map((e: { episode_id: number; title: string; reused: boolean }) => ({
        episode_id: e.episode_id, title: e.title, status: e.reused ? "reused" : "queued" })),
    })));
    on("reader", (d) => setState((s) => ({
      ...s, readers: s.readers.map((r) => r.episode_id === d.episode_id
        ? { ...r, status: d.status, discussed: d.discussed, findings: d.findings } : r),
    })));
    on("writing", () => setState((s) => ({ ...s, stage: "writing" })));
    on("grade", (d) => setState((s) => ({ ...s, stage: "checking", grades: [...s.grades, d] })));
    on("done", (d) => {
      setState((s) => ({ ...s, stage: "done", done: d }));
      onOpenArtifact(d.report_artifact_id, true);
      source.close();
    });
    on("failed", (d) => { setState((s) => ({ ...s, stage: "failed", error: d.error })); source.close(); });
    source.onerror = () => {
      if (source.readyState === EventSource.CLOSED) setState((s) => (s.stage === "done" ? s : { ...s, stage: "lost" }));
    };
    return () => source.close();
  }, [runId, onOpenArtifact]);

  const cancel = () => {
    setCancelling(true);
    fetch(`${API_BASE}/api/v2/research/${runId}/cancel`, { method: "POST" })
      .then((r) => { if (!r.ok) setCancelling(false); }).catch(() => setCancelling(false));
  };

  const over = state.stage === "done" || state.stage === "failed" || state.stage === "lost";
  const finished = state.readers.filter((r) => r.status === "read" || r.status === "failed" || r.status === "reused").length;
  const label: Record<State["stage"], string> = {
    starting: "Starting…", planning: "Choosing which episodes to read…",
    reading: `Reading ${state.readers.length} episodes · ${finished} done`, writing: "Writing the report…",
    checking: "Checking every quote and claim…", done: "Research complete", failed: "Research stopped",
    lost: "Lost the connection to this run",
  };
  const step = state.stage === "done" ? STAGES.length : STAGES.findIndex((s) => s.key === state.stage);

  return (
    <section aria-label="Research run" className="relative overflow-hidden my-3 rounded-3xl glass p-5 sm:p-6">
      <div className="absolute -top-24 -right-16 w-64 h-64 rounded-full bg-amber-500/10 blur-3xl pointer-events-none" />
      <div className="relative">
        <div className="flex items-center gap-3">
          {state.stage === "done" ? <CheckCircle2 className="w-5 h-5 text-amber-400" />
            : over ? <AlertCircle className="w-5 h-5 text-red-400" />
            : <Waveform bars={4} className="h-4 text-amber-400" />}
          <p className="flex-1 text-sm font-medium text-ink-100" aria-live="polite">{label[state.stage]}</p>
          {!over && (
            <button type="button" onClick={cancel} disabled={cancelling} className="px-3 py-1 text-xs rounded-lg btn-ghost">
              {cancelling ? "Stopping…" : "Stop"}
            </button>
          )}
        </div>

        <p className="font-display text-2xl leading-snug text-white mt-4">{question}</p>
        {state.approach && <p className="text-sm text-ink-400 mt-2 leading-relaxed">{state.approach}</p>}

        {state.stage !== "failed" && state.stage !== "lost" && (
          <ol className="grid grid-cols-4 gap-2 mt-5">
            {STAGES.map((s, i) => (
              <li key={s.key}>
                <div className={`h-1 rounded-full ${i < step ? "bg-gradient-to-r from-amber-300 to-amber-500" : i === step ? "bg-amber-400/50 animate-pulse" : "bg-white/[0.07]"}`} />
                <span className={`block mt-1.5 text-[11px] uppercase tracking-wider ${i <= step ? "text-amber-200/80" : "text-ink-500"}`}>{s.label}</span>
              </li>
            ))}
          </ol>
        )}

        {state.readers.length > 0 && (
          <details className="mt-4" open={!over}>
            <summary className="cursor-pointer text-xs text-ink-500 hover:text-ink-300 transition-colors">Episodes ({state.readers.length})</summary>
            <ul className="mt-2 max-h-72 overflow-y-auto pr-1">
              {state.readers.map((r) => (
                <li key={r.episode_id} className="flex items-center gap-2.5 py-1.5 text-[13px]">
                  <ReaderIcon status={r.status} />
                  <span className={`flex-1 min-w-0 truncate ${r.status === "queued" ? "text-ink-500" : "text-ink-200"}`}>{titles?.get(r.episode_id) ?? r.title}</span>
                  <span className={`shrink-0 text-xs ${r.status === "failed" ? "text-red-300" : r.findings ? "text-amber-300/80" : "text-ink-500"}`}>{readerNote(r)}</span>
                </li>
              ))}
            </ul>
          </details>
        )}

        {state.grades.length > 0 && (
          <ul className="mt-3 space-y-1 text-xs text-ink-500">
            {state.grades.map((g) => (
              <li key={g.revision}>
                Check {g.revision + 1}: coverage {g.coverage}/5, faithfulness {g.faithfulness}/5, disagreements {g.disagreements}/5
                {g.citation_problems.length > 0 && `, ${g.citation_problems.length} ${g.citation_problems.length === 1 ? "quote" : "quotes"} to fix`}
                {g.passed ? " · passed" : state.done && g === state.grades.at(-1) ? " · saved as is" : " · revising"}
              </li>
            ))}
          </ul>
        )}

        {state.done && (
          <button type="button" onClick={() => onOpenArtifact(state.done!.report_artifact_id)}
                  className="mt-5 px-4 py-2.5 text-sm rounded-xl btn-accent inline-flex items-center gap-2">
            <FileText className="w-4 h-4" /> Read the report
          </button>
        )}
        {state.error && <p className="mt-3 text-sm text-red-300">{state.error}</p>}
      </div>
    </section>
  );
}

function ReaderIcon({ status }: { status: Reader["status"] }) {
  if (status === "reading") return <Loader2 className="w-3.5 h-3.5 shrink-0 animate-spin text-amber-400" />;
  if (status === "failed") return <X className="w-3.5 h-3.5 shrink-0 text-red-400" />;
  if (status === "queued") return <BookOpen className="w-3.5 h-3.5 shrink-0 text-ink-600" />;
  return <Check className="w-3.5 h-3.5 shrink-0 text-amber-400/70" />;
}

function readerNote(r: Reader): string {
  switch (r.status) {
    case "read": return r.discussed ? `${r.findings} finding${r.findings === 1 ? "" : "s"}` : "not discussed";
    case "reused": return "read earlier";
    case "failed": return "couldn't read";
    case "reading": return "reading";
    default: return "";
  }
}
