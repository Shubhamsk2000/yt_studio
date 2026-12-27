import { useEffect, useRef } from "react";
import { Sparkles } from "lucide-react";
import { PipelineSteps } from "@kit/Pipeline";
import { currentStage, isActive, overallProgress, type Job, type LogEntry } from "../api";
import { cx, fmtDuration, fmtEta, secondsBetween, useNow } from "../lib";
import { claudeNote, Console } from "./Console";
import { Card, ProgressBar } from "./ui";

/** Claude counts as working for this long after its last note. */
const CLAUDE_QUIET_MS = 10 * 60_000;

/** Is Claude Code writing notes in this project right now? */
export const claudeActive = (entries: LogEntry[], now: number) => {
  const last = entries.filter((e) => claudeNote(e) != null).at(-1);
  return !!last && now - new Date(last.t).getTime() < CLAUDE_QUIET_MS;
};

/** What is happening: the steps, Claude's notes and the live log side by side. */
export function ActivityPanel({ job, entries, loaded, skew, claudeLive }: {
  job: Job; entries: LogEntry[]; loaded: boolean; skew: number; claudeLive: boolean;
}) {
  return (
    <Card className="overflow-hidden">
      {isActive(job.status) && <Progress job={job} skew={skew} />}
      <div className="grid lg:grid-cols-[300px_minmax(0,1fr)]">
        <section aria-label="Steps" className="border-b border-line lg:border-r lg:border-b-0">
          <PipelineSteps stages={job.stages} skew={skew} />
        </section>
        <div className="flex min-w-0 flex-col">
          <ClaudeFeed entries={entries} live={claudeLive} />
          <Console job={job} entries={entries} loaded={loaded} />
        </div>
      </div>
    </Card>
  );
}

function ClaudeFeed({ entries, live }: { entries: LogEntry[]; live: boolean }) {
  const box = useRef<HTMLOListElement>(null);
  const notes = entries.filter((e) => claudeNote(e) != null);
  useEffect(() => { if (box.current) box.current.scrollTop = box.current.scrollHeight; }, [notes.length]);
  if (!notes.length) return null;
  return (
    <section aria-label="Claude's notes" className="border-b border-line bg-accent-soft px-4 py-3.5">
      <h3 className="flex items-center gap-2 text-sm font-semibold tracking-tight">
        <Sparkles className={cx("size-4 text-accent", live && "animate-pulse")} /> {live ? "Claude is working" : "Claude's notes"}
      </h3>
      <ol ref={box} aria-live="polite" tabIndex={0} className="mt-2 max-h-44 space-y-1.5 overflow-y-auto text-sm">
        {notes.map((e, i) => (
          <li key={e.i} className={cx("flex gap-3 leading-snug", i < notes.length - 1 && "text-muted")}>
            <time dateTime={e.t} className="w-9 shrink-0 pt-px font-mono text-[11px] tabular-nums leading-5 text-muted">
              {new Date(e.t).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false })}
            </time>
            <span className="min-w-0 break-words">{claudeNote(e)}</span>
          </li>
        ))}
      </ol>
    </section>
  );
}

function Progress({ job, skew }: { job: Job; skew: number }) {
  const now = useNow(1000) + skew;
  const stage = currentStage(job);
  const pct = overallProgress(job);
  const firstStart = job.stages.filter((s) => s.started_at).map((s) => s.started_at!).sort()[0] ?? null;
  const elapsed = job.status === "running" ? secondsBetween(firstStart, null, now) : null;
  const eta = fmtEta(stage?.eta_s);
  return (
    <div className="border-b border-line px-5 py-4">
      <div className="mb-2.5 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <p className="text-sm font-semibold">
          {job.stopping ? "Stopping…" : job.status === "queued" ? "Waiting for its turn" : stage?.label ?? "Starting…"}
        </p>
        <p className="text-xs text-muted">
          <span className="font-mono text-fg">{Math.floor(pct * 100)}%</span>
          {elapsed != null && elapsed > 1 && <> · {fmtDuration(elapsed)} so far</>}
          {eta && <> · this step: {eta}</>}
        </p>
      </div>
      <ProgressBar value={pct} active={job.status === "running"} />
      {job.status === "queued" && <p className="mt-2 text-xs text-muted">One video at a time: this one starts when the current one is done.</p>}
    </div>
  );
}
