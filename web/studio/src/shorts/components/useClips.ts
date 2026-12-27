import { useConfirm, useToast } from "@kit/feedback";
import { api, isActive, isExporting, type Clip, type ClipsData, type Job, type Review } from "../api";
import { errorText, plural, usePoll } from "../lib";

/** A project's clips and everything that can be done with them (shared by the grid and the Advanced tools). */
export function useClips(job: Job, onJob: (j: Job) => void) {
  const select = job.stages.find((s) => s.key === "select");
  const render = job.stages.find((s) => s.key === "render");
  const picked = select?.status === "done";
  const active = isActive(job.status);
  const exporting = isExporting(job);
  const toast = useToast();
  const confirm = useConfirm();

  const { data, setData, error, reload } = usePoll<ClipsData | null>(
    () => (picked ? api.clips(job.id) : Promise.resolve(null)),
    () => (render?.status === "running" || exporting ? 3000 : null),
    `${job.id}:${select?.status}:${render?.status}:${job.export?.status}:${job.export?.files.length}:${job.export?.current}:${job.updated_at.slice(0, 16)}`,
  );
  const clips = data?.clips ?? [];
  const patch = (fn: (c: Clip) => Clip) => setData((d) => d && { ...d, clips: d.clips.map(fn) });

  async function attempt(fn: () => Promise<Job>, failed: string, ok?: string) {
    try {
      onJob(await fn());
      if (ok) toast.info(ok);
    } catch (e) {
      toast.err(failed, errorText(e));
    }
  }

  async function review(clip: Clip, value: Review) {
    const next = clip.review === value ? null : value;
    patch((c) => (c.id === clip.id ? { ...c, review: next } : c));
    try {
      await api.review(job.id, clip.id, next);
    } catch (e) {
      patch((c) => (c.id === clip.id ? { ...c, review: clip.review } : c));
      toast.err("Not saved", errorText(e));
    }
  }

  async function reviewAll(value: Review, list: Clip[]) {
    if (!list.length) return;
    const before = new Map(list.map((c) => [c.id, c.review]));
    patch((c) => (before.has(c.id) ? { ...c, review: value } : c));
    try {
      const r = await api.reviews(job.id, [...before.keys()], value);
      toast.ok(`${plural(r.updated, "clip")} ${value ?? "reset"}`);
    } catch (e) {
      patch((c) => (before.has(c.id) ? { ...c, review: before.get(c.id) ?? null } : c));
      toast.err("Not saved", errorText(e));
    }
  }

  async function repick() {
    const ok = await confirm({
      title: "Pick the moments again?",
      body: "New clips replace the current ones and your approvals. Exported files stay.",
      confirm: "Pick again",
      danger: clips.some((c) => c.review),
    });
    if (ok) await attempt(() => api.reselect(job.id), "Couldn't pick again");
  }

  return {
    data, clips, error, reload, picked, active, exporting,
    selecting: select?.status === "running", failed: select?.status === "failed",
    rendered: render?.status === "done",
    review, reviewAll, repick,
    replace: (clip: Clip) => patch((c) => (c.id === clip.id ? clip : c)),
    /** Full quality: these clips, or null = every approved one. */
    exportClips: (ids: string[] | null) =>
      attempt(() => api.exportClips(job.id, ids), "Couldn't start the export", ids ? "Making the full quality video" : "Exporting the approved clips"),
    stopExport: () => attempt(() => api.stopExport(job.id), "Couldn't cancel"),
    rerender: () => attempt(() => api.rerender(job.id), "Couldn't rebuild the videos", "Rebuilding every video"),
  };
}

export type Clips = ReturnType<typeof useClips>;
