import { useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { Plus, X } from "lucide-react";
import { cx } from "@kit/lib";

/* A channel's colour: picked from its id so it stays the same everywhere (avatar, cover, badges). */
const HUES = [262, 330, 12, 38, 152, 190, 215, 290];

export function channelHue(id: string): number {
  let h = 0;
  for (const ch of id) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
  return HUES[h % HUES.length];
}

export function initials(name: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean);
  if (!words.length) return "?";
  return (words.length === 1 ? words[0].slice(0, 2) : words[0][0] + words[1][0]).toUpperCase();
}

export function ChannelAvatar({ id, name, size = "md", className }: {
  id: string; name: string; size?: "sm" | "md" | "lg" | "xl"; className?: string;
}) {
  const hue = channelHue(id || name);
  return (
    <span
      aria-hidden
      className={cx(
        "grid shrink-0 place-items-center rounded-full font-semibold tracking-tight text-white shadow-sm ring-2 ring-surface",
        size === "sm" && "size-6 text-[10px]",
        size === "md" && "size-10 text-sm",
        size === "lg" && "size-14 text-lg",
        size === "xl" && "size-20 text-2xl",
        className,
      )}
      style={{ background: `linear-gradient(135deg, hsl(${hue} 85% 62%), hsl(${(hue + 40) % 360} 80% 48%))` }}
    >
      {initials(name)}
    </span>
  );
}

/** The soft coloured band at the top of a channel card / page. */
export function ChannelCover({ id, className, children }: { id: string; className?: string; children?: ReactNode }) {
  const hue = channelHue(id);
  return (
    <div
      className={cx("relative overflow-hidden", className)}
      style={{
        background: `radial-gradient(120% 140% at 0% 0%, hsl(${hue} 90% 60% / 0.35), transparent 60%),
                     radial-gradient(100% 120% at 100% 0%, hsl(${(hue + 50) % 360} 90% 60% / 0.25), transparent 55%)`,
      }}
    >
      {children}
    </div>
  );
}

export function Chip({ children, tone = "muted", title }: { children: ReactNode; tone?: "muted" | "accent"; title?: string }) {
  return (
    <span title={title} className={cx(
      "inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium whitespace-nowrap",
      tone === "accent" ? "bg-accent-soft text-accent" : "bg-surface-2 text-muted",
    )}>
      {children}
    </span>
  );
}

/**
 * A list of short values as chips. Enter, comma or Tab adds what's typed; Backspace on an empty box removes the
 * last one; pasting "a, b, c" or several lines adds them all. `normalize` cleans each (return "" to refuse it).
 */
export function TagInput({ value, onChange, placeholder, normalize = (s) => s.trim(), invalid, ariaLabel }: {
  value: string[];
  onChange: (v: string[]) => void;
  placeholder?: string;
  normalize?: (s: string) => string;
  invalid?: (s: string) => string | null;
  ariaLabel?: string;
}) {
  const [draft, setDraft] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);

  function add(raw: string): boolean {
    const parts = raw.split(/[,\n]/).map(normalize).filter(Boolean);
    if (!parts.length) return false;
    for (const p of parts) {
      const why = invalid?.(p);
      if (why) {
        setErr(why);
        return false;
      }
    }
    const next = [...value];
    for (const p of parts) if (!next.some((x) => x.toLowerCase() === p.toLowerCase())) next.push(p);
    onChange(next);
    setDraft("");
    setErr(null);
    return true;
  }

  function onKey(e: KeyboardEvent<HTMLInputElement>) {
    if ((e.key === "Enter" || e.key === "," || (e.key === "Tab" && draft.trim())) && !e.nativeEvent.isComposing) {
      if (draft.trim()) {
        e.preventDefault();
        add(draft);
      } else if (e.key === "Enter") e.preventDefault();
    } else if (e.key === "Backspace" && !draft && value.length) {
      onChange(value.slice(0, -1));
    }
  }

  return (
    <div>
      <div
        onClick={() => input.current?.focus()}
        className={cx(
          "flex min-h-10 w-full cursor-text flex-wrap items-center gap-1.5 rounded-xl border bg-bg px-2 py-1.5 transition",
          "focus-within:border-accent/60 focus-within:ring-2 focus-within:ring-accent/20",
          err ? "border-err/60" : "border-line",
        )}
      >
        {value.map((v, i) => (
          <span key={v + i} className="inline-flex max-w-full items-center gap-1 rounded-lg bg-surface-2 py-0.5 pr-1 pl-2 text-sm">
            <span className="truncate">{v}</span>
            <button type="button" onClick={(e) => { e.stopPropagation(); onChange(value.filter((_, j) => j !== i)); }}
              aria-label={`Remove ${v}`} className="rounded p-0.5 text-faint hover:bg-line hover:text-fg">
              <X className="size-3" />
            </button>
          </span>
        ))}
        <input
          ref={input}
          value={draft}
          aria-label={ariaLabel}
          onChange={(e) => { setDraft(e.target.value); setErr(null); }}
          onKeyDown={onKey}
          onBlur={() => draft.trim() && add(draft)}
          onPaste={(e) => {
            const t = e.clipboardData.getData("text");
            if (/[,\n]/.test(t)) {
              e.preventDefault();
              add(t);
            }
          }}
          placeholder={value.length ? "" : placeholder}
          className="h-7 min-w-32 flex-1 bg-transparent px-1 text-sm outline-none placeholder:text-faint"
        />
      </div>
      {err && <p className="mt-1.5 text-xs text-err">{err}</p>}
    </div>
  );
}

/** Editable rows of longer text (title examples). */
export function ListInput({ value, onChange, placeholder, addLabel, max = 12 }: {
  value: string[]; onChange: (v: string[]) => void; placeholder?: string; addLabel: string; max?: number;
}) {
  const refs = useRef<(HTMLInputElement | null)[]>([]);
  const set = (i: number, v: string) => onChange(value.map((x, j) => (j === i ? v : x)));
  const addRow = () => {
    onChange([...value, ""]);
    requestAnimationFrame(() => refs.current[value.length]?.focus());
  };
  return (
    <div className="space-y-2">
      {value.map((v, i) => (
        <div key={i} className="group flex items-center gap-2">
          <span className="w-5 shrink-0 text-right font-mono text-xs text-faint">{i + 1}</span>
          <input
            ref={(el) => { refs.current[i] = el; }}
            value={v}
            onChange={(e) => set(i, e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") { e.preventDefault(); if (value.length < max) addRow(); }
              if (e.key === "Backspace" && !v) { e.preventDefault(); onChange(value.filter((_, j) => j !== i)); refs.current[i - 1]?.focus(); }
            }}
            placeholder={placeholder}
            className="h-9 min-w-0 flex-1 rounded-xl border border-line bg-bg px-3 text-sm outline-none transition placeholder:text-faint focus:border-accent/60 focus:ring-2 focus:ring-accent/20"
          />
          <button type="button" onClick={() => onChange(value.filter((_, j) => j !== i))} aria-label={`Remove example ${i + 1}`}
            className="rounded-lg p-1.5 text-faint opacity-60 transition group-hover:opacity-100 hover:bg-surface-2 hover:text-fg">
            <X className="size-4" />
          </button>
        </div>
      ))}
      {value.length < max && (
        <button type="button" onClick={addRow}
          className="ml-7 inline-flex items-center gap-1.5 rounded-lg px-2 py-1 text-sm font-medium text-accent hover:bg-accent-soft">
          <Plus className="size-4" /> {addLabel}
        </button>
      )}
    </div>
  );
}

/** A big radio card. */
export function OptionCard({ active, onClick, title, blurb, icon, children }: {
  active: boolean; onClick: () => void; title: ReactNode; blurb?: ReactNode; icon?: ReactNode; children?: ReactNode;
}) {
  return (
    <button type="button" role="radio" aria-checked={active} onClick={onClick}
      className={cx(
        "relative flex h-full flex-col rounded-2xl border p-4 text-left transition focus-visible:outline-2 focus-visible:outline-accent",
        active ? "border-accent bg-accent-soft/50 ring-1 ring-accent" : "border-line bg-surface hover:border-line-strong hover:bg-surface-2",
      )}>
      <span className="flex items-center gap-2.5">
        {icon && <span className={cx("grid size-8 place-items-center rounded-lg", active ? "bg-accent text-white" : "bg-surface-2 text-muted")}>{icon}</span>}
        <span className="text-sm font-semibold tracking-tight">{title}</span>
        <span className={cx("ml-auto size-4 rounded-full border-2 transition", active ? "border-accent bg-accent shadow-[inset_0_0_0_2px_var(--surface)]" : "border-line-strong")} />
      </span>
      {blurb && <span className="mt-2 block text-xs leading-relaxed text-muted">{blurb}</span>}
      {children}
    </button>
  );
}
