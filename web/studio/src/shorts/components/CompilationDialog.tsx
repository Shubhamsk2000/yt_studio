import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Layers } from "lucide-react";
import { Modal } from "@kit/feedback";
import { Segmented, Select, TextArea } from "@kit/ui";
import { cx, errorText, navigate, useStored } from "@kit/lib";
import { api, jobHref, type Channel, type CompFormat } from "../api";
import { ChannelAvatar } from "./channel";
import { Button } from "./ui";

const MAX = 300;
const EXAMPLES = ["funniest moments", "top 5 times Speed got humbled", "most wholesome fan moments", "biggest rage moments"];

export const FORMATS: { value: CompFormat; label: string; hint: string }[] = [
  { value: "auto", label: "AI decides", hint: "A countdown when the theme is a ranking, a montage otherwise" },
  { value: "countdown", label: "Countdown", hint: "#5 … #1, the best moment last" },
  { value: "montage", label: "Montage", hint: "One fast flow of moments" },
];

/** "Make a compilation": a theme in, one Short out, built from the moments of every processed video. */
export function CompilationDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [theme, setTheme] = useState("");
  const [format, setFormat] = useState<CompFormat>("auto");
  const [moments, setMoments] = useState<number | null>(null);
  const [channels, setChannels] = useState<Channel[]>([]);
  const [channelId, setChannelId] = useStored<string>("new.channel", "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const busyRef = useRef(false);
  busyRef.current = busy;
  // stable: the Modal moves focus back to the page whenever onClose changes (every keystroke would lose focus)
  const close = useCallback(() => { if (!busyRef.current) onClose(); }, [onClose]);

  useEffect(() => {
    if (!open) return;
    setError(null);
    api.channels().then(setChannels).catch(() => setChannels([]));
  }, [open]);

  async function submit(e?: FormEvent) {
    e?.preventDefault();
    if (theme.trim().length < 3 || busy) return;
    setBusy(true);
    setError(null);
    try {
      const channel = channels.some((c) => c.id === channelId) ? channelId : undefined;
      const job = await api.createCompilation({ theme: theme.trim(), channel, format, moments });
      onClose();
      navigate(jobHref(job.id));
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open={open} onClose={close} title="New compilation"
      footer={
        <div className="flex items-center justify-end gap-2">
          <Button variant="ghost" onClick={close} disabled={busy}>Cancel</Button>
          <Button onClick={() => submit()} loading={busy} disabled={theme.trim().length < 3}>
            <Layers className="size-4" /> Build it
          </Button>
        </div>
      }>
      <form onSubmit={submit} className="space-y-5">
        <p className="text-sm text-muted">
          One Short made of the best moments from every video you've already processed. Say what it's about;
          the AI picks the moments, cuts each one tight and puts them in order.
        </p>
        <div>
          <TextArea value={theme} onChange={(e) => setTheme(e.target.value.slice(0, MAX))} rows={2} data-autofocus
            placeholder="e.g. funniest Speed moments" aria-label="What is the compilation about?"
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submit(); } }} />
          <div className="mt-2 flex flex-wrap gap-1.5">
            {EXAMPLES.map((x) => (
              <button key={x} type="button" onClick={() => setTheme(x)}
                className="rounded-full border border-line px-2.5 py-0.5 text-xs text-muted transition hover:border-line-strong hover:text-fg">
                {x}
              </button>
            ))}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <Segmented<CompFormat> value={format} onChange={setFormat} options={FORMATS} />
          <Select value={moments ?? ""} onChange={(e) => setMoments(e.target.value ? +e.target.value : null)} aria-label="How many moments">
            <option value="">4–6 moments</option>
            {[3, 4, 5, 6, 7, 8].map((n) => <option key={n} value={n}>{n} moments</option>)}
          </Select>
        </div>
        {channels.length > 0 && (
          <div>
            <h3 className="mb-2 text-xs font-medium tracking-wide text-muted uppercase">For channel</h3>
            <div className="flex flex-wrap gap-2" role="radiogroup">
              {[...channels, null].map((c) => {
                const id = c?.id ?? "none";
                const active = channelId === id || (!c && !channels.some((x) => x.id === channelId));
                return (
                  <button key={id} type="button" role="radio" aria-checked={active} onClick={() => setChannelId(id)}
                    className={cx("inline-flex items-center gap-2 rounded-xl border px-3 py-1.5 text-sm transition",
                      active ? "border-accent bg-accent-soft/60 ring-1 ring-accent" : "border-line hover:border-line-strong")}>
                    {c && <ChannelAvatar id={c.id} name={c.name} size="sm" className="ring-0" />}
                    {c ? c.name : "No channel"}
                  </button>
                );
              })}
            </div>
            <p className="mt-2 text-xs text-faint">Its title style, hashtags and edit style are used; its own videos' moments come first.</p>
          </div>
        )}
        {error && <p className="text-sm text-err" role="alert">{error}</p>}
      </form>
    </Modal>
  );
}
