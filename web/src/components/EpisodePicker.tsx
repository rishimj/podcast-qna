import { Check, Search } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, episodeTitle, type EpisodeRef } from "../api";
import { EpisodeMeta } from "./Brand";

export function EpisodePicker({ pinned, onPick, onClose }: {
  pinned: EpisodeRef[];
  onPick: (episode: EpisodeRef) => void;
  onClose: () => void;
}) {
  const [query, setQuery] = useState("");
  const [episodes, setEpisodes] = useState<EpisodeRef[]>([]);
  const [error, setError] = useState<string | null>(null);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let stale = false;
    const timer = setTimeout(() => {
      api.episodes(query)
        .then((r) => { if (!stale) { setEpisodes(r.episodes); setError(null); } })
        .catch((e: Error) => { if (!stale) setError(e.message); });
    }, 200);
    return () => { stale = true; clearTimeout(timer); };
  }, [query]);

  useEffect(() => {
    const outside = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) onClose(); };
    document.addEventListener("mousedown", outside);
    return () => document.removeEventListener("mousedown", outside);
  }, [onClose]);

  const pinnedIds = new Set(pinned.map((e) => e.episode_id));
  return (
    <div ref={box} role="dialog" aria-label="Choose episodes"
         className="absolute bottom-full mb-3 inset-x-0 z-30 p-2 rounded-2xl glass bg-ink-900/95 shadow-2xl shadow-black/50 animate-scale-in">
      <div className="flex items-center gap-2 px-3 border-b border-white/[0.06]">
        <Search className="w-4 h-4 text-ink-500" />
        <input autoFocus placeholder="Filter episodes by title" value={query} aria-label="Filter episodes"
               onChange={(e) => setQuery(e.target.value)} onKeyDown={(e) => e.key === "Escape" && onClose()}
               className="flex-1 min-w-0 bg-transparent py-3 text-sm text-white placeholder-ink-500 focus:outline-none" />
        <span className="text-xs text-ink-500">{pinned.length}/5</span>
      </div>
      {error && <p className="px-3 py-2 text-sm text-red-300">{error}</p>}
      <ul className="max-h-[40vh] overflow-y-auto mt-2 space-y-0.5">
        {episodes.map((e) => {
          const on = pinnedIds.has(e.episode_id);
          return (
            <li key={e.episode_id}>
              <button type="button" disabled={on || pinned.length >= 5} onClick={() => onPick({ ...e, title: episodeTitle(e) })}
                      className="w-full flex items-center gap-3 px-3 py-2 rounded-xl text-left hover:bg-white/[0.05] disabled:opacity-50 disabled:hover:bg-transparent transition-colors">
                <span className="flex-1 min-w-0">
                  <span className="block text-sm text-ink-100 truncate">{episodeTitle(e)}</span>
                  <EpisodeMeta show={e.show} date={e.published_on} className="text-xs text-ink-500 mt-0.5" />
                </span>
                {on && <Check className="w-4 h-4 text-amber-400 shrink-0" />}
              </button>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
