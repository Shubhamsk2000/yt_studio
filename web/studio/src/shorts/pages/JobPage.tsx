import { useCallback, useState, type ReactNode } from "react";
import { ArrowLeft, CircleAlert, Copy, ExternalLink, RotateCcw, Square, Trash2, WandSparkles } from "lucide-react";
import { useConfirm, useToast, ErrorBoundary } from "@kit/feedback";
import { api, clockSkew, isActive, isExporting, type Job } from "../api";
import { ActivityPanel, claudeActive } from "../components/ActivityPanel";
import { AdvancedPanel } from "../components/AdvancedPanel";
import { ClipGroups } from "../components/ClipGroups";
import { CompilationPanel } from "../components/CompilationPanel";
import { useLog } from "../components/Console";
import { MakeAgainDialog } from "../components/MakeAgainDialog";
import { useClips } from "../components/useClips";
import { WaitingPanel } from "../components/WaitingPanel";
import { Button, StatusBadge } from "../components/ui";
import { copyText, errorText, fmtDate, fmtTime, Link, navigate, timeAgo, useNow, usePoll } from "../lib";
import { formatLabel, typeLabel, writerLabel } from "../plan";

type Busy = "retry" | "delete" | "stop" | null;

export function JobPage({ id }: { id: string }) {
  const { data: job, error, setData, updatedAt, stale } = usePoll(
    () => api.job(id),
    (j) => (!j || isActive(j.status) || isExporting(j) ? 1000 : j.status === "waiting" ? 3000 : 15000),
    id,
  );
  const [busy, setBusy] = useState<Busy>(null);
  const toast = useToast();
  const confirm = useConfirm();
  const skew = clockSkew(job, updatedAt);

  if (error && !job) {
    const missing = error === "Job not found";
    return (
      <div className="mx-auto max-w-md px-4 py-24 text-center">
        <p className="text-sm font-medium">{missing ? "This project doesn't exist (it may have been deleted)." : error}</p>
        {!missing && <p className="mt-1 text-xs text-muted">Retrying automatically…</p>}
        <Link to="/" className="mt-3 inline-block text-sm text-accent hover:underline">Back to projects</Link>
      </div>
    );
  }
  if (!job) return <PageSkeleton />;

  async function act(kind: NonNullable<Busy>, fn: () => Promise<Job | void>, ok?: string) {
    setBusy(kind);
    try {
      const j = await fn();
      if (j) setData(j);
      if (ok) toast.ok(ok);
    } catch (e) {
      toast.err("That didn't work", errorText(e));
    } finally {
      setBusy(null);
    }
  }

  async function remove() {
    const hasExports = job!.stats.exported > 0;
    const ok = await confirm({
      title: "Delete this project?",
      body: <>The downloaded video, transcript, clips and previews of <b className="text-fg">{job!.title}</b> are deleted. This can't be undone.</>,
      confirm: "Delete project",
      danger: true,
      check: hasExports ? `Also delete the ${job!.stats.exported} exported HD clip${job!.stats.exported === 1 ? "" : "s"}` : undefined,
    });
    if (!ok) return;
    setBusy("delete");
    try {
      await api.remove(id, ok.checked);
      toast.ok("Project deleted");
      navigate("/");
    } catch (e) {
      toast.err("Couldn't delete", errorText(e));
      setBusy(null);
    }
  }

  return <Project job={job} skew={skew} stale={stale ? error : undefined} busy={busy} act={act} remove={remove} setData={setData} />;
}
function Project({ job, skew, stale, busy, act, remove, setData }: {
  job: Job;
  skew: number;
  stale?: string;   // the connection error while the last known state is shown
  busy: Busy;
  act: (kind: NonNullable<Busy>, fn: () => Promise<Job | void>, ok?: string) => void;
  remove: () => void;
  setData: (j: Job) => void;
}) {
  const [again, setAgain] = useState(false);
  const closeAgain = useCallback(() => setAgain(false), []);  // stable: Modal refocuses when it changes
  const active = isActive(job.status);
  const waiting = job.status === "waiting";
  const exporting = isExporting(job);
  const { entries, loaded } = useLog(job.id, active || waiting || exporting);
  const claudeLive = claudeActive(entries, useNow(15000) + skew);
  const clips = useClips(job, setData);
  const video = job.kind !== "compilation";
  const transcribed = job.stages.find((s) => s.key === "transcribe")?.status === "done";
  const showActivity = active || waiting || claudeLive || job.status === "failed" || job.status === "interrupted";
  const activity = <ErrorBoundary label="Activity"><ActivityPanel job={job} entries={entries} loaded={loaded} skew={skew} claudeLive={claudeLive} /></ErrorBoundary>;

  return (
    <div className="mx-auto max-w-6xl space-y-6 px-4 pt-6 pb-24 sm:px-6">
      <header>
        <Link to="/" className="inline-flex items-center gap-1.5 text-sm text-muted transition hover:text-fg">
          <ArrowLeft className="size-4" /> Projects
        </Link>
        <div className="mt-4 flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
          <div className="min-w-0">
            <h1 className="text-2xl leading-tight font-semibold tracking-tight text-balance break-words sm:text-3xl">{job.title}</h1>
            {video && (
              <dl className="mt-3 flex flex-wrap gap-x-6 gap-y-2 text-sm">
                <Fact label="Video">{typeLabel(job.video_type)}</Fact>
                {!!job.formats?.length && (
                  <Fact label="Making">
                    {job.formats.map((f) => (f === "ranking" && job.ranking_length === "long" ? "Long ranking" : formatLabel(f))).join(", ")}
                  </Fact>
                )}
                {!!job.formats?.length && <Fact label="Script by">{writerLabel(job.writer)}</Fact>}
                {job.focus?.text && <Fact label="Looking for">{job.focus.text}</Fact>}
              </dl>
            )}
            <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-2 text-xs text-muted">
              <StatusBadge job={job} />
              {job.duration != null && <span title="Length of the original video">{fmtTime(job.duration)}</span>}
              <span title={fmtDate(job.created_at)}>{timeAgo(job.created_at)}</span>
              {job.is_youtube && (
                <a href={job.source} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 hover:text-fg">
                  Original <ExternalLink className="size-3" />
                </a>
              )}
              {stale && <span className="text-warn" title={stale}>Reconnecting…</span>}
            </div>
          </div>
          <div className="flex shrink-0 flex-wrap items-center gap-2">
            {active && (
              <Button variant="outline" onClick={() => act("stop", () => api.stop(job.id), job.status === "queued" ? "Taken out of the queue" : "Stopping…")}
                loading={busy === "stop"} disabled={job.stopping} title="Finished steps are kept">
                <Square className="size-3.5 fill-current" /> {job.stopping ? "Stopping…" : "Stop"}
              </Button>
            )}
            {(job.status === "failed" || job.status === "interrupted") && (
              <Button onClick={() => act("retry", () => api.retry(job.id))} loading={busy === "retry"}>
                <RotateCcw className="size-4" /> {job.status === "failed" ? "Try again" : "Continue"}
              </Button>
            )}
            {video && transcribed && !active && (
              <Button variant="outline" onClick={() => setAgain(true)} disabled={exporting}>
                <WandSparkles className="size-4" /> Make again
              </Button>
            )}
            <Button variant="ghost" onClick={remove} loading={busy === "delete"} disabled={active || exporting}
              title={active ? "Stop it before deleting" : "Delete project"} aria-label="Delete project">
              <Trash2 className="size-4" />
            </Button>
          </div>
        </div>
      </header>

      {job.error && <ErrorPanel job={job} />}
      {waiting && !claudeLive && <WaitingPanel job={job} onJob={setData} />}
      {showActivity && activity}
      {!video && <ErrorBoundary label="Compilation"><CompilationPanel job={job} onJob={setData} /></ErrorBoundary>}
      <ErrorBoundary label="Clips"><ClipGroups job={job} clips={clips} onJob={setData} /></ErrorBoundary>
      <AdvancedPanel job={job} clips={clips} onJob={setData} activity={showActivity ? null : activity} />
      <MakeAgainDialog job={job} open={again} onClose={closeAgain} onJob={setData} />
    </div>
  );
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs text-muted">{label}</dt>
      <dd className="font-medium break-words">{children}</dd>
    </div>
  );
}

function ErrorPanel({ job }: { job: Job }) {
  const toast = useToast();
  const failed = job.stages.find((s) => s.status === "failed");
  const report = [`Project: ${job.title} (${job.id})`, `Source: ${job.source}`, failed ? `Step: ${failed.label}` : "", `Error: ${job.error}`]
    .filter(Boolean).join("\n");
  return (
    <div className="fade-in flex gap-3 rounded-2xl border border-err/30 bg-err/5 p-4 text-sm" role="alert">
      <CircleAlert className="mt-0.5 size-4 shrink-0 text-err" />
      <div className="min-w-0 flex-1">
        <p className="font-medium text-err">{failed ? `“${failed.label}” failed` : "Something went wrong"}</p>
        <p className="mt-1 font-mono text-xs leading-relaxed break-words whitespace-pre-wrap text-muted">{job.error}</p>
        <p className="mt-2 text-xs text-muted">{hint(job.error ?? "")} Finished steps are saved: “Try again” picks up where it stopped.</p>
      </div>
      <button onClick={async () => ((await copyText(report)) ? toast.ok("Error details copied") : toast.err("Copy failed"))}
        className="h-fit shrink-0 rounded-lg p-1.5 text-muted hover:bg-surface-2 hover:text-fg" title="Copy error details" aria-label="Copy error details">
        <Copy className="size-4" />
      </button>
    </div>
  );
}

/** A next step for the errors people actually hit. */
function hint(err: string): string {
  const e = err.toLowerCase();
  if (e.includes("sign in") || e.includes("bot") || e.includes("cookies")) return "YouTube wants a signed-in session: add data/shorts/cookies.txt (see README).";
  if (e.includes("disk") || e.includes("no space")) return "Free some disk space (System → Storage).";
  if (e.includes("memory") || e.includes("exit code -9") || e.includes("killed")) return "The machine ran out of memory: close other jobs or use a smaller Whisper model.";
  if (e.includes("quota") || e.includes("429") || e.includes("rate")) return "The AI provider's free quota ran out: wait a bit, or pick another model.";
  if (e.includes("api key") || e.includes("api_key")) return "An AI API key is missing in .env.";
  if (e.includes("private") || e.includes("unavailable") || e.includes("removed")) return "The video isn't publicly available.";
  return "";
}

function PageSkeleton() {
  return (
    <div className="mx-auto max-w-6xl px-4 pt-6 sm:px-6">
      <div className="shimmer h-4 w-20 rounded" />
      <div className="shimmer mt-6 h-8 w-2/3 rounded-lg" />
      <div className="shimmer mt-6 h-80 rounded-2xl" />
    </div>
  );
}
