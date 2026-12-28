import { useEffect, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { api, episodeTitle } from "../api";

// Citations arrive inline as [[e12:c34]]. They become links to #cite-12-34, which the link
// renderer turns into numbered chips. Raw HTML in model output is never rendered (react-markdown's
// default).
const CITATION = /\s*\[\[e(\d+):c(\d+)\]\]/g;

export type OnCite = (episodeId: number, chunkIndex: number) => void;

let titles: Promise<Map<number, string>> | null = null;
export function useEpisodeTitles(): Map<number, string> | null {
  const [map, setMap] = useState<Map<number, string> | null>(null);
  useEffect(() => {
    titles ??= api.allEpisodes().then((r) => new Map(r.episodes.map((e) => [e.episode_id, episodeTitle(e)])));
    titles.then(setMap).catch(() => { titles = null; });
  }, []);
  return map;
}

export function Markdown({ text, onCite }: { text: string; onCite: OnCite }) {
  const episodes = useEpisodeTitles();
  const numbers = new Map<string, number>(); // the same passage keeps the same number
  const withLinks = text.replace(CITATION, (_m, e, c) => {
    const key = `${e}-${c}`;
    if (!numbers.has(key)) numbers.set(key, numbers.size + 1);
    return ` [${numbers.get(key)}](#cite-${key})`;
  });
  return (
    <div className="md">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          a({ href, children }) {
            const cite = href?.match(/^#cite-(\d+)-(\d+)$/);
            if (cite) {
              const source = episodes?.get(Number(cite[1])) ?? `Episode ${cite[1]}`;
              return (
                <button type="button" className="cite" onClick={() => onCite(Number(cite[1]), Number(cite[2]))}
                        title={source} aria-label={`Source ${String(children)}: ${source}`}>
                  {children}
                </button>
              );
            }
            const safe = href && /^https?:\/\//.test(href) ? href : undefined;
            return <a href={safe} target="_blank" rel="noreferrer noopener">{children}</a>;
          },
          table({ children }) {
            return <div className="data-table"><table>{children}</table></div>;
          },
        }}
      >
        {withLinks}
      </ReactMarkdown>
    </div>
  );
}
