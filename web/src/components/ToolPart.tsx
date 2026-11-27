import type { UIMessage } from "ai";
import { getToolOrDynamicToolName, isToolUIPart } from "ai";

type Part = UIMessage["parts"][number];
type ToolPart = Extract<Part, { toolCallId: string }>;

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

function brief(input: unknown): string {
  if (!input || typeof input !== "object") return "";
  const value = input as Record<string, unknown>;
  const shown = value.query ?? value.pattern ?? value.title ?? value.subject
    ?? (value.episode_id !== undefined ? `episode ${value.episode_id}` : undefined);
  return shown === undefined ? "" : String(shown);
}

export function isTool(part: Part): part is ToolPart {
  return isToolUIPart(part);
}

export function ToolRow({ part }: { part: ToolPart }) {
  const name = getToolOrDynamicToolName(part);
  const failed = part.state === "output-error" || part.state === "output-denied";
  const running = part.state === "input-streaming" || part.state === "input-available";
  return (
    <div className={`tool ${failed ? "tool-failed" : ""}`}>
      <span className={`dot ${running ? "dot-busy" : failed ? "dot-bad" : "dot-ok"}`} aria-hidden />
      <span className="tool-name">{LABELS[name] ?? name}</span>
      <span className="tool-arg">{brief(part.input)}</span>
      {part.state === "output-denied" && <span className="tool-note">declined</span>}
      {part.state === "output-error" && <span className="tool-note">{String(part.errorText ?? "failed")}</span>}
    </div>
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
    <div className="approval" role="group" aria-label={`Approve ${LABELS[name] ?? name}`}>
      <div className="approval-head">
        <strong>{LABELS[name] ?? name}</strong>
        <span className="approval-sub">needs your approval</span>
      </div>
      <div className="approval-title">{input.title ?? input.subject}</div>
      <pre className="approval-body">{input.markdown}</pre>
      <div className="approval-actions">
        <button type="button" className="btn btn-primary" onClick={() => onRespond(approvalId, true)}>Approve</button>
        <button type="button" className="btn" onClick={() => onRespond(approvalId, false)}>Decline</button>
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
