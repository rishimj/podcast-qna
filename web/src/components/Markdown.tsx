import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

// Citations arrive inline as [[e12:c34]]. They become links to #cite-12-34, which the link
// renderer turns into chips. Raw HTML in model output is never rendered (react-markdown's default).
const CITATION = /\[\[e(\d+):c(\d+)\]\]/g;

export type OnCite = (episodeId: number, chunkIndex: number) => void;

export function Markdown({ text, onCite }: { text: string; onCite: OnCite }) {
  const withLinks = text.replace(CITATION, (_m, e, c) => ` [e${e}·${c}](#cite-${e}-${c})`);
  return (
    <div className="md">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          a({ href, children }) {
            const cite = href?.match(/^#cite-(\d+)-(\d+)$/);
            if (cite) {
              return (
                <button type="button" className="cite" onClick={() => onCite(Number(cite[1]), Number(cite[2]))}
                        title={`Episode ${cite[1]}, passage ${cite[2]}`}>
                  {children}
                </button>
              );
            }
            const safe = href && /^https?:\/\//.test(href) ? href : undefined;
            return <a href={safe} target="_blank" rel="noreferrer noopener">{children}</a>;
          },
        }}
      >
        {withLinks}
      </ReactMarkdown>
    </div>
  );
}
