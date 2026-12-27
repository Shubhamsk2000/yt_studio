import { useState, type ReactNode } from "react";
import { CheckCheck, ChevronDown, RefreshCw, Sparkles, Undo2 } from "lucide-react";
import { ErrorBoundary } from "@kit/feedback";
import { isActive, type Job } from "../api";
import { cx } from "../lib";
import { FocusPanel } from "./FocusPanel";
import { LayoutPanel } from "./LayoutPanel";
import { ModelPicker } from "./ModelPicker";
import { Player, type Seek } from "./Player";
import { TranscriptPanel } from "./TranscriptPanel";
import { Button, Card, CardHeader } from "./ui";
import type { Clips } from "./useClips";

/** Everything that is rarely needed, closed by default. `activity`: the steps and log once they left the main path. */
export function AdvancedPanel({ job, clips: k, onJob, activity }: { job: Job; clips: Clips; onJob: (j: Job) => void; activity: ReactNode }) {
  const [open, setOpen] = useState(false);
  const [seek, setSeek] = useState<Seek | null>(null);
  const seekTo = (t: number) => {
    setSeek((s) => ({ t, n: (s?.n ?? 0) + 1 }));
    document.getElementById("source-video")?.scrollIntoView({ behavior: "smooth", block: "center" });
  };
  const video = job.kind !== "compilation";
  return (
    <section className="border-t border-line pt-4">
      <h2>
        <button onClick={() => setOpen((o) => !o)} aria-expanded={open} aria-controls="advanced"
          className="flex w-full items-center gap-2 rounded-lg py-1.5 text-left text-sm font-medium text-muted transition hover:text-fg focus-visible:outline-2 focus-visible:outline-accent">
          <ChevronDown className={cx("size-4 transition", !open && "-rotate-90")} /> Advanced
          <span className="hidden font-normal sm:inline">layout, AI model, original video, words, log</span>
        </button>
      </h2>
      {open && (
        <div id="advanced" className="fade-in mt-4 space-y-5">
          {activity}
          <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_360px]">
            <div className="min-w-0 space-y-5">
              {video && <div id="source-video"><ErrorBoundary label="Video"><Player job={job} seek={seek} /></ErrorBoundary></div>}
              {video && <ErrorBoundary label="Transcript"><TranscriptPanel job={job} onSeek={seekTo} /></ErrorBoundary>}
              {!video && <ErrorBoundary label="Tools"><Tools job={job} k={k} /></ErrorBoundary>}
            </div>
            <div className="min-w-0 space-y-5">
              {video && <ErrorBoundary label="Tools"><Tools job={job} k={k} /></ErrorBoundary>}
              {video && <ErrorBoundary label="Focus"><FocusPanel job={job} onJob={onJob} /></ErrorBoundary>}
              <ErrorBoundary label="Layout"><LayoutPanel job={job} onJob={onJob} /></ErrorBoundary>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}

function Tools({ job, k }: { job: Job; k: Clips }) {
  const busy = isActive(job.status) || k.exporting;
  const pending = k.clips.filter((c) => !c.review);
  const reviewed = k.clips.filter((c) => c.review);
  return (
    <Card>
      <CardHeader title="Tools" />
      <div className="space-y-3 p-4">
        <ModelPicker />
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" onClick={() => k.reviewAll("approved", pending)} disabled={!pending.length}><CheckCheck className="size-4" /> Approve all</Button>
          <Button variant="outline" onClick={() => k.reviewAll(null, reviewed)} disabled={!reviewed.length}><Undo2 className="size-4" /> Clear approvals</Button>
          <Button variant="outline" onClick={k.rerender} disabled={busy || !k.clips.length} title="Uses your current settings and layout"><RefreshCw className="size-4" /> Rebuild videos</Button>
          {job.kind !== "compilation" && (
            <Button variant="outline" onClick={k.repick} disabled={busy || !k.picked}><Sparkles className="size-4" /> Pick moments again</Button>
          )}
        </div>
      </div>
    </Card>
  );
}
