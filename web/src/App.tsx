import type { UIMessage } from "ai";
import { History, PanelRightOpen, Plus } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { api, local, newConversationId, type Artifact, type ConversationSummary, type EpisodeRef, type SearchResult, type Stats } from "./api";
import { ArtifactPanel, type PanelView } from "./components/ArtifactPanel";
import { Toast, Waveform } from "./components/Brand";
import { ChatView } from "./components/ChatView";
import { HistoryDrawer } from "./components/HistoryDrawer";
import { Home, type Mode } from "./components/Home";

type Chat = { id: string; messages: UIMessage[]; firstMessage?: string };

// The panel covers the whole screen below this width, so it only opens by itself above it.
const wide = () => window.matchMedia("(min-width: 1024px)").matches;

export default function App() {
  const [chat, setChat] = useState<Chat | null>(null); // null: the home page
  const [mode, setMode] = useState<Mode>("search");
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<SearchResult[]>([]);
  const [searching, setSearching] = useState(false);
  const [stats, setStats] = useState<Stats | null>(null);
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [artifacts, setArtifacts] = useState<Artifact[]>([]);
  const [panel, setPanel] = useState<PanelView | null>(null);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const refreshList = useCallback(() => {
    api.conversations().then((r) => setConversations(r.conversations)).catch(() => {});
  }, []);

  useEffect(() => {
    refreshList();
    api.stats().then(setStats).catch(() => setError("Can't reach the server right now. Try again in a minute."));
  }, [refreshList]);

  const show = (next: Chat | null) => {
    setChat(next);
    setArtifacts([]);
    setPanel(null);
    setHistoryOpen(false);
    setError(null);
    window.scrollTo({ top: 0 });
  };

  const start = (firstMessage?: string, episode?: EpisodeRef) => {
    const id = newConversationId();
    if (episode) local.set(`pinned:${id}`, [episode]);
    show({ id, messages: [], firstMessage });
  };

  const goHome = () => {
    show(null);
    setQuery("");
    setResults([]);
  };

  const submit = async (text: string) => {
    const q = text.trim();
    if (!q || searching) return;
    if (mode === "ask") return start(q);
    if (mode === "research") return start(`Research this across the library and write a report: ${q}`);
    setSearching(true);
    setError(null);
    try {
      const { results: found } = await api.search(q);
      setResults(found);
      if (!found.length) setError("No episodes found. Try a different search.");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSearching(false);
    }
  };

  const open = async (id: string) => {
    if (id === chat?.id) return setHistoryOpen(false);
    try {
      const data = await api.conversation(id);
      show({ id, messages: data.messages as UIMessage[] });
      setArtifacts(data.artifacts);
      const latest = data.artifacts.at(-1);
      if (latest && wide()) setPanel({ kind: "artifact", id: latest.artifact_id });
    } catch (e) {
      setHistoryOpen(false);
      setError((e as Error).message);
    }
  };

  const remove = async (id: string) => {
    try {
      const response = await api.deleteConversation(id);
      if (!response.ok) throw new Error();
      if (id === chat?.id) goHome();
    } catch {
      setError("Couldn't delete that chat. Try again.");
    }
    refreshList();
  };

  const chatId = chat?.id;
  const onTurnDone = useCallback(() => {
    refreshList();
    if (chatId) api.artifacts(chatId).then((r) => setArtifacts(r.artifacts)).catch(() => {});
  }, [chatId, refreshList]);

  const showArtifact = useCallback((id: string, automatic = false) => {
    if (!chatId) return;
    api.artifacts(chatId).then((r) => {
      setArtifacts(r.artifacts);
      if (!automatic || wide()) setPanel({ kind: "artifact", id });
    }).catch(() => {});
  }, [chatId]);

  const showPassage = useCallback((episodeId: number, chunkIndex: number) => {
    // Remember the report the reader came from, so they can go back to it.
    const from = (p: PanelView | null) => (p?.kind === "artifact" ? p.id : p?.from);
    setPanel((p) => ({ kind: "passage", passage: null, from: from(p) }));
    api.passage(episodeId, chunkIndex)
      .then((passage) => setPanel((p) => p && { kind: "passage", passage, from: from(p) }))
      .catch((e: Error) => setPanel((p) => p && { kind: "passage", passage: null, error: e.message, from: from(p) }));
  }, []);

  const latest = artifacts.at(-1);
  return (
    <div className="relative min-h-screen bg-ink-950 text-ink-100">
      <div className="pointer-events-none fixed inset-0 backdrop-glow" />
      <div className="pointer-events-none fixed inset-0 grain" />

      <header className="sticky top-0 z-30 border-b border-white/[0.05] bg-ink-950/70 backdrop-blur-xl">
        <div className={`${panel ? "" : "max-w-5xl"} mx-auto px-4 sm:px-6 h-16 flex items-center justify-between gap-3`}>
          <button type="button" onClick={goHome} className="flex items-center gap-2.5">
            <span className="w-8 h-8 rounded-xl bg-gradient-to-br from-amber-300 to-orange-500 flex items-center justify-center shadow-lg shadow-amber-500/20">
              <Waveform bars={4} animated={false} className="h-3.5 text-ink-950" />
            </span>
            <span className="font-display text-2xl text-white tracking-tight whitespace-nowrap">Podcast AI</span>
          </button>
          <div className="flex items-center gap-2">
            {latest && !panel && (
              <HeaderButton icon={PanelRightOpen} label={artifacts.length > 1 ? `Documents (${artifacts.length})` : "Document"}
                            onClick={() => setPanel({ kind: "artifact", id: latest.artifact_id })} />
            )}
            {conversations.length > 0 && <HeaderButton icon={History} label="History" onClick={() => setHistoryOpen(true)} />}
            {chat && <HeaderButton icon={Plus} label="New" onClick={goHome} />}
          </div>
        </div>
      </header>

      {error && <Toast onDismiss={() => setError(null)}>{error}</Toast>}

      <main className={`relative ${panel ? "lg:mr-[46vw]" : ""}`}>
        <div className="max-w-5xl mx-auto px-4 sm:px-6">
          {chat ? (
            <ChatView key={chat.id} conversationId={chat.id} initialMessages={chat.messages} firstMessage={chat.firstMessage}
                      features={stats?.features} panelOpen={!!panel} backLabel={results.length ? "Back to results" : "Back"}
                      onBack={() => show(null)} onTurnDone={onTurnDone} onArtifact={showArtifact} onCite={showPassage} />
          ) : (
            <Home mode={mode} onMode={setMode} query={query} onQuery={setQuery} results={results} searching={searching}
                  stats={stats} onSubmit={submit} onSelect={(episode) => start(undefined, episode)} />
          )}
        </div>
      </main>

      {panel && (
        <ArtifactPanel artifacts={artifacts} view={panel} onCite={showPassage}
                       onSelect={(id) => setPanel({ kind: "artifact", id })} onClose={() => setPanel(null)} />
      )}
      {historyOpen && (
        <HistoryDrawer conversations={conversations} currentId={chat?.id} onOpen={open} onDelete={remove}
                       onClose={() => setHistoryOpen(false)} />
      )}
    </div>
  );
}

function HeaderButton({ icon: Icon, label, onClick }: { icon: typeof Plus; label: string; onClick: () => void }) {
  return (
    <button type="button" onClick={onClick} aria-label={label}
            className="flex items-center gap-2 text-sm px-2.5 sm:px-3.5 py-1.5 rounded-full btn-ghost whitespace-nowrap">
      <Icon className="w-3.5 h-3.5" />
      <span className="hidden sm:inline">{label}</span>
    </button>
  );
}
