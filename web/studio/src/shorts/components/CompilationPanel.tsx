import { useEffect, useState } from "react";
import { Layers, Pencil, Shuffle } from "lucide-react";
import { useConfirm, useToast } from "@kit/feedback";
import { Segmented, Select, TextArea } from "@kit/ui";
import { api, isActive, jobHref, type CompFormat, type CompilationData, type Job } from "../api";
import { errorText, fmtTime, Link } from "../lib";
import { FORMATS } from "./CompilationDialog";
import { Button, Card, CardHeader } from "./ui";

/** A compilation's theme and the moments it was built from; change the theme or pick again. */
export function CompilationPanel({ job, onJob }: { job: Job; onJob: (j: Job) => void }) {
  const [data, setData] = useState<CompilationData | null>(null);
  const [editing, setEditing] = useState(false);
  const [theme, setTheme] = useState("");
  const [format, setFormat] = useState<CompFormat>("auto");
  const [moments, setMoments] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const confirm = useConfirm();
  const active = isActive(job.status);
  const picked = job.stages.find((s) => s.key === "select")?.status;

  useEffect(() => {
    api.compilation(job.id).then(setData).catch(() => {});
  }, [job.id, picked, job.status]);

  function startEdit() {
    if (!data) return;
    setTheme(data.request.theme);
    setFormat(data.request.format);
    setMoments(data.request.moments);
    setEditing(true);
  }

  async function rebuild(body: { theme?: string; format?: CompFormat; moments?: number | null }, again: boolean) {
    const ok = await confirm({
      title: again ? "Pick the moments again?" : "Build it again with these changes?",
      body: "The AI picks the moments again and the compilation is rebuilt. Your review and edits of the current one are lost.",
      confirm: again ? "Pick again" : "Rebuild",
    });
    if (!ok) return;
    setBusy(true);
    try {
      onJob(await api.editCompilation(job.id, body));
      setEditing(false);
      toast.ok(again ? "Picking new moments" : "Rebuilding the compilation");
    } catch (e) {
      toast.err("Couldn't rebuild it", errorText(e));
    } finally {
      setBusy(false);
    }
  }

  const plan = data?.plan;
  return (
    <Card>
      <CardHeader
        title={<span className="inline-flex items-center gap-1.5"><Layers className="size-3.5 text-accent" /> Compilation</span>}
        aside={!editing && !active && data && (
          <button onClick={startEdit} className="inline-flex items-center gap-1 text-xs text-muted hover:text-fg">
            <Pencil className="size-3" /> Edit
          </button>
        )}
      />
      <div className="space-y-3 p-4 text-sm">
        {editing ? (
          <>
            <TextArea value={theme} onChange={(e) => setTheme(e.target.value.slice(0, 300))} rows={2} autoFocus aria-label="Theme" />
            <Segmented<CompFormat> value={format} onChange={setFormat} options={FORMATS} />
            <Select value={moments ?? ""} onChange={(e) => setMoments(e.target.value ? +e.target.value : null)} aria-label="How many moments">
              <option value="">4–6 moments</option>
              {[3, 4, 5, 6, 7, 8].map((n) => <option key={n} value={n}>{n} moments</option>)}
            </Select>
            <div className="flex gap-2">
              <Button onClick={() => rebuild({ theme: theme.trim(), format, moments }, false)} loading={busy} disabled={theme.trim().length < 3}>
                Rebuild
              </Button>
              <Button variant="ghost" onClick={() => setEditing(false)} disabled={busy}>Cancel</Button>
            </div>
          </>
        ) : (
          <>
            <p className="font-medium">“{data?.request.theme ?? job.title}”</p>
            {plan ? (
              <>
                <p className="text-xs text-muted">
                  {plan.format === "countdown" ? "Countdown" : "Montage"} · {plan.moments.length} moments · picked from{" "}
                  {plan.candidates} in {plan.videos} videos
                </p>
                <ol className="space-y-2">
                  {plan.moments.map((m, i) => (
                    <li key={i} className="flex gap-2.5">
                      <span className="w-7 shrink-0 font-mono text-xs font-semibold text-accent">{m.label || i + 1}</span>
                      <div className="min-w-0">
                        <p className="line-clamp-2 text-xs leading-snug" title={m.text}>“{m.text}”</p>
                        <p className="mt-0.5 truncate text-[11px] text-faint" title={m.why}>
                          {m.exists ? <Link to={jobHref(m.job)} className="hover:text-fg hover:underline">{m.video}</Link> : m.video}
                          {" "}· {fmtTime(m.pieces[0][0])} · {m.duration.toFixed(0)}s
                        </p>
                      </div>
                    </li>
                  ))}
                </ol>
              </>
            ) : (
              <p className="text-xs text-muted">{active ? "Picking the moments…" : "No moments picked yet."}</p>
            )}
            {!active && (
              <Button variant="outline" onClick={() => rebuild({}, true)} loading={busy}>
                <Shuffle className="size-4" /> Pick again
              </Button>
            )}
          </>
        )}
      </div>
    </Card>
  );
}
