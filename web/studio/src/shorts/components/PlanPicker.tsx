import type { ReactNode } from "react";
import { Bot, Check, Sparkles } from "lucide-react";
import { Input, Segmented } from "@kit/ui";
import { cx } from "@kit/lib";
import type { RankingLength, ScriptFormat } from "../api";
import { FORMATS, TYPES, WRITERS, type MainType, type Plan } from "../plan";

const FOCUS_MAX = 500;

/** Every choice of a project on one screen: kind of video, what to make, who writes it, an optional wish. */
export function PlanPicker({ plan, onChange, suggested, disabled }: {
  plan: Plan;
  onChange: (p: Plan) => void;
  suggested?: MainType | null;
  disabled?: boolean;
}) {
  const set = (p: Partial<Plan>) => onChange({ ...plan, ...p });
  const toggle = (f: ScriptFormat) =>
    set({ formats: FORMATS.map((x) => x.value).filter((v) => (v === f ? !plan.formats.includes(v) : plan.formats.includes(v))) });

  return (
    <fieldset disabled={disabled} className="space-y-5">
      <Group title="What kind of video?">
        <div className="grid gap-2 sm:grid-cols-3">
          {TYPES.map((t) => (
            <Choice key={t.value} type="radio" name="video-type" checked={plan.type === t.value} onChange={() => set({ type: t.value })}
              label={t.label} hint={suggested === t.value ? `${t.hint} · our guess` : t.hint} art={<TypeArt type={t.value} />} />
          ))}
        </div>
      </Group>

      <Group title="What should we make?" hint="Pick one or more">
        <div className="grid gap-2 sm:grid-cols-3">
          {FORMATS.map((f) => (
            <Choice key={f.value} type="checkbox" checked={plan.formats.includes(f.value)} onChange={() => toggle(f.value)}
              label={f.label} hint={f.hint} art={<FormatArt format={f.value} />} />
          ))}
        </div>
        {plan.formats.includes("ranking") && (
          <div className="fade-in mt-2.5 flex flex-wrap items-center gap-x-3 gap-y-2 sm:justify-end">
            <span className="text-sm text-muted">Ranking length</span>
            <Segmented<RankingLength> label="Ranking length" value={plan.ranking} onChange={(ranking) => set({ ranking })} disabled={disabled} options={[
              { value: "short", label: "Short, 30–60 s" },
              { value: "long", label: "Long, 2–4 min" },
            ]} />
          </div>
        )}
      </Group>

      <Group title="Who writes the script?">
        <div className="grid gap-2 sm:grid-cols-2">
          {WRITERS.map((w) => (
            <Choice key={w.value} type="radio" name="writer" checked={plan.writer === w.value} onChange={() => set({ writer: w.value })}
              label={w.label} hint={w.hint}
              art={<span className="grid size-8 place-items-center">{w.value === "claude" ? <Sparkles className="size-5" /> : <Bot className="size-5" />}</span>} />
          ))}
        </div>
      </Group>

      <label className="block">
        <span className="mb-2 block text-sm font-semibold tracking-tight">
          Anything specific to look for? <span className="font-normal text-muted">(optional)</span>
        </span>
        <Input value={plan.focus} maxLength={FOCUS_MAX} onChange={(e) => set({ focus: e.target.value })} placeholder="e.g. the funniest fails" className="h-10" />
      </label>
    </fieldset>
  );
}

export function Group({ title, hint, children }: { title: string; hint?: ReactNode; children: ReactNode }) {
  return (
    <fieldset className="min-w-0">
      <legend className="mb-2 text-sm font-semibold tracking-tight">
        {title} {hint && <span className="ml-1 text-xs font-normal text-muted">{hint}</span>}
      </legend>
      {children}
    </fieldset>
  );
}

/** A card around a real radio button or checkbox, so arrow keys, space and screen readers just work. */
export function Choice({ type, name, checked, onChange, label, hint, art }: {
  type: "radio" | "checkbox"; name?: string; checked: boolean; onChange: () => void; label: string; hint?: string; art?: ReactNode;
}) {
  return (
    <label className={cx(
      "relative flex min-w-0 cursor-pointer items-center gap-3 rounded-xl border p-3 pr-8 transition",
      "has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-accent has-disabled:cursor-not-allowed has-disabled:opacity-60",
      checked ? "border-accent bg-accent-soft ring-1 ring-accent" : "border-line-strong hover:bg-surface-2")}>
      <input type={type} name={name} checked={checked} onChange={onChange} className="absolute size-px opacity-0" />
      {art && <span className={cx("shrink-0 transition", checked ? "text-accent" : "text-muted")} aria-hidden>{art}</span>}
      <span className="min-w-0">
        <span className="block text-sm leading-snug font-medium">{label}</span>
        {hint && <span className="mt-0.5 block text-xs leading-snug text-muted">{hint}</span>}
      </span>
      <span aria-hidden className={cx("absolute top-2.5 right-2.5 grid size-4 place-items-center border transition",
        type === "radio" ? "rounded-full" : "rounded-[5px]",
        checked ? "border-accent bg-accent text-white" : "border-line-strong")}>
        {checked && (type === "radio" ? <span className="size-1.5 rounded-full bg-white" /> : <Check className="size-3" strokeWidth={3.5} />)}
      </span>
    </label>
  );
}

/* ---------- tiny drawings (currentColor) ---------- */

function Person({ x, y, s = 1 }: { x: number; y: number; s?: number }) {
  return (
    <g transform={`translate(${x} ${y}) scale(${s})`} fill="currentColor">
      <circle cx="0" cy="-5" r="4.2" />
      <path d="M-8 9c0-5 3.4-8 8-8s8 3 8 8z" />
    </g>
  );
}

function Phone({ children }: { children: ReactNode }) {
  return (
    <svg viewBox="0 0 36 56" className="h-14 w-9">
      <rect x="1" y="1" width="34" height="54" rx="5" fill="currentColor" fillOpacity="0.1" stroke="currentColor" strokeOpacity="0.55" strokeWidth="1.5" />
      {children}
    </svg>
  );
}

function TypeArt({ type }: { type: MainType }) {
  if (type === "gameplay") {
    return (
      <Phone>
        <rect x="4" y="4" width="28" height="16" rx="2.5" fill="currentColor" fillOpacity="0.25" />
        <Person x={18} y={14.4} s={0.62} />
        <path d="M4 46h8v-6h8v-6h12v15a2.5 2.5 0 0 1-2.5 2.5h-23A2.5 2.5 0 0 1 4 49z" fill="currentColor" fillOpacity="0.45" />
        <rect x="6" y="33" width="5" height="5" rx="1" fill="currentColor" />
      </Phone>
    );
  }
  if (type === "podcast") {
    return (
      <Phone>
        <Person x={18} y={17} s={0.95} />
        <path d="M1.5 28h33" stroke="currentColor" strokeOpacity="0.55" strokeWidth="1.5" />
        <Person x={18} y={43} s={0.95} />
      </Phone>
    );
  }
  return (
    <Phone>
      <path d="M3 40l8-9 6 6 7-10 9 12v11a4 4 0 0 1-4 4H7a4 4 0 0 1-4-4z" fill="currentColor" fillOpacity="0.2" />
      <Person x={18} y={34} s={1.35} />
    </Phone>
  );
}

function FormatArt({ format }: { format: ScriptFormat }) {
  const bar = (x: number, y: number, w: number, h: number, o = 1) =>
    <rect key={`${x}-${y}`} x={x} y={y} width={w} height={h} rx="2.5" fill="currentColor" fillOpacity={o} />;
  return (
    <svg viewBox="0 0 44 44" className="size-11">
      {format === "moment" && <>{bar(1, 14, 7, 16, 0.2)}{bar(10, 9, 24, 26)}{bar(36, 14, 7, 16, 0.2)}</>}
      {format === "story" && <>
        {bar(1, 9, 11, 26, 0.45)}{bar(16.5, 9, 11, 26, 0.7)}{bar(32, 9, 11, 26)}
        <path d="M12.8 22h3M28.3 22h3" stroke="currentColor" strokeWidth="1.5" />
      </>}
      {format === "ranking" && [3, 2, 1].map((n, i) => (
        <g key={n}>
          <text x="2" y={13 + i * 14} fontSize="11" fontWeight="700" fill="currentColor">{n}</text>
          {bar(13, 4.5 + i * 14, 12 + i * 9, 8.5, 0.35 + i * 0.32)}
        </g>
      ))}
    </svg>
  );
}
