import { useChat } from "@ai-sdk/react";
import { DefaultChatTransport, lastAssistantMessageIsCompleteWithApprovalResponses, type UIMessage } from "ai";
import { AlertCircle, ArrowLeft, ArrowUpRight, BookMarked, FileText, Headphones, Library, Plus, Send, Sparkles, Square, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { API_BASE, local, type EpisodeRef, type Stats } from "../api";
import { EpisodeMeta, Waveform } from "./Brand";
import { EpisodePicker } from "./EpisodePicker";
import { Markdown, type OnCite } from "./Markdown";
import { ResearchCard } from "./ResearchCard";
import { ApprovalCard, artifactFromTool, isTool, researchRun, ToolSteps, wantsApproval, type ToolPart } from "./ToolPart";

const EPISODE_STARTERS = [
  "Summarize the key ideas",
  "Who is the guest and what do they do?",
  "What was the most surprising claim?",
  "Give me three takeaways I can act on",
];
const LIBRARY_STARTERS = [
  "What are the main arguments in the most recent episode?",
  "Which guests talk about AI coding agents? Quote them.",
  "Make a table of the Dwarkesh Podcast episodes",
  "What do guests disagree about most?",
];

export function ChatView({ conversationId, initialMessages, firstMessage, features, panelOpen, backLabel, onBack, onTurnDone, onArtifact, onCite }: {
  conversationId: string;
  initialMessages: UIMessage[];
  firstMessage?: string;
  features?: Stats["features"];
  panelOpen: boolean;
  backLabel: string;
  onBack: () => void;
  onTurnDone: () => void;
  onArtifact: (artifactId: string, automatic?: boolean) => void;
  onCite: OnCite;
}) {
  const [pinned, setPinned] = useState<EpisodeRef[]>(() => local.get(`pinned:${conversationId}`, []));
  const [email, setEmail] = useState<string>(() => local.get("email", ""));
  const [draft, setDraft] = useState("");
  const [picking, setPicking] = useState(false);
  const pinnedRef = useRef(pinned);
  const emailRef = useRef(email);
  pinnedRef.current = pinned;
  emailRef.current = features?.email_summary ? email : "";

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

  // Open documents as the agent writes them. Ones already in a reopened chat are left alone.
  const seen = useRef(new Set(initialMessages.flatMap((m) => m.parts.filter(isTool).map((p) => p.toolCallId))));
  useEffect(() => {
    for (const part of messages.flatMap((m) => m.parts)) {
      if (!isTool(part) || seen.current.has(part.toolCallId)) continue;
      const id = artifactFromTool(part);
      if (id) {
        seen.current.add(part.toolCallId);
        onArtifact(id, true);
      }
    }
  }, [messages, onArtifact]);

  // Follow the answer as it streams, unless the reader has scrolled up.
  const following = useRef(true);
  useEffect(() => {
    const track = () => {
      following.current = window.innerHeight + window.scrollY > document.documentElement.scrollHeight - 160;
    };
    window.addEventListener("scroll", track, { passive: true });
    return () => window.removeEventListener("scroll", track);
  }, []);
  useEffect(() => {
    if (messages.length && following.current) window.scrollTo({ top: document.documentElement.scrollHeight });
  }, [messages, status]);

  const input = useRef<HTMLTextAreaElement>(null);
  useEffect(() => { if (status === "ready") input.current?.focus({ preventScroll: true }); }, [status]);

  const busy = status === "submitted" || status === "streaming";
  const send = (text: string) => {
    if (!text.trim() || busy) return;
    clearError();
    following.current = true;
    void sendMessage({ text: text.trim() });
    setDraft("");
  };

  // The question typed on the home page. The timeout lets React's development-mode double mount
  // cancel the first attempt, so it is sent once.
  useEffect(() => {
    if (!firstMessage || initialMessages.length) return;
    const timer = setTimeout(() => void sendMessage({ text: firstMessage }));
    return () => clearTimeout(timer);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const closePicker = useCallback(() => setPicking(false), []);
  const unpin = (id: number) => setPinned(pinned.filter((p) => p.episode_id !== id));
  const episode = pinned.length === 1 ? pinned[0] : null;
  const starters = episode ? EPISODE_STARTERS : LIBRARY_STARTERS;
  const last = messages.at(-1);

  return (
    <section aria-label="Chat" className="max-w-3xl mx-auto pt-8 pb-48">
      <button type="button" onClick={onBack} className="flex items-center gap-1.5 text-sm text-ink-400 hover:text-white transition-colors mb-5">
        <ArrowLeft className="w-4 h-4" /><span>{backLabel}</span>
      </button>

      <div className="relative overflow-hidden rounded-3xl glass p-6 sm:p-7 animate-fade-up">
        <div className="absolute -top-24 -right-16 w-64 h-64 rounded-full bg-amber-500/10 blur-3xl" />
        <div className="relative flex items-center gap-5">
          <div className="w-14 h-14 sm:w-16 sm:h-16 shrink-0 rounded-2xl bg-gradient-to-br from-amber-300 via-amber-500 to-orange-600 flex items-center justify-center shadow-xl shadow-amber-600/20">
            {episode ? <Headphones className="w-7 h-7 text-ink-950" /> : <Library className="w-7 h-7 text-ink-950" />}
          </div>
          <div className="flex-1 min-w-0">
            <p className="text-[11px] uppercase tracking-[0.18em] text-amber-400/80 mb-1.5">Now exploring</p>
            <h2 className="font-display text-2xl sm:text-3xl leading-tight text-white">
              {episode ? episode.title : pinned.length ? `${pinned.length} episodes` : "The whole library"}
            </h2>
            {episode && <EpisodeMeta show={episode.show} date={episode.published_on} className="text-sm text-ink-500 mt-1.5" />}
          </div>
        </div>
        {features?.notion_export && messages.length > 0 && (
          <button type="button" disabled={busy} onClick={() => send("Save a summary of this to Notion")}
                  className="relative mt-5 px-4 py-2 text-sm rounded-xl btn-ghost hover:text-amber-100 flex items-center gap-2">
            <BookMarked className="w-4 h-4" /> Save to Notion
          </button>
        )}
      </div>

      <div className="mt-8 space-y-6">
        {messages.length === 0 && !firstMessage && (
          <div className="text-center py-8 animate-fade-up" style={{ animationDelay: "100ms" }}>
            <Waveform bars={7} className="h-8 text-amber-400/60" />
            <p className="font-display text-3xl text-white mt-5">Ask me anything about {episode ? "this episode" : "these conversations"}</p>
            <p className="text-sm text-ink-500 mt-2">Every answer links to the passage it came from.</p>
            <div className="grid sm:grid-cols-2 gap-2.5 mt-8 text-left">
              {starters.map((q) => (
                <button key={q} type="button" onClick={() => send(q)}
                        className="group flex items-center justify-between gap-3 px-4 py-3 rounded-xl glass hover:border-amber-400/25 hover:bg-ink-850/80 transition-all text-sm text-ink-300 hover:text-white">
                  <span>{q}</span>
                  <ArrowUpRight className="w-4 h-4 shrink-0 text-ink-600 group-hover:text-amber-400 transition-colors" />
                </button>
              ))}
            </div>
          </div>
        )}

        {messages.map((message) => message.role === "user" ? (
          <div key={message.id} className="flex justify-end animate-fade-up">
            <p className="max-w-[85%] sm:max-w-[75%] rounded-2xl rounded-br-md px-4 py-2.5 bg-amber-400/[0.12] border border-amber-400/20 text-amber-50 text-[15px] whitespace-pre-wrap leading-relaxed">
              {message.parts.map((p) => (p.type === "text" ? p.text : "")).join("")}
            </p>
          </div>
        ) : (
          <Answer key={message.id}>
            <Parts message={message} streaming={busy && message === last} onCite={onCite} onArtifact={onArtifact}
                   onRespond={(id, approved) => void addToolApprovalResponse({ id, approved })} />
          </Answer>
        ))}

        {status === "submitted" && last?.role === "user" && (
          <Answer>
            <div className="flex items-center gap-2.5 text-sm text-ink-400 py-1">
              <Waveform bars={5} className="h-4 text-amber-400" />
              <span>Listening back through {episode ? "the episode" : "the library"}…</span>
            </div>
          </Answer>
        )}
        {error && (
          <div role="alert" className="flex items-start gap-3 rounded-2xl px-4 py-3 bg-red-950/60 border border-red-500/20 text-sm text-red-200">
            <AlertCircle className="w-5 h-5 shrink-0 text-red-400" /><span>{friendly(error)}</span>
          </div>
        )}
      </div>

      <div className={`fixed bottom-0 inset-x-0 z-10 bg-gradient-to-t from-ink-950 via-ink-950/95 to-transparent px-4 sm:px-6 pt-10 pb-5 sm:pb-7 ${panelOpen ? "lg:right-[46vw]" : ""}`}>
        <form onSubmit={(e) => { e.preventDefault(); send(draft); }} className="max-w-3xl mx-auto">
          <div className="relative">
            {picking && <EpisodePicker pinned={pinned} onClose={closePicker} onPick={(e) => setPinned((p) => (p.length >= 5 ? p : [...p, e]))} />}
            <div className="flex flex-wrap items-center gap-1.5 mb-2.5">
              {pinned.map((e) => (
                <span key={e.episode_id} title={e.title} className="inline-flex items-center gap-1 max-w-[16rem] pl-3 pr-1.5 py-1 rounded-full text-xs bg-ink-850 border border-white/[0.08] text-ink-300">
                  <span className="truncate">{e.title}</span>
                  <button type="button" aria-label={`Remove ${e.title}`} onClick={() => unpin(e.episode_id)} className="p-0.5 rounded-full text-ink-500 hover:text-white"><X className="w-3 h-3" /></button>
                </span>
              ))}
              {pinned.length < 5 && (
                <button type="button" onClick={() => setPicking(true)}
                        className="inline-flex items-center gap-1 px-3 py-1 rounded-full text-xs bg-ink-850 border border-white/[0.08] text-ink-400 hover:text-amber-200 hover:border-amber-400/30 transition-colors">
                  <Plus className="w-3 h-3" />{pinned.length ? "Add episode" : "Focus on specific episodes"}
                </button>
              )}
              {features?.email_summary && (
                <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="Email for summaries (optional)" aria-label="Email address for summaries"
                       className="ml-auto w-56 px-3 py-1 rounded-full text-xs bg-ink-850 border border-white/[0.08] text-white placeholder-ink-500 focus:outline-none focus:border-amber-400/40" />
              )}
            </div>
            <div className="relative group">
              <div className="absolute -inset-px rounded-2xl bg-gradient-to-r from-amber-400/25 via-orange-500/15 to-amber-400/25 opacity-0 group-focus-within:opacity-100 blur-md transition-opacity duration-500" />
              <div className="relative flex items-end rounded-2xl glass bg-ink-900/90 shadow-2xl shadow-black/50 group-focus-within:border-amber-400/30 transition-colors">
                <textarea ref={input} rows={1} maxLength={2000} value={draft} aria-label="Message"
                          placeholder={episode ? "Ask about this episode…" : "Ask about your episodes…"}
                          onChange={(e) => setDraft(e.target.value)}
                          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send(draft); } }}
                          className="flex-1 min-w-0 max-h-40 resize-none [field-sizing:content] bg-transparent pl-5 pr-3 py-4 text-[15px] leading-6 text-white placeholder-ink-500 focus:outline-none" />
                {busy ? (
                  <button type="button" onClick={() => void stop()} aria-label="Stop" className="m-2 w-10 h-10 rounded-xl btn-ghost flex items-center justify-center"><Square className="w-3.5 h-3.5 fill-current" /></button>
                ) : (
                  <button type="submit" disabled={!draft.trim()} aria-label="Send" className="m-2 w-10 h-10 rounded-xl btn-accent flex items-center justify-center"><Send className="w-4 h-4" /></button>
                )}
              </div>
            </div>
          </div>
        </form>
      </div>
    </section>
  );
}

function Answer({ children }: { children: ReactNode }) {
  return (
    <div className="flex gap-3 animate-fade-up">
      <div className="hidden sm:flex shrink-0 w-8 h-8 rounded-full bg-gradient-to-br from-amber-300 to-orange-500 items-center justify-center text-ink-950">
        <Sparkles className="w-4 h-4" />
      </div>
      <div className="flex-1 min-w-0 pt-1">{children}</div>
    </div>
  );
}

function Parts({ message, streaming, onCite, onArtifact, onRespond }: {
  message: UIMessage;
  streaming: boolean;
  onCite: OnCite;
  onArtifact: (artifactId: string) => void;
  onRespond: (approvalId: string, approved: boolean) => void;
}) {
  const out: ReactNode[] = [];
  let steps: ToolPart[] = [];
  const flush = (live: boolean) => {
    if (steps.length) out.push(<ToolSteps key={`steps-${steps[0].toolCallId}`} parts={steps} live={live} />);
    steps = [];
  };

  message.parts.forEach((part, i) => {
    if (part.type === "text" && part.text.trim()) {
      flush(false);
      out.push(<Markdown key={i} text={part.text} onCite={onCite} />);
    } else if (isTool(part)) {
      const research = researchRun(part);
      const artifactId = artifactFromTool(part);
      if (wantsApproval(part)) {
        flush(false);
        out.push(<ApprovalCard key={i} part={part} onRespond={onRespond} />);
      } else if (research) {
        flush(false);
        out.push(<ResearchCard key={i} runId={research.run_id} question={research.question} onOpenArtifact={onArtifact} />);
      } else {
        steps.push(part);
        if (artifactId) {
          flush(false);
          out.push(
            <button key={i} type="button" onClick={() => onArtifact(artifactId)}
                    className="group my-3 w-full sm:w-auto flex items-center gap-3 pl-3 pr-4 py-3 rounded-xl glass hover:border-amber-400/25 text-left transition-colors">
              <span className="w-9 h-9 shrink-0 rounded-lg bg-amber-400/10 border border-amber-400/20 flex items-center justify-center"><FileText className="w-4 h-4 text-amber-300" /></span>
              <span className="min-w-0 text-sm text-ink-100 truncate">{String((part.output as { title?: string })?.title ?? "Document")}</span>
              <ArrowUpRight className="w-4 h-4 shrink-0 text-ink-500 group-hover:text-amber-400 transition-colors" />
            </button>,
          );
        }
      }
    }
  });
  flush(streaming);
  return <>{out}</>;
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
