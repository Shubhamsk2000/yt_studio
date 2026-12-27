import { useState } from "react";
import {
  Check, ChevronDown, CircleAlert, CircleCheck, Download, FileArchive, LoaderCircle, Pencil, Play, RefreshCw, Square, TriangleAlert, X,
} from "lucide-react";
import { useToast } from "@kit/feedback";
import { api, type Clip, type ClipPart, type ExportState, type Job } from "../api";
import { cx, fmtDuration, fmtTime, plural } from "../lib";
import { clipFormat, FORMATS, writerLabel } from "../plan";
import { ClipEditor } from "./ClipEditor";
import { Button } from "./ui";
import type { Clips } from "./useClips";

/** The finished clips, grouped by kind of script, to watch, approve and download. */
export function ClipGroups({ job, clips: k, onJob }: { job: Job; clips: Clips; onJob: (j: Job) => void }) {
  const [playing, setPlaying] = useState<string | null>(null);
  const [editing, setEditing] = useState<Clip | null>(null);
  const { data, clips, active, exporting } = k;

  if (!data) {
    if (k.error) {
      return (
        <p className="text-sm text-err" role="alert">
          Couldn't load the clips: {k.error} <button onClick={k.reload} className="font-medium text-accent hover:underline">Try again</button>
        </p>
      );
    }
    if (!k.picked && !k.selecting) return null;  // nothing to show yet: the steps above say what is happening
    return (
      <div role="status" aria-label={k.selecting ? "Writing the scripts" : "Loading the clips"} className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-4">
        {[0, 1, 2, 3].map((i) => <div key={i} className={cx("shimmer aspect-[9/16] rounded-2xl", i > 1 && "hidden sm:block", i > 2 && "sm:hidden lg:block")} />)}
      </div>
    );
  }
  if (!clips.length) {
    return (
      <div className="rounded-2xl border border-dashed border-line-strong px-6 py-10 text-center">
        <p className="text-sm font-medium">No clip was good enough</p>
        <p className="mt-1 text-sm text-muted">Use “Make again” to try another kind of script, or say what to look for.</p>
      </div>
    );
  }

  const approved = clips.filter((c) => c.review === "approved").length;
  const outdated = !active && k.rendered ? clips.filter((c) => !c.ready).length : 0;
  const compilation = job.kind === "compilation";
  const groups = compilation
    ? [{ value: "all", label: "Compilation", clips }]
    : FORMATS.map((f) => ({ value: f.value, label: f.label, clips: clips.filter((c) => clipFormat(c) === f.value) })).filter((g) => g.clips.length);
  const author = data.author === "claude" ? "Claude Code" : data.author || (job.formats?.length ? writerLabel(job.writer) : "");

  return (
    <div className="space-y-8">
      <div>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm text-muted">
            <span className="font-medium text-fg">{plural(clips.length, "clip")}</span>
            {approved > 0 && <> · {approved} approved</>}
            {author && <> · written by {author}</>}
          </p>
          <div className="flex flex-wrap items-center gap-2">
            {job.stats.exported > 0 && !exporting && (
              <a href={api.zipUrl(job.id)} download
                className="inline-flex h-9 items-center gap-2 rounded-xl border border-line-strong bg-surface px-3.5 text-sm font-medium transition hover:bg-surface-2">
                <FileArchive className="size-4" /> Download all
              </a>
            )}
            <Button onClick={() => k.exportClips(null)} disabled={!approved || exporting || active}
              title={approved ? "Make the full quality videos of every approved clip" : "Approve a clip first"}>
              <Download className="size-4" /> Export approved{approved ? ` (${approved})` : ""}
            </Button>
          </div>
        </div>
        <ExportStatus ex={job.export} onCancel={k.stopExport} />
        {data.note && <Note>{data.note}</Note>}
        {outdated > 0 && (
          <Note action={<button onClick={k.rerender} disabled={exporting} className="shrink-0 font-semibold text-accent hover:underline disabled:opacity-50">Rebuild now</button>}>
            {plural(outdated, "video")} {outdated === 1 ? "is" : "are"} out of date because a setting changed.
          </Note>
        )}
      </div>

      {groups.map((g) => (
        <section key={g.value} aria-labelledby={`group-${g.value}`}>
          <h2 id={`group-${g.value}`} className="mb-3 text-lg font-semibold tracking-tight">
            {g.label} <span className="ml-0.5 text-sm font-normal text-muted">{g.clips.length}</span>
          </h2>
          <div className="grid items-start gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {g.clips.map((c) => (
              <ClipCard key={c.id} clip={c} job={job} k={k} playing={playing === c.id}
                onPlay={() => setPlaying(c.id)} onEdit={() => setEditing(c)} />
            ))}
          </div>
        </section>
      ))}

      <ClipEditor jobId={job.id} clip={editing} busy={active} onClose={() => setEditing(null)}
        onSaved={(c, rerender) => {
          k.replace(c);
          if (rerender) api.job(job.id).then(onJob, () => {});
        }} />
    </div>
  );
}

function Note({ children, action }: { children: React.ReactNode; action?: React.ReactNode }) {
  return (
    <div className="mt-3 flex items-start gap-2.5 rounded-xl border border-line bg-surface-2 p-3 text-xs leading-relaxed text-muted">
      <CircleAlert className="mt-0.5 size-3.5 shrink-0 text-warn" />
      <span className="min-w-0 flex-1 break-words">{children}</span>
      {action}
    </div>
  );
}

function ExportStatus({ ex, onCancel }: { ex: ExportState | null; onCancel: () => void }) {
  if (!ex) return null;
  const active = ex.status === "queued" || ex.status === "running";
  const cancelled = ex.status === "failed" && !!ex.message?.startsWith("Export cancelled");
  if (ex.status === "done" || cancelled) return null;  // the cards and "Download all" show the result
  return (
    <div role="status" className={cx("mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 rounded-xl border p-3 text-sm",
      active ? "border-line bg-surface-2" : "border-err/30 bg-err/5")}>
      {active ? <LoaderCircle className="size-4 animate-spin text-accent" /> : <CircleAlert className="size-4 text-err" />}
      <span className="font-medium">
        {!active ? "Export failed" : ex.status === "queued" ? "Export waiting for its turn" : "Exporting"}
        {active && ex.progress != null && ` · ${Math.floor(ex.progress * 100)}%`}
        {active && ex.queue.length > 0 && ` · ${ex.queue.length} more`}
      </span>
      {!active && ex.message && <span className="min-w-0 text-xs break-words text-muted">{ex.message}</span>}
      {active && (
        <button onClick={onCancel} className="ml-auto inline-flex items-center gap-1 text-xs font-medium text-muted hover:text-fg">
          <Square className="size-3 fill-current" /> Cancel
        </button>
      )}
    </div>
  );
}

/* ---------- one clip ---------- */

const SMALL = "inline-flex h-8 items-center justify-center gap-1.5 rounded-lg border px-2 text-xs font-medium whitespace-nowrap transition " +
  "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent disabled:opacity-50";
const PLAIN = "border-line-strong hover:bg-surface-2";

function ClipCard({ clip: c, job, k, playing, onPlay, onEdit }: {
  clip: Clip; job: Job; k: Clips; playing: boolean; onPlay: () => void; onEdit: () => void;
}) {
  const wide = !!c.landscape;
  const why = c.why || c.reason;
  return (
    <article aria-label={c.title}
      className={cx("fade-in flex flex-wrap overflow-hidden rounded-2xl border bg-surface shadow-card sm:flex-col sm:flex-nowrap",
        wide && "sm:col-span-2",
        c.review === "approved" ? "border-ok ring-1 ring-ok" : "border-line")}>
      <div className={cx("relative bg-black", wide ? "aspect-video w-full" : cx("aspect-[9/16] sm:w-full", playing ? "w-full" : "w-36"))}>
        <Video clip={c} playing={playing} onPlay={onPlay} outdated={!c.ready && !k.active && k.rendered} />
        {!playing && (
          <span className="pointer-events-none absolute right-2 bottom-2 rounded-md bg-black/75 px-1.5 py-0.5 font-mono text-[11px] font-medium text-white">
            {fmtTime(Math.round(c.duration))}
          </span>
        )}
      </div>

      <div className={cx("flex min-w-0 flex-1 flex-col gap-2 p-3", (wide || playing) && "basis-full sm:basis-auto")}>
        <h3 className="text-sm leading-snug font-semibold break-words">{c.title}</h3>
        <Quality clip={c} expected={!!job.formats?.length} />
        {why && <p className="line-clamp-4 text-xs leading-relaxed text-muted" title={why}>{why}</p>}
      </div>

      <div className="w-full space-y-2 px-3 pb-3">
        <Script clip={c} job={job} />
        <div className="grid grid-cols-2 gap-1.5">
          <button onClick={() => k.review(c, "approved")} aria-pressed={c.review === "approved"}
            className={cx(SMALL, c.review === "approved" ? "border-ok bg-ok/15 text-ok" : PLAIN)}>
            <Check className="size-3.5" strokeWidth={2.5} /> {c.review === "approved" ? "Approved" : "Approve"}
          </button>
          <button onClick={() => k.review(c, "rejected")} aria-pressed={c.review === "rejected"}
            className={cx(SMALL, c.review === "rejected" ? "border-err bg-err/10 text-err" : PLAIN)}>
            <X className="size-3.5" strokeWidth={2.5} /> {c.review === "rejected" ? "Rejected" : "Reject"}
          </button>
          <button onClick={onEdit} className={cx(SMALL, PLAIN)}><Pencil className="size-3.5" /> Edit</button>
          <DownloadButton clip={c} ex={job.export} disabled={k.active || !c.ready} onExport={() => k.exportClips([c.id])} />
        </div>
      </div>
    </article>
  );
}

/** A still until it's played: a video per card would use up the browser's connections. */
function Video({ clip: c, playing, onPlay, outdated }: { clip: Clip; playing: boolean; onPlay: () => void; outdated: boolean }) {
  if (!c.ready || !c.url) {
    return (
      <div className={cx("absolute inset-0 grid place-items-center p-3 text-center text-xs text-muted", outdated ? "bg-surface-2" : "shimmer")}>
        {outdated ? <span><RefreshCw className="mx-auto mb-1.5 size-4" />Out of date</span>
          : <span className="flex items-center gap-1.5"><LoaderCircle className="size-3.5 animate-spin" /> Making video</span>}
      </div>
    );
  }
  if (playing) return <video src={c.url} poster={c.thumb_url ?? undefined} controls autoPlay playsInline className="absolute inset-0 size-full" />;
  return (
    <button onClick={onPlay} aria-label={`Play ${c.title}`} className="group absolute inset-0 outline-none">
      {c.thumb_url && <img src={c.thumb_url} alt="" loading="lazy" decoding="async" className={cx("size-full object-cover", c.review === "rejected" && "opacity-40")} />}
      <span className="absolute inset-0 m-auto grid size-12 place-items-center rounded-full bg-black/55 text-white transition group-hover:scale-105 group-hover:bg-black/75 group-focus-visible:ring-3 group-focus-visible:ring-accent">
        <Play className="ml-0.5 size-5 fill-current" />
      </span>
    </button>
  );
}

const VERDICT = {
  ok: { icon: CircleCheck, label: "Checked, looks good", tone: "text-ok" },
  warn: { icon: TriangleAlert, label: "Check this", tone: "text-warn" },
  fail: { icon: CircleAlert, label: "Has a problem", tone: "text-err" },
};

function Quality({ clip: c, expected }: { clip: Clip; expected: boolean }) {
  if (!c.qa) return expected ? <p className="text-xs text-muted">Not checked yet</p> : null;
  const v = VERDICT[c.qa.verdict] ?? VERDICT.warn;
  const issues = c.qa.issues ?? [];
  return (
    <div className={cx("text-xs", v.tone)}>
      <p className="flex items-center gap-1.5 font-semibold"><v.icon className="size-3.5 shrink-0" /> {v.label}</p>
      {issues.length > 0 && (
        <ul className="mt-1 space-y-0.5 leading-snug text-fg">
          {issues.map((x, i) => <li key={`${x.code}-${i}`} className="break-words">{x.message}</li>)}
        </ul>
      )}
    </div>
  );
}

/** What the clip plays, shot by shot (times in the original video), and the words said. */
function Script({ clip: c, job }: { clip: Clip; job: Job }) {
  const parts: ClipPart[] = c.parts?.length ? c.parts
    : c.segments?.length ? c.segments.map(([start, end]) => ({ start, end })) : [{ start: c.start, end: c.end }];
  return (
    <details className="group border-t border-line pt-2">
      <summary className="flex cursor-pointer list-none items-center justify-between rounded-md py-0.5 text-xs font-medium text-muted hover:text-fg focus-visible:outline-2 focus-visible:outline-accent [&::-webkit-details-marker]:hidden">
        <span>Script · {plural(parts.length, "part")}</span>
        <ChevronDown className="size-3.5 transition group-open:rotate-180" />
      </summary>
      <ol className="mt-2 max-h-56 space-y-1.5 overflow-y-auto text-xs">
        {parts.map((p, i) => {
          const at = fmtTime(p.start);
          return (
            <li key={i} className="flex gap-2 leading-snug">
              {job.is_youtube ? (
                <a href={`https://youtu.be/${job.id}?t=${Math.floor(p.start)}`} target="_blank" rel="noreferrer"
                  title="Watch this part on YouTube" className="w-14 shrink-0 font-mono text-accent tabular-nums hover:underline">{at}</a>
              ) : <span className="w-14 shrink-0 font-mono text-muted tabular-nums">{at}</span>}
              <span className="min-w-0 flex-1 break-words">
                {p.beat && <span className="font-semibold capitalize">{p.beat}</span>}
                {p.beat && p.label && " · "}
                {p.label}
              </span>
              <span className="shrink-0 text-muted">{fmtDuration(p.end - p.start)}</span>
            </li>
          );
        })}
      </ol>
      {c.text && <p className="mt-2 max-h-32 overflow-y-auto border-l-2 border-line-strong pl-2 text-xs leading-relaxed text-muted">{c.text}</p>}
    </details>
  );
}

/** The finished file, or a button that makes it first. */
function DownloadButton({ clip: c, ex, disabled, onExport }: { clip: Clip; ex: ExportState | null; disabled: boolean; onExport: () => void }) {
  const toast = useToast();
  if (ex?.status === "running" && ex.current === c.id) {
    return <span role="status" className={cx(SMALL, "border-line text-muted")}><LoaderCircle className="size-3.5 animate-spin" /> {Math.floor((ex.progress ?? 0) * 100)}%</span>;
  }
  if ((ex?.status === "running" || ex?.status === "queued") && ex.queue.includes(c.id)) {
    return <span role="status" className={cx(SMALL, "border-line text-muted")}><LoaderCircle className="size-3.5 animate-spin" /> Waiting</span>;
  }
  if (c.final_url) {
    return <a href={c.final_url} download onClick={() => toast.ok("Download started")} className={cx(SMALL, PLAIN)}><Download className="size-3.5" /> Download</a>;
  }
  return (
    <button onClick={onExport} disabled={disabled} className={cx(SMALL, PLAIN)} title="Makes the full quality video, then you can download it">
      <Download className="size-3.5" /> Export
    </button>
  );
}
