import type { UIMessage } from "ai";
import { getToolOrDynamicToolName, isToolUIPart } from "ai";
import { Check, ChevronRight, Loader2, X } from "lucide-react";
import { useEpisodeTitles } from "./Markdown";

type Part = UIMessage["parts"][number];
export type ToolPart = Extract<Part, { toolCallId: string }>;

const LABELS: Record<string, string> = {
  search_library: "Searched the library",
  search_episode: "Searched an episode",
  read_passage: "Read a passage",
  read_transcript: "Read a transcript",
  grep_transcript: "Looked for exact text",
  get_episode_info: "Looked up an episode",
  list_episodes: "Browsed the catalog",
  create_artifact: "Created an artifact",
  update_artifact: "Updated an artifact",
  read_artifact: "Read an artifact",
  start_research: "Started research",
  save_to_notion: "Save to Notion",
  email_summary: "Send email",
};

const NEEDS_APPROVAL = new Set(["save_to_notion", "email_summary"]);

function brief(input: unknown, titles: Map<number, string> | null): string {
  if (!input || typeof input !== "object") return "";
  const value = input as Record<string, unknown>;
  const shown = value.query ?? value.pattern ?? value.title ?? value.subject
    ?? (value.episode_id !== undefined ? titles?.get(Number(value.episode_id)) ?? `episode ${value.episode_id}` : undefined);
  return shown === undefined ? "" : String(shown);
}

export function isTool(part: Part): part is ToolPart {
  return isToolUIPart(part);
}

const isRunning = (part: ToolPart) => part.state === "input-streaming" || part.state === "input-available";

function ToolRow({ part }: { part: ToolPart }) {
  const titles = useEpisodeTitles();
  const name = getToolOrDynamicToolName(part);
  const failed = part.state === "output-error" || part.state === "output-denied";
  return (
    <li className="flex items-center gap-2.5 text-[13px] py-1 min-w-0">
      {isRunning(part) ? <Loader2 className="w-3.5 h-3.5 shrink-0 animate-spin text-amber-400" />
        : failed ? <X className="w-3.5 h-3.5 shrink-0 text-red-400" />
        : <Check className="w-3.5 h-3.5 shrink-0 text-amber-400/70" />}
      <span className="shrink-0 text-ink-300">{LABELS[name] ?? name}</span>
      <span className="truncate text-ink-500">{brief(part.input, titles)}</span>
      {part.state === "output-denied" && <span className="shrink-0 text-red-300">declined</span>}
      {part.state === "output-error" && <span className="truncate text-red-300">{String(part.errorText ?? "failed")}</span>}
    </li>
  );
}

/** The agent's steps: listed while it works, folded into one line once it moves on. */
export function ToolSteps({ parts, live }: { parts: ToolPart[]; live: boolean }) {
  if (live) return <ul className="my-2">{parts.map((p) => <ToolRow key={p.toolCallId} part={p} />)}</ul>;
  return (
    <details className="group/steps my-2">
      <summary className="inline-flex items-center gap-1.5 cursor-pointer list-none [&::-webkit-details-marker]:hidden text-[13px] text-ink-500 hover:text-ink-300 transition-colors">
        <ChevronRight className="w-3.5 h-3.5 transition-transform group-open/steps:rotate-90" />
        {parts.length === 1 ? LABELS[getToolOrDynamicToolName(parts[0])] ?? "1 step" : `Took ${parts.length} steps`}
      </summary>
      <ul className="mt-1 ml-1.5 pl-3.5 border-l border-white/[0.07]">{parts.map((p) => <ToolRow key={p.toolCallId} part={p} />)}</ul>
    </details>
  );
}

export function ApprovalCard({ part, onRespond }: {
  part: ToolPart;
  onRespond: (approvalId: string, approved: boolean) => void;
}) {
  const name = getToolOrDynamicToolName(part);
  const input = (part.input ?? {}) as Record<string, string>;
  const approvalId = part.approval?.id ?? part.toolCallId;
  return (
    <div role="group" aria-label={`Approve: ${LABELS[name] ?? name}`} className="my-3 p-5 rounded-2xl glass border-amber-400/25">
      <p className="text-[11px] uppercase tracking-[0.14em] text-amber-400/80">{LABELS[name] ?? name} · needs your approval</p>
      <p className="mt-1.5 font-medium text-white">{input.title ?? input.subject}</p>
      <pre className="mt-3 max-h-48 overflow-y-auto whitespace-pre-wrap font-sans text-sm leading-relaxed text-ink-300 rounded-xl bg-ink-950/60 border border-white/[0.06] p-4">{input.markdown}</pre>
      <div className="flex gap-2 mt-4">
        <button type="button" className="px-4 py-2 text-sm rounded-xl btn-accent" onClick={() => onRespond(approvalId, true)}>Approve</button>
        <button type="button" className="px-4 py-2 text-sm rounded-xl btn-ghost" onClick={() => onRespond(approvalId, false)}>Decline</button>
      </div>
    </div>
  );
}

export function wantsApproval(part: ToolPart): boolean {
  return part.state === "approval-requested" && NEEDS_APPROVAL.has(getToolOrDynamicToolName(part));
}

export function artifactFromTool(part: ToolPart): string | null {
  const name = getToolOrDynamicToolName(part);
  if ((name === "create_artifact" || name === "update_artifact") && part.state === "output-available") {
    const output = part.output as { artifact_id?: string } | undefined;
    return output?.artifact_id ?? null;
  }
  return null;
}

export function researchRun(part: ToolPart): { run_id: string; question: string } | null {
  if (getToolOrDynamicToolName(part) !== "start_research" || part.state !== "output-available") return null;
  const output = part.output as { run_id?: string; question?: string } | undefined;
  return output?.run_id ? { run_id: output.run_id, question: output.question ?? "" } : null;
}
