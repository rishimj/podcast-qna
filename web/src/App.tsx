import type { UIMessage } from "ai";
import { useCallback, useEffect, useState } from "react";
import { api, newConversationId, type Artifact, type ConversationSummary } from "./api";
import { ArtifactPanel, type PanelView } from "./components/ArtifactPanel";
import { ChatView } from "./components/ChatView";

export default function App() {
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [current, setCurrent] = useState<{ id: string; messages: UIMessage[] }>(() => ({ id: newConversationId(), messages: [] }));
  const [artifacts, setArtifacts] = useState<Artifact[]>([]);
  const [panel, setPanel] = useState<PanelView | null>(null);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);

  const refreshList = useCallback(() => {
    api.conversations().then((r) => setConversations(r.conversations)).catch(() => {});
  }, []);
  const refreshArtifacts = useCallback((id: string) => {
    api.artifacts(id).then((r) => setArtifacts(r.artifacts)).catch(() => {});
  }, []);

  useEffect(() => { refreshList(); }, [refreshList]);

  const open = async (id: string) => {
    setLoadError(null);
    try {
      const data = await api.conversation(id);
      setCurrent({ id, messages: data.messages as UIMessage[] });
      setArtifacts(data.artifacts);
      setPanel(data.artifacts.length ? { kind: "artifact", id: data.artifacts[data.artifacts.length - 1].artifact_id } : null);
      setSidebarOpen(false);
    } catch (e) {
      setLoadError((e as Error).message);
    }
  };

  const startNew = () => {
    setCurrent({ id: newConversationId(), messages: [] });
    setArtifacts([]);
    setPanel(null);
    setSidebarOpen(false);
  };

  const remove = async (id: string) => {
    await api.deleteConversation(id);
    if (id === current.id) startNew();
    refreshList();
  };

  const showArtifact = useCallback((artifactId: string) => {
    api.artifacts(current.id).then((r) => {
      setArtifacts(r.artifacts);
      setPanel({ kind: "artifact", id: artifactId });
    }).catch(() => {});
  }, [current.id]);

  const showPassage = useCallback((episodeId: number, chunkIndex: number) => {
    setPanel({ kind: "passage", passage: null });
    api.passage(episodeId, chunkIndex)
      .then((passage) => setPanel({ kind: "passage", passage }))
      .catch((e: Error) => setPanel({ kind: "passage", passage: null, error: e.message }));
  }, []);

  return (
    <div className={`app ${panel ? "with-panel" : ""}`}>
      <nav className={`sidebar ${sidebarOpen ? "sidebar-open" : ""}`} aria-label="Conversations">
        <button type="button" className="btn btn-primary new-chat" onClick={startNew}>New chat</button>
        <ul className="conv-list">
          {conversations.map((c) => (
            <li key={c.id} className={c.id === current.id ? "conv-on" : ""}>
              <button type="button" className="conv" onClick={() => open(c.id)}>{c.title}</button>
              <button type="button" className="icon-btn" aria-label={`Delete ${c.title}`} onClick={() => remove(c.id)}>×</button>
            </li>
          ))}
        </ul>
        {loadError && <p className="error-text">{loadError}</p>}
      </nav>

      <main className="main">
        <header className="topbar">
          <button type="button" className="icon-btn menu" aria-label="Conversations" onClick={() => setSidebarOpen(!sidebarOpen)}>☰</button>
          <span className="brand">Podcast Library</span>
          {artifacts.length > 0 && !panel && (
            <button type="button" className="btn" onClick={() => setPanel({ kind: "artifact", id: artifacts[artifacts.length - 1].artifact_id })}>
              Artifacts ({artifacts.length})
            </button>
          )}
        </header>
        <ChatView key={current.id} conversationId={current.id} initialMessages={current.messages}
                  onTurnDone={() => { refreshList(); refreshArtifacts(current.id); }}
                  onArtifact={showArtifact} onCite={showPassage} />
      </main>

      {panel && (
        <ArtifactPanel artifacts={artifacts} view={panel} onCite={showPassage}
                       onSelect={(id) => setPanel({ kind: "artifact", id })} onClose={() => setPanel(null)} />
      )}
    </div>
  );
}
