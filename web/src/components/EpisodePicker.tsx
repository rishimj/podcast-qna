import { useEffect, useState } from "react";
import { api, type EpisodeRef } from "../api";

export function EpisodePicker({ pinned, onPick, onClose }: {
  pinned: EpisodeRef[];
  onPick: (episode: EpisodeRef) => void;
  onClose: () => void;
}) {
  const [query, setQuery] = useState("");
  const [episodes, setEpisodes] = useState<EpisodeRef[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const timer = setTimeout(() => {
      api.episodes(query).then((r) => { setEpisodes(r.episodes); setError(null); })
        .catch((e: Error) => setError(e.message));
    }, 200);
    return () => clearTimeout(timer);
  }, [query]);

  const pinnedIds = new Set(pinned.map((e) => e.episode_id));
  return (
    <div className="picker" role="dialog" aria-label="Pin episodes">
      <div className="picker-head">
        <input autoFocus className="input" placeholder="Filter episodes by title" value={query}
               onChange={(e) => setQuery(e.target.value)}
               onKeyDown={(e) => e.key === "Escape" && onClose()} />
        <button type="button" className="btn" onClick={onClose}>Done</button>
      </div>
      {error && <p className="error-text">{error}</p>}
      <ul className="picker-list">
        {episodes.map((e) => (
          <li key={e.episode_id}>
            <button type="button" className="picker-item" disabled={pinnedIds.has(e.episode_id)}
                    onClick={() => onPick(e)}>
              <span className="picker-title">{e.title}</span>
              <span className="picker-meta">{e.show ?? "Unknown show"} · {e.published_on ?? "no date"}</span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
