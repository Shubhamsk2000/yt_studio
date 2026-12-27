import { useCallback, useEffect, useMemo, useState } from "react";
import { ArrowRight, CircleAlert, FileVideo } from "lucide-react";
import { Modal } from "@kit/feedback";
import { Alert, Select } from "@kit/ui";
import { errorText, fmtBytes, fmtDuration, navigate, useStored } from "@kit/lib";
import { api, jobHref, type Channel, type CreateOptions, type Probe, type Writer } from "../api";
import { mainType, newPlan, planBody, planProblem, type Plan } from "../plan";
import { PlanPicker } from "./PlanPicker";
import { Button, StatusBadge } from "./ui";

export type NewSource = { kind: "url"; url: string } | { kind: "file"; file: File };

const GAME_WORDS = /\b(gameplay|gaming|let'?s ?play|playthrough|walkthrough|speedrun|minecraft|fortnite|valorant|gta|roblox|warzone)\b/i;

/** The video in one line: picture, title, channel and length. */
function VideoRow({ source, probe, loading }: { source: NewSource; probe: Probe | null; loading: boolean }) {
  const fileUrl = useMemo(() => (source.kind === "file" ? URL.createObjectURL(source.file) : null), [source]);
  const [fileSecs, setFileSecs] = useState<number | null>(null);
  useEffect(() => () => { if (fileUrl) URL.revokeObjectURL(fileUrl); }, [fileUrl]);
  const facts = source.kind === "file"
    ? [fmtBytes(source.file.size), fileSecs ? fmtDuration(fileSecs) : null]
    : [probe?.channel, probe?.duration ? fmtDuration(probe.duration) : null, probe?.is_live ? "Live now" : null];
  return (
    <div className="flex items-center gap-3">
      <div className="aspect-video w-24 shrink-0 overflow-hidden rounded-lg border border-line bg-surface-2">
        {loading ? <div className="shimmer size-full" />
          : fileUrl ? (
            <video src={`${fileUrl}#t=1`} muted preload="metadata" playsInline className="size-full object-cover"
              onLoadedMetadata={(e) => setFileSecs(e.currentTarget.duration)} />
          ) : probe?.thumbnail ? (
            <img src={probe.thumbnail} alt="" className="size-full object-cover" referrerPolicy="no-referrer" />
          ) : <div className="grid size-full place-items-center text-faint"><FileVideo className="size-5" /></div>}
      </div>
      <div className="min-w-0 flex-1">
        <p className="line-clamp-2 text-sm leading-snug font-semibold break-words">
          {source.kind === "file" ? source.file.name : probe?.title ?? source.url}
        </p>
        <p className="mt-0.5 text-xs text-muted">{loading ? "Looking up the video…" : facts.filter(Boolean).join(" · ")}</p>
      </div>
    </div>
  );
}

/** Opens for a pasted link or a picked file: every choice on one screen. */
export function NewProjectDialog({ source, onClose, onStart, busy, error }: {
  source: NewSource | null;
  onClose: () => void;
  onStart: (options: CreateOptions) => void;
  busy: boolean;
  error: string | null;
}) {
  const [probe, setProbe] = useState<Probe | null>(null);
  const [probeErr, setProbeErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [writer, setWriter] = useStored<Writer>("new.writer", "auto");
  const [plan, setPlan] = useState<Plan>(() => newPlan(writer));
  const [channels, setChannels] = useState<Channel[]>([]);
  const [channelId, setChannelId] = useStored<string>("new.channel", "");

  useEffect(() => {
    if (!source) return;
    let live = true;
    api.channels().then((cs) => live && setChannels(cs), () => {});
    return () => { live = false; };
  }, [source]);

  useEffect(() => {
    setProbe(null);
    setProbeErr(null);
    setLoading(false);
    if (!source) return;
    const fresh = newPlan(writer);
    if (source.kind === "file") {
      setPlan({ ...fresh, type: GAME_WORDS.test(source.file.name) ? "gameplay" : null });
      return;
    }
    setPlan(fresh);
    let live = true;
    setLoading(true);
    api.probe(source.url).then(
      // a kind chosen while the link was being looked up stays
      (p) => { if (live) { setProbe(p); setPlan((old) => ({ ...old, type: old.type ?? mainType(p.suggested_type) })); } },
      (e) => live && setProbeErr(errorText(e)),
    ).finally(() => live && setLoading(false));
    return () => { live = false; };
  }, [source]);  // eslint-disable-line react-hooks/exhaustive-deps

  const close = useCallback(() => { if (!busy) onClose(); }, [busy, onClose]);  // stable: Modal refocuses when it changes
  const existing = probe?.job ?? null;
  const problem = planProblem(plan);
  // one channel: it's used; more: the last one picked, else the first
  const channel = channels.length > 1 && channelId === "none" ? null : channels.find((c) => c.id === channelId) ?? channels[0] ?? null;

  function change(p: Plan) {
    setPlan(p);
    if (p.writer !== plan.writer) setWriter(p.writer);
  }

  return (
    <Modal open={!!source} onClose={close} title="New project" wide footer={existing ? (
      <>
        <Button variant="ghost" onClick={onClose}>Cancel</Button>
        <Button onClick={() => navigate(jobHref(existing.id))}>Open project <ArrowRight className="size-4" /></Button>
      </>
    ) : (
      <>
        <span className="mr-auto text-xs text-muted">{loading || probeErr ? "" : problem}</span>
        <Button variant="ghost" onClick={close} disabled={busy}>Cancel</Button>
        <Button onClick={() => onStart({ ...planBody(plan), channel: channel?.id })}
          disabled={!!problem || loading || !!probeErr} loading={busy}>
          {source?.kind === "file" ? "Upload and start" : "Start"} {!busy && <ArrowRight className="size-4" />}
        </Button>
      </>
    )}>
      {source && (
        <div className="space-y-5">
          <VideoRow source={source} probe={probe} loading={loading} />
          {probeErr ? (
            <Alert><span className="inline-flex items-start gap-2"><CircleAlert className="mt-0.5 size-4 shrink-0" />{probeErr}</span></Alert>
          ) : existing ? (
            <div className="flex flex-wrap items-center gap-3 rounded-xl border border-line bg-surface-2 px-3.5 py-3 text-sm">
              <span className="font-medium">You already have a project for this video.</span>
              <StatusBadge job={existing} />
              <span className="basis-full text-xs text-muted">Open it and use “Make again” to get different clips.</span>
            </div>
          ) : (
            <>
              <PlanPicker plan={plan} onChange={change} suggested={probe ? mainType(probe.suggested_type) : null} disabled={busy} />
              {channels.length > 1 && (
                <label className="flex flex-wrap items-center gap-3 text-sm font-semibold tracking-tight">
                  For which channel?
                  <Select value={channel?.id ?? "none"} onChange={(e) => setChannelId(e.target.value)} disabled={busy} className="font-normal">
                    {channels.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                    <option value="none">No channel</option>
                  </Select>
                </label>
              )}
            </>
          )}
          {error && <Alert>{error}</Alert>}
        </div>
      )}
    </Modal>
  );
}
