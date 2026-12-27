import { useCallback, useMemo, useState } from "react";
import { CircleAlert, Layers, Search, X } from "lucide-react";
import { cx, useStored, usePoll } from "@kit/lib";
import { Button, Select } from "@kit/ui";
import type { Status } from "../../app/api";
import { api, isActive, type Job } from "../api";
import { JobCard } from "../components/JobCard";
import { UrlForm } from "../components/UrlForm";
import { CompilationDialog } from "../components/CompilationDialog";

type Filter = "all" | "active" | "you";

const FILTERS: { value: Filter; label: string; test: (j: Job) => boolean }[] = [
  { value: "all", label: "All", test: () => true },
  { value: "active", label: "Working", test: (j) => isActive(j.status) },
  { value: "you", label: "Needs you", test: (j) => !isActive(j.status) && (j.status !== "done" || j.stats.clips > j.stats.approved + j.stats.rejected) },
];
/** Search and channel choice only appear when there is enough to look through. */
const MANY = 8;

export function Home({ status }: { status?: Status }) {
  const jobs = usePoll(api.jobs, (d) => (d?.some((j) => isActive(j.status) || j.export?.status === "running") ? 2000 : 10000), "jobs");
  const system = usePoll(api.system, () => 60000, "system");
  const [q, setQ] = useState("");
  const [filter, setFilter] = useStored<Filter>("home.filter", "all");
  const [channel, setChannel] = useStored<string>("projects.channel", "all");
  const channels = usePoll(api.channels, () => 60000, "channels");
  const [compOpen, setCompOpen] = useState(false);
  const closeComp = useCallback(() => setCompOpen(false), []);  // stable: see CompilationDialog

  const missing = system.data && !system.data.ready ? system.data.checks.filter((c) => c.required && !c.ok) : [];
  const lowDisk = status && status.disk_free_gb < 3;
  const blocked = missing.length
    ? `Setup needed: ${missing.map((c) => c.name).join(", ")}. See System.`
    : lowDisk ? `Only ${status!.disk_free_gb} GB disk free: delete old projects first, on the System page.` : null;

  const list = jobs.data;
  const shown = useMemo(() => {
    const f = FILTERS.find((x) => x.value === filter) ?? FILTERS[0];
    const needle = q.trim().toLowerCase();
    return (list ?? [])
      .filter((j) => f.test(j) && (!needle || j.title.toLowerCase().includes(needle) || j.id.toLowerCase().includes(needle)))
      .filter((j) => channel === "all" || (channel === "none" ? !j.channel : j.channel === channel))
      .sort((a, b) => b.created_at.localeCompare(a.created_at));
  }, [list, filter, q, channel]);

  return (
    <>
      <section className="relative">
        <div className="hero-grid pointer-events-none absolute inset-x-0 -top-24 h-[480px]" aria-hidden />
        <div className="relative mx-auto flex max-w-2xl flex-col items-center px-4 pt-14 pb-10 text-center sm:pt-20 sm:pb-14">
          <h1 className="fade-in text-[2.4rem] leading-[1.05] font-semibold tracking-[-0.035em] sm:text-6xl">
            Long videos in.
            <br />
            <span className="bg-gradient-to-r from-faint via-faint to-accent bg-clip-text text-transparent">Shorts out.</span>
          </h1>
          <p className="fade-in mt-4 max-w-lg text-base text-pretty text-muted sm:text-lg">
            Paste a YouTube link or upload a video. You get vertical clips with captions, ready to post.
          </p>
          <div className="fade-in mt-8 w-full">
            <UrlForm blocked={blocked} />
            {list?.some((j) => j.kind !== "compilation" && j.stats.clips > 0) && (
              <button onClick={() => setCompOpen(true)} disabled={!!blocked}
                className="mt-4 inline-flex items-center gap-1.5 rounded text-xs text-muted hover:text-fg hover:underline focus-visible:outline-2 focus-visible:outline-accent disabled:opacity-50">
                <Layers className="size-3.5" /> Compilation from videos you already have
              </button>
            )}
            <CompilationDialog open={compOpen} onClose={closeComp} />
          </div>
        </div>
      </section>

      <section className="mx-auto max-w-6xl px-4 pb-20 sm:px-6">
        {system.error && !system.data && (
          <p className="mb-5 flex items-center gap-2 text-sm text-warn">
            <CircleAlert className="size-4" /> Couldn't run the setup checks: {system.error}
          </p>
        )}

        <div className="mb-5 flex flex-wrap items-center gap-3 border-b border-line pb-3">
          <h2 className="mr-auto text-sm font-semibold tracking-tight">
            Projects
          </h2>
          {list && list.length > 0 && (
            <>
              {list.length >= MANY && <label className="flex h-9 items-center gap-2 rounded-xl border border-line bg-surface px-2.5 text-sm focus-within:border-accent/60">
                <Search className="size-4 text-faint" />
                <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search" aria-label="Search projects"
                  className="w-32 bg-transparent outline-none placeholder:text-faint sm:w-44" />
                {q && <button onClick={() => setQ("")} aria-label="Clear search" className="text-faint hover:text-fg"><X className="size-3.5" /></button>}
              </label>}
              <div className="flex flex-wrap gap-1 rounded-xl bg-surface-2 p-1" role="group" aria-label="Show">
                {FILTERS.map((f) => {
                  const n = list.filter(f.test).length;
                  return (
                    <button key={f.value} aria-pressed={filter === f.value} onClick={() => setFilter(f.value)}
                      className={cx("rounded-lg px-2.5 py-1 text-xs font-medium transition",
                        filter === f.value ? "bg-surface text-fg shadow-card" : "text-muted hover:text-fg")}>
                      {f.label} <span className="font-mono text-faint">{n}</span>
                    </button>
                  );
                })}
              </div>
              {(channels.data?.length ?? 0) > 1 && (
                <Select value={channel} onChange={(e) => setChannel(e.target.value)} aria-label="Channel" className="w-auto">
                  <option value="all">All channels</option>
                  {channels.data!.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                  <option value="none">No channel</option>
                </Select>
              )}
            </>
          )}
        </div>

        {jobs.error && !list ? (
          <div className="rounded-2xl border border-err/30 bg-err/5 px-6 py-10 text-center">
            <p className="text-sm font-medium text-err">Couldn't load projects</p>
            <p className="mt-1 text-sm text-muted">{jobs.error}</p>
            <Button variant="outline" className="mt-4" onClick={jobs.reload}>Try again</Button>
          </div>
        ) : !list ? (
          <div className="grid grid-cols-1 gap-x-5 gap-y-8 sm:grid-cols-2 lg:grid-cols-3">
            {[0, 1, 2].map((i) => (
              <div key={i}>
                <div className="shimmer aspect-video rounded-2xl" />
                <div className="shimmer mt-3 h-4 w-3/4 rounded" />
              </div>
            ))}
          </div>
        ) : list.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-line-strong px-6 py-14 text-center">
            <p className="text-sm font-medium">No projects yet</p>
            <p className="mt-1 text-sm text-muted">Paste a link above to make your first set of shorts.</p>
          </div>
        ) : shown.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-line-strong px-6 py-10 text-center text-sm text-muted">
            No {filter !== "all" ? `“${FILTERS.find((f) => f.value === filter)?.label}” ` : ""}projects{q ? ` matching “${q}”` : ""}.{" "}
            <button className="font-medium text-accent hover:underline" onClick={() => { setQ(""); setFilter("all"); setChannel("all"); }}>Show all</button>
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-x-5 gap-y-8 sm:grid-cols-2 lg:grid-cols-3">
            {shown.map((j) => <JobCard key={j.id} job={j} channelName={(channels.data?.length ?? 0) < 2 ? undefined : channels.data?.find((c) => c.id === j.channel)?.name} />)}
          </div>
        )}
        {jobs.stale && <p className="mt-6 text-center text-xs text-warn">Showing the last known state: {jobs.error}</p>}
      </section>
    </>
  );
}
