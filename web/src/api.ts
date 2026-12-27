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

export type Stats = {
  database: { total_podcasts: number; total_chunks: number };
  pinecone?: { total_vectors: number };
  features?: { email_summary?: boolean; notion_export?: boolean };
};

export type SearchResult = {
  podcast_id: number;
  title: string;
  filename: string;
  confidence: number;
  content_preview: string;
  scoring: { title: number; intro: number; content: number };
};

async function getJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, init);
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.error ?? `Request failed (${response.status})`);
  }
  return response.json() as Promise<T>;
}

export const api = {
  stats: () => getJson<Stats>("/api/stats"),
  search: (query: string) =>
    getJson<{ results: SearchResult[] }>("/api/search", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query, top_k: 5 }),
    }),
  conversations: () => getJson<{ conversations: ConversationSummary[] }>("/api/v2/conversations"),
  conversation: (id: string) =>
    getJson<{ id: string; messages: unknown[]; artifacts: Artifact[] }>(`/api/v2/conversations/${id}`),
  deleteConversation: (id: string) => fetch(`${API_BASE}/api/v2/conversations/${id}`, { method: "DELETE" }),
  artifacts: (id: string) => getJson<{ artifacts: Artifact[] }>(`/api/v2/artifacts/${id}`),
  episodes: (q: string) =>
    getJson<{ total: number; episodes: EpisodeRef[] }>(`/api/v2/episodes?q=${encodeURIComponent(q)}`),
  allEpisodes: () => getJson<{ total: number; episodes: EpisodeRef[] }>("/api/v2/episodes?limit=200"),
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

const words = (s: string) => s.replace(/[^\p{L}\p{N}]+/gu, " ").trim();

/** Catalog titles start with the show's name ("Lex Fridman Podcast 474 DHH…"). Drop it: the show is
 *  always displayed beside the title. */
export function episodeTitle(e: { title: string; show: string | null }): string {
  const show = e.show ? words(e.show) : "";
  if (show && e.title.toLowerCase().startsWith(`${show.toLowerCase()} `)) return e.title.slice(show.length).trim();
  return e.title;
}

export function shortDate(iso: string | null): string | null {
  const m = iso?.match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (!m) return null;
  return new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]))
    .toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
}

/** Transcript previews start with "# Key: value" lines. Take the show and episode name from those
 *  and the date from the filename; whatever prose is left is the excerpt. */
export function describeResult(result: SearchResult): EpisodeRef & { excerpt: string } {
  const header: Record<string, string> = {};
  const body: string[] = [];
  for (const line of (result.content_preview ?? "").split("\n")) {
    const m = line.match(/^#\s*([^:]+):\s*(.+)$/);
    if (m) header[m[1].trim().toLowerCase()] = m[2].trim();
    else if (!line.startsWith("#") && line.trim()) body.push(line.trim());
  }
  return {
    episode_id: result.podcast_id,
    title: header.episode ?? result.title,
    show: header.show ?? null,
    published_on: result.filename?.match(/^\d{4}-\d{2}-\d{2}/)?.[0] ?? null,
    excerpt: body.join(" "),
  };
}
