import { useEffect, useState } from "react";
import { API_BASE } from "../api";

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

// Follows a research run over server-sent events. EventSource reconnects on its own and sends
// Last-Event-ID, so the server replays only what was missed.
export function ResearchCard({ runId, question, onOpenArtifact }: {
  runId: string;
  question: string;
  onOpenArtifact: (artifactId: string) => void;
}) {
  const [state, setState] = useState<State>({ stage: "starting", readers: [], grades: [] });

  useEffect(() => {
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
      onOpenArtifact(d.report_artifact_id);
      source.close();
    });
    on("failed", (d) => { setState((s) => ({ ...s, stage: "failed", error: d.error })); source.close(); });
    source.onerror = () => {
      if (source.readyState === EventSource.CLOSED) setState((s) => (s.stage === "done" ? s : { ...s, stage: "lost" }));
    };
    return () => source.close();
  }, [runId, onOpenArtifact]);

  const cancel = () => fetch(`${API_BASE}/api/v2/research/${runId}/cancel`, { method: "POST" });
  const finished = state.readers.filter((r) => r.status === "read" || r.status === "failed" || r.status === "reused").length;
  const label: Record<State["stage"], string> = {
    starting: "Starting research…", planning: "Planning which episodes to read…",
    reading: `Reading episodes (${finished}/${state.readers.length})`, writing: "Writing the report…",
    checking: "Checking citations and coverage…", done: "Research complete", failed: "Research failed",
    lost: "Lost connection to the run",
  };

  return (
    <div className="research" aria-live="polite">
      <div className="research-head">
        <span className={`dot ${state.stage === "done" ? "dot-ok" : state.stage === "failed" ? "dot-bad" : "dot-busy"}`} aria-hidden />
        <strong>{label[state.stage]}</strong>
        {!["done", "failed", "lost"].includes(state.stage) &&
          <button type="button" className="btn btn-small" onClick={cancel}>Cancel</button>}
      </div>
      <p className="research-q">{question}</p>
      {state.approach && <p className="muted small">{state.approach}</p>}
      {state.readers.length > 0 && (
        <ul className="readers">
          {state.readers.map((r) => (
            <li key={r.episode_id} className={`reader reader-${r.status}`}>
              <span className="reader-status">{r.status === "reused" ? "already read" : r.status}</span>
              <span className="reader-title">{r.title}</span>
              {r.status === "read" && <span className="muted small">
                {r.discussed ? `${r.findings} finding${r.findings === 1 ? "" : "s"}` : "not discussed"}</span>}
            </li>
          ))}
        </ul>
      )}
      {state.grades.map((g) => (
        <p key={g.revision} className="muted small">
          Check {g.revision + 1}: coverage {g.coverage}/5, faithfulness {g.faithfulness}/5,
          disagreements {g.disagreements}/5
          {g.citation_problems.length > 0 && `, ${g.citation_problems.length} citation problem(s)`}
          {g.passed ? " · passed" : state.done && g === state.grades.at(-1) ? " · saved as is" : " · revising"}
        </p>
      ))}
      {state.done && (
        <div className="research-done">
          <button type="button" className="btn btn-primary" onClick={() => onOpenArtifact(state.done!.report_artifact_id)}>
            Open “{state.done.title}”
          </button>
          <span className="muted small">${state.done.cost_usd.toFixed(2)}</span>
        </div>
      )}
      {state.error && <p className="error-text">{state.error}</p>}
    </div>
  );
}
