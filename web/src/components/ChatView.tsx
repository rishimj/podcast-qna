import { useChat } from "@ai-sdk/react";
import { DefaultChatTransport, lastAssistantMessageIsCompleteWithApprovalResponses, type UIMessage } from "ai";
import { useEffect, useMemo, useRef, useState } from "react";
import { API_BASE, local, type EpisodeRef } from "../api";
import { EpisodePicker } from "./EpisodePicker";
import { Markdown, type OnCite } from "./Markdown";
import { ResearchCard } from "./ResearchCard";
import { ApprovalCard, artifactFromTool, isTool, researchRun, ToolRow, wantsApproval } from "./ToolPart";

const SUGGESTIONS = [
  "What are the main arguments in my most recent episode?",
  "Which guests talked about AI coding agents? Quote them.",
  "Make a table of the episodes I saved from Dwarkesh Podcast.",
];

export function ChatView({ conversationId, initialMessages, onTurnDone, onArtifact, onCite }: {
  conversationId: string;
  initialMessages: UIMessage[];
  onTurnDone: () => void;
  onArtifact: (artifactId: string) => void;
  onCite: OnCite;
}) {
  const [pinned, setPinned] = useState<EpisodeRef[]>(() => local.get(`pinned:${conversationId}`, []));
  const [email, setEmail] = useState<string>(() => local.get("email", ""));
  const [draft, setDraft] = useState("");
  const [picking, setPicking] = useState(false);
  const pinnedRef = useRef(pinned);
  const emailRef = useRef(email);
  pinnedRef.current = pinned;
  emailRef.current = email;

  useEffect(() => { local.set(`pinned:${conversationId}`, pinned); }, [conversationId, pinned]);
  useEffect(() => { local.set("email", email); }, [email]);

  const transport = useMemo(() => new DefaultChatTransport<UIMessage>({
    api: `${API_BASE}/api/v2/chat`,
    // The server keeps history, so only the newest message goes up, plus this chat's context.
    prepareSendMessagesRequest: ({ id, messages, trigger, messageId }) => ({
      body: {
        id, trigger, messageId,
        messages: messages.slice(-1).map(onlyWhatServerNeeds),
        pinned_episode_ids: pinnedRef.current.map((e) => e.episode_id),
        email_to: emailRef.current.trim() || undefined,
      },
    }),
  }), []);

  const { messages, sendMessage, status, stop, error, addToolApprovalResponse, clearError } = useChat({
    id: conversationId,
    messages: initialMessages,
    transport,
    sendAutomaticallyWhen: lastAssistantMessageIsCompleteWithApprovalResponses,
    onFinish: () => onTurnDone(),
  });

  const seenArtifacts = useRef(new Set<string>());
  useEffect(() => {
    for (const message of messages) {
      for (const part of message.parts) {
        if (!isTool(part)) continue;
        const id = artifactFromTool(part);
        if (id && !seenArtifacts.current.has(`${message.id}:${part.toolCallId}`)) {
          seenArtifacts.current.add(`${message.id}:${part.toolCallId}`);
          if (status !== "ready" || message === messages[messages.length - 1]) onArtifact(id);
        }
      }
    }
  }, [messages, status, onArtifact]);

  const bottom = useRef<HTMLDivElement>(null);
  // Braces matter: scrollIntoView can return a Promise, and an effect may only return a cleanup.
  useEffect(() => { void bottom.current?.scrollIntoView({ block: "end" }); }, [messages]);

  const busy = status === "submitted" || status === "streaming";
  const send = (text: string) => {
    if (!text.trim() || busy) return;
    clearError();
    sendMessage({ text: text.trim() });
    setDraft("");
  };

  return (
    <section className="chat" aria-label="Chat">
      <div className="messages">
        {messages.length === 0 && (
          <div className="empty">
            <h1>Ask your podcast library</h1>
            <p className="muted">Answers quote the transcripts and link to the exact passage.</p>
            <div className="suggestions">
              {SUGGESTIONS.map((s) => <button key={s} type="button" className="suggestion" onClick={() => send(s)}>{s}</button>)}
            </div>
          </div>
        )}
        {messages.map((message) => (
          <article key={message.id} className={`msg msg-${message.role}`}>
            {message.parts.map((part, i) => {
              if (part.type === "text") {
                return message.role === "user"
                  ? <p key={i} className="user-text">{part.text}</p>
                  : <Markdown key={i} text={part.text} onCite={onCite} />;
              }
              if (isTool(part)) {
                if (wantsApproval(part)) {
                  return <ApprovalCard key={i} part={part}
                    onRespond={(id, approved) => addToolApprovalResponse({ id, approved })} />;
                }
                const research = researchRun(part);
                if (research) {
                  return <ResearchCard key={i} runId={research.run_id} question={research.question}
                                       onOpenArtifact={onArtifact} />;
                }
                const artifactId = artifactFromTool(part);
                return (
                  <div key={i}>
                    <ToolRow part={part} />
                    {artifactId && (
                      <button type="button" className="artifact-chip" onClick={() => onArtifact(artifactId)}>
                        Open {String((part.output as { title?: string })?.title ?? "artifact")}
                      </button>
                    )}
                  </div>
                );
              }
              return null;
            })}
          </article>
        ))}
        {status === "submitted" && <div className="thinking" aria-live="polite">Working…</div>}
        {error && <div className="error-banner" role="alert">{friendly(error)}</div>}
        <div ref={bottom} />
      </div>

      <form className="composer" onSubmit={(e) => { e.preventDefault(); send(draft); }}>
        <div className="context">
          {pinned.map((e) => (
            <span key={e.episode_id} className="chip" title={e.title}>
              {e.title.length > 40 ? `${e.title.slice(0, 40)}…` : e.title}
              <button type="button" aria-label={`Unpin ${e.title}`}
                      onClick={() => setPinned(pinned.filter((p) => p.episode_id !== e.episode_id))}>×</button>
            </span>
          ))}
          <button type="button" className="chip chip-add" onClick={() => setPicking(true)}>
            {pinned.length ? "+ Pin" : "+ Pin episodes"}
          </button>
          {!pinned.length && <span className="muted small">Searching the whole library</span>}
          <input className="input email" type="email" placeholder="Email for summaries (optional)"
                 value={email} onChange={(e) => setEmail(e.target.value)} aria-label="Email address for summaries" />
        </div>
        {picking && (
          <EpisodePicker pinned={pinned} onClose={() => setPicking(false)}
                         onPick={(e) => setPinned((p) => (p.length >= 5 ? p : [...p, e]))} />
        )}
        <div className="composer-row">
          <textarea className="input textarea" rows={2} maxLength={2000} value={draft}
                    placeholder="Ask about your episodes…" aria-label="Message"
                    onChange={(e) => setDraft(e.target.value)}
                    onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(draft); } }} />
          {busy
            ? <button type="button" className="btn" onClick={() => stop()}>Stop</button>
            : <button type="submit" className="btn btn-primary" disabled={!draft.trim()}>Send</button>}
        </div>
      </form>
    </section>
  );
}

// After an approval, the last message is the assistant's, carrying every tool call and output of
// the turn. The server already has all of that; it needs only the approval decisions.
function onlyWhatServerNeeds(message: UIMessage): UIMessage {
  if (message.role !== "assistant") return message;
  return {
    ...message,
    parts: message.parts.filter((p) => isTool(p) && p.state === "approval-responded"),
  };
}

function friendly(error: Error): string {
  try {
    const body = JSON.parse(error.message) as { error?: string };
    if (body.error) return body.error;
  } catch { /* not JSON */ }
  return error.message || "Something went wrong. Try again.";
}
