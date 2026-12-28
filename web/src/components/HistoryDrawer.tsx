import { Trash2, X } from "lucide-react";
import { useEffect } from "react";
import { shortDate, type ConversationSummary } from "../api";

const RESEARCH_PREFIX = /^Research this across the library and write a report: /;

export function HistoryDrawer({ conversations, currentId, onOpen, onDelete, onClose }: {
  conversations: ConversationSummary[];
  currentId?: string;
  onOpen: (id: string) => void;
  onDelete: (id: string) => void;
  onClose: () => void;
}) {
  useEffect(() => {
    const close = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", close);
    return () => document.removeEventListener("keydown", close);
  }, [onClose]);

  return (
    <div className="fixed inset-0 z-40 bg-black/60 backdrop-blur-sm" onClick={onClose}>
      <nav aria-label="Past chats" onClick={(e) => e.stopPropagation()}
           className="absolute inset-y-0 right-0 w-full max-w-sm bg-ink-900 border-l border-white/[0.06] shadow-2xl shadow-black/50 flex flex-col animate-fade-up">
        <div className="flex items-center justify-between px-6 pt-6 pb-4">
          <h2 className="font-display text-3xl text-white">History</h2>
          <button type="button" autoFocus onClick={onClose} className="icon-btn" aria-label="Close"><X className="w-4 h-4" /></button>
        </div>
        <ul className="flex-1 overflow-y-auto px-3 pb-6 space-y-1">
          {conversations.map((c) => {
            const research = RESEARCH_PREFIX.test(c.title);
            return (
              <li key={c.id} className={`group flex items-center rounded-xl transition-colors ${c.id === currentId ? "bg-amber-400/[0.08]" : "hover:bg-white/[0.04]"}`}>
                <button type="button" onClick={() => onOpen(c.id)} className="flex-1 min-w-0 text-left px-3 py-2.5">
                  <span className="block text-sm text-ink-100 truncate">{c.title.replace(RESEARCH_PREFIX, "")}</span>
                  <span className="block text-xs text-ink-500 mt-0.5">{[research && "Research", shortDate(c.updated_at)].filter(Boolean).join(" · ")}</span>
                </button>
                <button type="button" onClick={() => onDelete(c.id)} aria-label={`Delete ${c.title}`}
                        className="icon-btn mr-2 lg:opacity-0 lg:group-hover:opacity-100 focus-visible:opacity-100"><Trash2 className="w-3.5 h-3.5" /></button>
              </li>
            );
          })}
        </ul>
      </nav>
    </div>
  );
}
