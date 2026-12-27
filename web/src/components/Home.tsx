import { ArrowUpRight, Clock, FileText, Layers, Library, Loader2, MessagesSquare, Search, type LucideIcon } from "lucide-react";
import { useEffect, useRef } from "react";
import { describeResult, type EpisodeRef, type SearchResult, type Stats } from "../api";
import { EpisodeMeta, Waveform } from "./Brand";

export type Mode = "search" | "ask" | "research";

const MODES: { value: Mode; label: string; icon: LucideIcon; action: string; placeholder: string; blurb: string; examples: string[] }[] = [
  {
    value: "search", label: "Find an episode", icon: Search, action: "Search",
    placeholder: "a topic, a guest's name, that episode about AI agents…",
    blurb: "Search by title, topic, guest, or just describe the conversation.",
    examples: ["prompt engineering", "Elon Musk on DOGE", "AI and the future of work", "startup advice"],
  },
  {
    value: "ask", label: "Ask the library", icon: MessagesSquare, action: "Ask",
    placeholder: "Who talked about coding agents, and what did they say?",
    blurb: "One question, every episode. Each answer links to the exact passage.",
    examples: ["What does Andrew Mayne say about prompting?", "Which guests talk about coding agents?", "Who is skeptical of AGI timelines?"],
  },
  {
    value: "research", label: "Deep research", icon: FileText, action: "Research",
    placeholder: "How do guests disagree about AI and jobs?",
    blurb: "Agents read the relevant episodes side by side, then write you a sourced report.",
    examples: ["How do guests disagree about AI and jobs?", "What makes a good first hire, according to founders?", "How are people actually using coding agents?"],
  },
];

export function Home({ mode, onMode, query, onQuery, results, searching, stats, onSubmit, onSelect }: {
  mode: Mode;
  onMode: (mode: Mode) => void;
  query: string;
  onQuery: (query: string) => void;
  results: SearchResult[];
  searching: boolean;
  stats: Stats | null;
  onSubmit: (query: string) => void;
  onSelect: (episode: EpisodeRef) => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => { input.current?.focus(); }, [mode]);

  const { placeholder, action, blurb, examples } = MODES.find((m) => m.value === mode)!;
  const hasResults = mode === "search" && results.length > 0;

  return (
    <div className={`max-w-2xl mx-auto pb-16 transition-all duration-500 ${hasResults ? "pt-10" : "pt-16 sm:pt-24"}`}>
      {!hasResults && (
        <div className="text-center mb-10 animate-fade-up">
          <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full border border-amber-400/20 bg-amber-400/[0.06] text-amber-200/90 text-xs mb-6">
            <Waveform bars={4} className="h-3 text-amber-400" />
            <span>Ask anything, answered from the transcript</span>
          </div>
          <h1 className="font-display text-5xl sm:text-6xl leading-[1.05] text-white tracking-tight">
            What do you want to <em className="text-transparent bg-clip-text bg-gradient-to-r from-amber-200 via-amber-400 to-orange-400">explore</em> today?
          </h1>
          <p className="text-ink-400 mt-4 text-lg text-balance">{blurb}</p>
        </div>
      )}

      <form onSubmit={(e) => { e.preventDefault(); onSubmit(query); }} className="relative group">
        <div className="absolute -inset-px rounded-2xl bg-gradient-to-r from-amber-400/30 via-orange-500/20 to-amber-400/30 opacity-0 group-focus-within:opacity-100 blur-md transition-opacity duration-500" />
        <div className="relative flex items-center rounded-2xl glass bg-ink-900/80 shadow-2xl shadow-black/40 group-focus-within:border-amber-400/30 transition-colors">
          <Search className="ml-5 w-5 h-5 text-ink-500 shrink-0" />
          <input ref={input} type="text" value={query} maxLength={mode === "search" ? 500 : 1500} aria-label={action}
                 onChange={(e) => onQuery(e.target.value)} placeholder={placeholder}
                 className="flex-1 min-w-0 bg-transparent px-4 py-4 sm:py-5 text-base sm:text-lg text-white placeholder-ink-500 focus:outline-none" />
          <button type="submit" disabled={searching || !query.trim()}
                  className="mr-2 px-4 sm:px-5 py-2.5 rounded-xl btn-accent text-sm flex items-center gap-2">
            {searching ? <Loader2 className="w-4 h-4 animate-spin" /> : <span>{action}</span>}
          </button>
        </div>
      </form>

      <div className="flex justify-center mt-4">
        <div role="radiogroup" aria-label="What to do" className="inline-flex p-1 rounded-full glass bg-ink-900/60">
          {MODES.map(({ value, label, icon: Icon }) => (
            <button key={value} type="button" role="radio" aria-checked={mode === value} onClick={() => onMode(value)}
                    className={`flex items-center gap-1.5 px-3 sm:px-4 py-1.5 rounded-full text-xs whitespace-nowrap transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/50 ${
                      mode === value ? "bg-amber-400/15 text-amber-200" : "text-ink-400 hover:text-ink-200"}`}>
              <Icon className="w-3.5 h-3.5 hidden sm:block" />
              <span>{label}</span>
            </button>
          ))}
        </div>
      </div>

      {!hasResults && (
        <div key={mode} className="flex flex-wrap justify-center gap-2 mt-5 animate-fade-up">
          <span className="text-xs text-ink-500 py-1.5">Try</span>
          {examples.map((example) => (
            <button key={example} type="button" disabled={searching}
                    onClick={() => { onQuery(example); if (mode !== "research") onSubmit(example); else input.current?.focus(); }}
                    className="text-xs px-3 py-1.5 rounded-full btn-ghost hover:text-amber-200 hover:border-amber-400/30">
              {example}
            </button>
          ))}
        </div>
      )}

      {stats && !hasResults && (
        <div className="mt-14 flex divide-x divide-white/[0.06] rounded-2xl glass animate-fade-up" style={{ animationDelay: "200ms" }}>
          <Stat icon={Library} value={stats.database.total_podcasts} label="Episodes" />
          <Stat icon={Clock} value={Math.round(stats.database.total_chunks / 50)} label="Hours" />
          <Stat icon={Layers} value={stats.pinecone?.total_vectors ?? 0} label="Passages indexed" />
        </div>
      )}

      {hasResults && (
        <div className="mt-10">
          <div className="flex items-baseline justify-between mb-4 px-1">
            <h2 className="font-display text-2xl text-white">{results.length} {results.length === 1 ? "episode" : "episodes"} found</h2>
            <span className="text-xs text-ink-500">Pick one to start asking</span>
          </div>
          <div className="space-y-3">
            {results.map((result, i) => <ResultCard key={result.podcast_id} result={result} index={i} onSelect={onSelect} />)}
          </div>
        </div>
      )}
    </div>
  );
}

function Stat({ icon: Icon, value, label }: { icon: LucideIcon; value: number; label: string }) {
  return (
    <div className="flex-1 px-4 py-5 text-center">
      <Icon className="w-4 h-4 text-amber-400/70 mx-auto mb-3" />
      <p className="font-display text-4xl text-white tabular-nums">{value.toLocaleString()}</p>
      <p className="text-xs uppercase tracking-wider text-ink-500 mt-1">{label}</p>
    </div>
  );
}

/** A thin bar whose colour warms with the match strength. */
function RelevanceMeter({ score }: { score: number }) {
  const percentage = Math.round(score * 100);
  const tone = percentage >= 75 ? "from-amber-300 to-amber-500" : percentage >= 50 ? "from-amber-500/80 to-orange-600/80" : "from-ink-500 to-ink-600";
  return (
    <div className="flex items-center gap-2.5">
      <div className="w-16 h-1 rounded-full bg-white/[0.06] overflow-hidden">
        <div className={`h-full rounded-full bg-gradient-to-r ${tone}`} style={{ width: `${percentage}%` }} />
      </div>
      <span className="text-xs tabular-nums text-ink-400">{percentage}%</span>
    </div>
  );
}

function ResultCard({ result, index, onSelect }: { result: SearchResult; index: number; onSelect: (e: EpisodeRef) => void }) {
  const { excerpt, ...episode } = describeResult(result);
  return (
    <button type="button" onClick={() => onSelect(episode)} style={{ animationDelay: `${index * 60}ms` }}
            className="group relative w-full text-left p-5 rounded-2xl glass hover:bg-ink-850/80 hover:border-amber-400/20 transition-all duration-300 animate-fade-up focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/50">
      <div className="flex items-start gap-4">
        <span className="w-7 shrink-0 font-display text-2xl leading-none text-ink-600 group-hover:text-amber-400/80 transition-colors tabular-nums pt-0.5">
          {String(index + 1).padStart(2, "0")}
        </span>
        <div className="flex-1 min-w-0">
          <EpisodeMeta show={episode.show} date={episode.published_on} className="text-[11px] uppercase tracking-[0.14em] text-amber-400/70 mb-1.5" />
          <div className="flex items-start justify-between gap-4">
            <h3 className="text-[17px] font-medium text-ink-100 group-hover:text-white transition-colors leading-snug">{episode.title}</h3>
            <ArrowUpRight className="w-4 h-4 shrink-0 mt-1 text-ink-500 group-hover:text-amber-400 group-hover:translate-x-0.5 group-hover:-translate-y-0.5 transition-all" />
          </div>
          {excerpt && <p className="text-sm text-ink-400 mt-2 line-clamp-2 leading-relaxed">{excerpt}</p>}
          <div className="mt-4 flex flex-wrap items-center gap-x-5 gap-y-2">
            <RelevanceMeter score={result.confidence} />
            <div className="flex gap-3 text-[11px] uppercase tracking-wider text-ink-500 opacity-0 group-hover:opacity-100 transition-opacity">
              <span>Title {(result.scoring.title * 100).toFixed(0)}</span>
              <span>Intro {(result.scoring.intro * 100).toFixed(0)}</span>
              <span>Content {(result.scoring.content * 100).toFixed(0)}</span>
            </div>
          </div>
        </div>
      </div>
    </button>
  );
}
