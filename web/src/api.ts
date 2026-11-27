// Typed calls to the v2 API. All paths are relative unless VITE_API_BASE is set.

export const API_BASE: string = import.meta.env.VITE_API_BASE ?? "";

export type EpisodeRef = {
  episode_id: number;
  title: string;
  show: string | null;
  published_on: string | null;
  word_count?: number;
};

export type ConversationSummary = { id: string; title: string; updated_at: string };

export type ArtifactContent = { markdown?: string; table?: { columns: string[]; rows: (string | number | null)[][] } };
export type Artifact = {
  artifact_id: string;
  kind: "markdown" | "table";
  title: string;
  versions: { version: number; content: ArtifactContent }[];
};

export type Passage = {
  episode_id: number;
  chunk_index: number;
  title: string;
  show: string | null;
  published_on: string | null;
  source_url: string | null;
  text: string;
};

async function getJson<T>(path: string): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`);
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.error ?? `Request failed (${response.status})`);
  }
  return response.json() as Promise<T>;
}

export const api = {
  conversations: () => getJson<{ conversations: ConversationSummary[] }>("/api/v2/conversations"),
  conversation: (id: string) =>
    getJson<{ id: string; messages: unknown[]; artifacts: Artifact[] }>(`/api/v2/conversations/${id}`),
  deleteConversation: (id: string) => fetch(`${API_BASE}/api/v2/conversations/${id}`, { method: "DELETE" }),
  artifacts: (id: string) => getJson<{ artifacts: Artifact[] }>(`/api/v2/artifacts/${id}`),
  episodes: (q: string) =>
    getJson<{ total: number; episodes: EpisodeRef[] }>(`/api/v2/episodes?q=${encodeURIComponent(q)}`),
  passage: (episodeId: number, chunkIndex: number) =>
    getJson<Passage>(`/api/v2/passage?episode_id=${episodeId}&chunk_index=${chunkIndex}`),
};

export function newConversationId(): string {
  return crypto.randomUUID().replace(/-/g, "").slice(0, 24);
}

// Per-browser conveniences. Storage can be missing (private mode), so every access is guarded.
export const local = {
  get<T>(key: string, fallback: T): T {
    try {
      const raw = localStorage.getItem(key);
      return raw ? (JSON.parse(raw) as T) : fallback;
    } catch {
      return fallback;
    }
  },
  set(key: string, value: unknown) {
    try {
      localStorage.setItem(key, JSON.stringify(value));
    } catch {
      /* ignore */
    }
  },
};
