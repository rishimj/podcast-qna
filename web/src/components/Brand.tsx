import { AlertCircle, X } from "lucide-react";
import type { ReactNode } from "react";
import { shortDate } from "../api";

const STILL = [0.5, 0.9, 0.6, 1, 0.45];

/** Equalizer bars: the brand mark, and the "listening" indicator when animated. */
export function Waveform({ bars = 5, className = "", animated = true }: { bars?: number; className?: string; animated?: boolean }) {
  return (
    <span className={`inline-flex items-center gap-[3px] ${className}`} aria-hidden="true">
      {Array.from({ length: bars }, (_, i) => (
        <span key={i} className={`w-[3px] h-full rounded-full bg-current origin-center ${animated ? "animate-wave" : ""}`}
              style={{ animationDelay: `${(i * 0.13) % 0.65}s`, transform: animated ? undefined : `scaleY(${STILL[i % 5]})` }} />
      ))}
    </span>
  );
}

/** "Show · Date"; the show truncates so the date always stays visible. */
export function EpisodeMeta({ show, date, className = "" }: { show: string | null; date: string | null; className?: string }) {
  const shown = shortDate(date);
  if (!show && !shown) return null;
  return (
    <p className={`flex min-w-0 gap-1.5 ${className}`}>
      {show && <span className="truncate">{show}</span>}
      {show && shown && <span aria-hidden="true">·</span>}
      {shown && <span className="shrink-0">{shown}</span>}
    </p>
  );
}

export function Toast({ children, onDismiss }: { children: ReactNode; onDismiss: () => void }) {
  return (
    <div className="fixed top-20 inset-x-0 z-50 flex justify-center px-4 pointer-events-none">
      <div role="alert" className="pointer-events-auto flex items-start gap-3 max-w-xl rounded-2xl px-4 py-3 backdrop-blur-xl border shadow-xl shadow-black/30 animate-fade-up bg-red-950/80 border-red-500/20 text-red-200">
        <AlertCircle className="w-5 h-5 shrink-0 mt-px text-red-400" />
        <p className="text-sm leading-relaxed flex-1">{children}</p>
        <button type="button" onClick={onDismiss} className="shrink-0 opacity-60 hover:opacity-100 transition-opacity" aria-label="Dismiss">
          <X className="w-4 h-4" />
        </button>
      </div>
    </div>
  );
}
