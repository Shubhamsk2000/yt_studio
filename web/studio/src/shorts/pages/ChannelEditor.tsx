import { useEffect, useMemo, useState, type ReactNode } from "react";
import {
  ArrowLeft, ArrowUpRight, BookOpen, Clapperboard, Film, Gamepad2, Mic, Scissors, Sparkles, Trash2, Users, Zap,
} from "lucide-react";
import { useConfirm, useToast } from "@kit/feedback";
import { cx, errorText, Link, navigate, plural, timeAgo, usePoll } from "@kit/lib";
import { Alert, Button, Empty, Input, Kbd, Segmented, TextArea, Toggle } from "@kit/ui";
import { api, type Channel, type ChannelFields, type ChannelsMeta, type ChannelTemplate, type VideoType } from "../api";
import { ChannelAvatar, ChannelCover, channelHue, ListInput, OptionCard, TagInput } from "../components/channel";
import { startProjectFor, TemplateButton } from "./ChannelsPage";

const BLANK: ChannelFields = {
  name: "", handle: "", url: "", language: "en", niche: "", creators: [], format: "moments", style: "clean",
  video_type: null, title_style: "", title_examples: [], hashtags: ["#shorts"], watermark: true, sources: [],
  settings_yaml: "",
};

const TYPE_ICON: Record<string, ReactNode> = {
  gameplay: <Gamepad2 className="size-4" />, talking: <Users className="size-4" />,
  podcast: <Mic className="size-4" />, other: <Film className="size-4" />,
};
const TYPE_LABEL: Record<string, string> = { gameplay: "Gameplay", talking: "People on camera", podcast: "Podcast", other: "Other" };

/** Nested settings (from a template) as YAML for the Advanced box. JSON strings are valid YAML scalars. */
function toYaml(o: object, indent = 0): string {
  return Object.entries(o).map(([k, v]) => v && typeof v === "object" && !Array.isArray(v)
    ? `${" ".repeat(indent)}${k}:\n${toYaml(v, indent + 2)}`
    : `${" ".repeat(indent)}${k}: ${JSON.stringify(v)}`).join("\n") + (indent ? "" : "\n");
}

function fromTemplate(t: ChannelTemplate | null): ChannelFields {
  if (!t) return { ...BLANK };
  const { settings, ...rest } = t.channel;
  return { ...BLANK, ...rest, settings_yaml: settings ? toYaml(settings) : "" };
}

function fields(c: Channel): ChannelFields {
  const { id: _i, projects: _p, clips: _c, approved: _a, exported: _e, last_project_at: _l, ...f } = c;
  return f;
}

const isYouTube = (s: string) => /^https?:\/\/(www\.|m\.)?youtube\.com\/(@[\w.-]+|channel\/[\w-]+|c\/[\w.-]+|user\/[\w.-]+)\/?/i.test(s);
const toChannelUrl = (s: string) => {
  const t = s.trim();
  if (/^@[\w.-]+$/.test(t)) return `https://www.youtube.com/${t}`;
  return t;
};

export function ChannelEditor({ id }: { id: string }) {
  const isNew = id === "new";
  const list = usePoll(api.channels, () => null, "channel-editor");
  const meta = usePoll(api.channelsMeta, () => null, "channels-meta");
  const channel = isNew ? null : list.data?.find((c) => c.id === id) ?? null;
  const templateKey = new URLSearchParams(useSearch()).get("template");

  if (list.error && !list.data) {
    return <Shell><Alert>{list.error}</Alert></Shell>;
  }
  if (!list.data || !meta.data) {
    return (
      <Shell>
        <div className="shimmer h-40 rounded-3xl" />
        <div className="shimmer mt-6 h-96 rounded-2xl" />
      </Shell>
    );
  }
  if (!isNew && !channel) {
    return (
      <Shell>
        <Empty icon={<Clapperboard className="size-5" />} title="This channel doesn't exist">
          <Link to="/channels" className="font-medium text-accent hover:underline">Back to channels</Link>
        </Empty>
      </Shell>
    );
  }
  if (isNew && !templateKey) return <Shell><PickTemplate meta={meta.data} /></Shell>;
  const template = meta.data.templates.find((t) => t.key === templateKey) ?? null;
  return (
    <Form
      key={channel?.id ?? `new-${templateKey}`}
      channel={channel}
      initial={channel ? fields(channel) : fromTemplate(template)}
      meta={meta.data}
      onSaved={() => list.reload()}
    />
  );
}

/** location.search, kept current (the router only follows the path). */
function useSearch() {
  const [s, setS] = useState(location.search);
  useEffect(() => {
    const on = () => setS(location.search);
    window.addEventListener("popstate", on);
    return () => window.removeEventListener("popstate", on);
  }, []);
  return s;
}

function Shell({ children }: { children: ReactNode }) {
  return (
    <div className="mx-auto max-w-6xl px-4 py-8 sm:px-6 sm:py-10">
      <Link to="/channels" className="mb-6 inline-flex items-center gap-1.5 text-sm text-muted hover:text-fg">
        <ArrowLeft className="size-4" /> Channels
      </Link>
      {children}
    </div>
  );
}

function PickTemplate({ meta }: { meta: ChannelsMeta }) {
  return (
    <div className="fade-in mx-auto max-w-3xl">
      <p className="mb-2 text-xs font-semibold tracking-wider text-accent uppercase">New channel</p>
      <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">What kind of channel is it?</h1>
      <p className="mt-3 text-muted">A template fills in the format, the edit style and the title voice. You can change all of it next.</p>
      <div className="mt-8 grid grid-cols-1 gap-3 sm:grid-cols-2">
        {meta.templates.map((t) => (
          <TemplateButton key={t.key} t={t} onClick={() => navigate(`/channels/new?template=${t.key}`, { replace: true })} />
        ))}
        <TemplateButton t={{ key: "blank", label: "Blank channel", blurb: "Start from nothing and set everything yourself", channel: {} }}
          onClick={() => navigate("/channels/new?template=blank", { replace: true })} />
      </div>
    </div>
  );
}

function Form({ channel, initial, meta, onSaved }: {
  channel: Channel | null; initial: ChannelFields; meta: ChannelsMeta; onSaved: () => void;
}) {
  const toast = useToast();
  const confirm = useConfirm();
  const [saved, setSaved] = useState(initial);
  const [f, setF] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [touched, setTouched] = useState(false);
  const isNew = !channel;
  const dirty = useMemo(() => JSON.stringify(f) !== JSON.stringify(saved), [f, saved]);
  const set = <K extends keyof ChannelFields>(k: K, v: ChannelFields[K]) => setF((p) => ({ ...p, [k]: v }));

  const nameErr = touched && !f.name.trim() ? "Give the channel a name" : null;
  const urlErr = f.url && !isYouTube(f.url) ? "Paste the channel's address, like https://www.youtube.com/@YourChannel" : null;
  const previewId = channel?.id ?? (f.name.toLowerCase().replace(/[^a-z0-9]+/g, "-") || "new");

  useEffect(() => {  // closing the tab with unsaved edits: ask first
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  async function save() {
    setTouched(true);
    if (!f.name.trim() || urlErr || busy) return;
    setBusy(true);
    setError(null);
    const body: ChannelFields = { ...f, name: f.name.trim(), title_examples: f.title_examples.map((t) => t.trim()).filter(Boolean) };
    try {
      if (isNew) {
        const c = await api.createChannel(body);
        setSaved(f);
        toast.ok(`${c.name} is ready`, "Start a project and pick it as the channel");
        onSaved();
        navigate(`/channels/${encodeURIComponent(c.id)}`, { replace: true });
      } else {
        const c = await api.updateChannel(channel.id, body);
        const next = fields(c);
        setSaved(next);
        setF(next);
        toast.ok("Saved", "New projects use it; projects already made keep their shorts until you re-run them");
        onSaved();
      }
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
        e.preventDefault();
        save();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  async function remove() {
    if (!channel) return;
    const ok = await confirm({
      title: `Delete ${channel.name}?`,
      body: channel.projects
        ? `Its ${plural(channel.projects, "project")} and their shorts stay; they'll show as "No channel". The channel's file is kept in data/channels/.deleted.`
        : "The channel's file is kept in data/channels/.deleted, in case.",
      confirm: "Delete channel",
      danger: true,
    });
    if (!ok) return;
    try {
      await api.deleteChannel(channel.id);
      toast.ok(`${channel.name} deleted`);
      navigate("/channels");
    } catch (e) {
      toast.err("Couldn't delete the channel", errorText(e));
    }
  }

  return (
    <div className="mx-auto max-w-6xl px-4 py-8 pb-32 sm:px-6 sm:py-10 sm:pb-32">
      <Link to="/channels" className="mb-6 inline-flex items-center gap-1.5 text-sm text-muted hover:text-fg">
        <ArrowLeft className="size-4" /> Channels
      </Link>

      {/* header */}
      <section className="fade-in overflow-hidden rounded-3xl border border-line bg-surface shadow-card">
        <ChannelCover id={previewId} className="h-24 sm:h-28" />
        <div className="flex flex-wrap items-end gap-4 px-5 pb-5 sm:px-7">
          <ChannelAvatar id={previewId} name={f.name || "New channel"} size="xl" className="-mt-10 ring-4" />
          <div className="min-w-0 flex-1">
            <p className="text-xs font-semibold tracking-wider text-accent uppercase">{isNew ? "New channel" : "Channel"}</p>
            <h1 className="truncate text-2xl font-semibold tracking-tight sm:text-3xl">{f.name || "Untitled channel"}</h1>
            <p className="truncate text-sm text-muted">{f.handle || "@handle"}{channel?.last_project_at && ` · last project ${timeAgo(channel.last_project_at)}`}</p>
          </div>
          <div className="flex flex-wrap gap-2">
            {f.url && !urlErr && (
              <a href={f.url} target="_blank" rel="noreferrer"
                className="inline-flex h-9 items-center gap-1.5 rounded-xl border border-line-strong bg-surface px-3.5 text-sm font-medium hover:bg-surface-2">
                YouTube <ArrowUpRight className="size-4" />
              </a>
            )}
            {channel && (
              <Button onClick={() => startProjectFor(channel.id)} disabled={dirty} title={dirty ? "Save your changes first" : undefined}>
                <Clapperboard className="size-4" /> New project
              </Button>
            )}
          </div>
        </div>
        {channel && (
          <div className="grid grid-cols-2 border-t border-line sm:grid-cols-4">
            {[["Projects", channel.projects], ["Clips found", channel.clips], ["Approved", channel.approved], ["Exported in HD", channel.exported]].map(([l, v], i) => (
              <div key={l} className={cx("px-5 py-3 sm:px-7", i > 0 && "sm:border-l", i % 2 === 1 && "border-l", i >= 2 && "border-t sm:border-t-0", "border-line")}>
                <div className="font-mono text-xl font-semibold tabular-nums">{v}</div>
                <div className="text-xs text-muted">{l}</div>
              </div>
            ))}
          </div>
        )}
      </section>

      <div className="mt-8 grid grid-cols-1 gap-8 lg:grid-cols-[1fr_300px]">
        <div className="min-w-0 space-y-6">
          <Section n={1} title="Basics" sub="Who the channel is. The handle is shown small on every short.">
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <Labeled label="Channel name" error={nameErr}>
                <Input value={f.name} onChange={(e) => set("name", e.target.value)} onBlur={() => setTouched(true)}
                  placeholder="Best Edits" aria-label="Channel name" aria-invalid={!!nameErr} autoFocus={isNew} />
              </Labeled>
              <Labeled label="Handle">
                <Input value={f.handle} placeholder="@YourChannel" aria-label="Handle"
                  onChange={(e) => set("handle", e.target.value.replace(/\s/g, ""))}
                  onBlur={() => f.handle && !f.handle.startsWith("@") && set("handle", "@" + f.handle)} />
              </Labeled>
            </div>
            <Labeled label="YouTube address" error={urlErr} hint={!f.url && f.handle.length > 1 ? (
              <button type="button" className="font-medium text-accent hover:underline" onClick={() => set("url", toChannelUrl(f.handle))}>
                Use youtube.com/{f.handle}
              </button>
            ) : undefined}>
              <Input value={f.url} onChange={(e) => set("url", e.target.value.trim())} placeholder="https://www.youtube.com/@YourChannel" aria-label="YouTube address" aria-invalid={!!urlErr} />
            </Labeled>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-[auto_1fr]">
              <Labeled label="Language of the shorts">
                <Segmented value={f.language} onChange={(v) => set("language", v)}
                  options={meta.languages.map((l) => ({ value: l.id, label: l.label }))} />
              </Labeled>
            </div>
          </Section>

          <Section n={2} title="What the shorts are about" sub="The AI reads this to decide which moments are worth a short.">
            <Labeled label="Niche" hint="One or two sentences: what kind of moments, and what makes them good.">
              <TextArea aria-label="Niche" value={f.niche} onChange={(e) => set("niche", e.target.value)} rows={3}
                placeholder="The funniest moments of big YouTubers: fails, pranks, savage replies and chaotic reactions…" />
            </Labeled>
            <Labeled label="Creators you clip" hint="Names the AI should recognise. Press Enter after each.">
              <TagInput value={f.creators} onChange={(v) => set("creators", v)} placeholder="MrBeast, iShowSpeed…" ariaLabel="Creators" />
            </Labeled>
            <Labeled label="Source channels" hint="The YouTube channels you take videos from. Paste a link or an @handle.">
              <TagInput value={f.sources} onChange={(v) => set("sources", v)} placeholder="https://www.youtube.com/@MrBeast"
                ariaLabel="Source channels" normalize={(s) => toChannelUrl(s.trim())}
                invalid={(s) => (isYouTube(s) ? null : `“${s}” isn't a YouTube channel address`)} />
            </Labeled>
            <Labeled label="Usual kind of video" hint="Preselected in the New project dialog. Gameplay gets the facecam layouts.">
              <div role="radiogroup" className="flex flex-wrap gap-2">
                {[...meta.video_types.map((t) => t.id), ""].map((id) => {
                  const active = (f.video_type ?? "") === id;
                  return (
                    <button key={id || "ask"} type="button" role="radio" aria-checked={active}
                      onClick={() => set("video_type", (id || null) as VideoType | null)}
                      className={cx("inline-flex h-9 items-center gap-2 rounded-xl border px-3 text-sm font-medium transition",
                        active ? "border-accent bg-accent-soft/60 text-accent ring-1 ring-accent" : "border-line bg-surface text-muted hover:border-line-strong hover:text-fg")}>
                      {TYPE_ICON[id] ?? <Sparkles className="size-4" />}{TYPE_LABEL[id] ?? "Ask each time"}
                    </button>
                  );
                })}
              </div>
            </Labeled>
          </Section>

          <Section n={3} title="Format and edit style" sub="How each short is cut, and how it looks.">
            <Labeled label="Format">
              <div role="radiogroup" className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                {meta.formats.map((o) => (
                  <OptionCard key={o.id} active={f.format === o.id} onClick={() => set("format", o.id as ChannelFields["format"])}
                    title={o.label} blurb={o.blurb} icon={o.id === "story" ? <BookOpen className="size-4" /> : <Scissors className="size-4" />} />
                ))}
              </div>
            </Labeled>
            <Labeled label="Edit style">
              <div role="radiogroup" className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                {meta.styles.map((o) => (
                  <OptionCard key={o.id} active={f.style === o.id} onClick={() => set("style", o.id)}
                    title={o.label} blurb={o.blurb} icon={o.id === "viral" ? <Zap className="size-4" /> : <Sparkles className="size-4" />}>
                    <ul className="mt-3 space-y-1">
                      {o.features?.map((x) => (
                        <li key={x} className="flex items-center gap-2 text-xs text-muted">
                          <span className={cx("size-1 rounded-full", f.style === o.id ? "bg-accent" : "bg-faint")} />{x}
                        </li>
                      ))}
                    </ul>
                  </OptionCard>
                ))}
              </div>
            </Labeled>
            <Toggle checked={f.watermark} onChange={(v) => set("watermark", v)}
              label={<span>Show the handle on the video <span className="text-muted">(makes reuploads credit you)</span></span>} />
          </Section>

          <Section n={4} title="Titles and hashtags" sub="The AI writes every title in this voice, guided by the examples.">
            <Labeled label="Title voice">
              <TextArea aria-label="Title voice" value={f.title_style} onChange={(e) => set("title_style", e.target.value)} rows={2}
                placeholder="Promise the payoff, don't describe the scene. At most 55 characters, then 1-2 emojis." />
            </Labeled>
            <Labeled label="Example titles" hint="Titles that did well, yours or from channels you look up to. 3-6 is plenty.">
              <ListInput value={f.title_examples} onChange={(v) => set("title_examples", v)} placeholder="The ENDING is crazy 💀🔥" addLabel="Add an example" />
            </Labeled>
            <Labeled label="Hashtags" hint="Added to every description.">
              <TagInput value={f.hashtags} onChange={(v) => set("hashtags", v)} placeholder="#shorts" ariaLabel="Hashtags"
                normalize={(s) => { const t = s.trim().replace(/\s+/g, "").replace(/^#*/, ""); return t ? `#${t}` : ""; }} />
            </Labeled>
          </Section>

          <details className="group rounded-2xl border border-line bg-surface shadow-card">
            <summary className="flex cursor-pointer list-none items-center gap-3 px-5 py-4 sm:px-6">
              <span className="grid size-7 place-items-center rounded-lg bg-surface-2 font-mono text-xs text-muted">5</span>
              <span className="min-w-0 flex-1">
                <span className="block text-sm font-semibold tracking-tight">Advanced settings</span>
                <span className="block text-xs text-muted">Override any studio setting for this channel only (YAML, same sections as Settings)</span>
              </span>
              <span className="text-xs text-muted transition group-open:rotate-90">▸</span>
            </summary>
            <div className="border-t border-line px-5 py-4 sm:px-6">
              <TextArea aria-label="Advanced settings" value={f.settings_yaml} onChange={(e) => set("settings_yaml", e.target.value)} rows={8} spellCheck={false}
                className="font-mono text-xs" placeholder={"audio:\n  loudness_lufs: -11\nreframe:\n  fit_fraction: 0.9"} />
              <p className="mt-2 text-xs text-muted">Checked when you save: a wrong name or value is refused with the reason.</p>
            </div>
          </details>

          {channel && (
            <section className="flex flex-wrap items-center gap-4 rounded-2xl border border-err/25 bg-err/5 px-5 py-4 sm:px-6">
              <div className="min-w-0 flex-1">
                <h2 className="text-sm font-semibold text-err">Delete this channel</h2>
                <p className="text-xs text-muted">Its projects and shorts stay. The file is kept in data/channels/.deleted.</p>
              </div>
              <Button variant="outline" onClick={remove} className="text-err"><Trash2 className="size-4" /> Delete</Button>
            </section>
          )}
        </div>

        <aside className="hidden lg:block">
          <div className="sticky top-20">
            <p className="mb-3 text-xs font-medium tracking-wide text-muted uppercase">Preview</p>
            <ShortPreview f={f} id={previewId} />
            <p className="mt-3 text-center text-xs text-faint">A rough look, not a render</p>
          </div>
        </aside>
      </div>

      {/* save bar */}
      <div className={cx(
        "fixed inset-x-0 bottom-0 z-30 transition-transform duration-300",
        dirty || isNew ? "translate-y-0" : "translate-y-full",
      )}>
        <div className="mx-auto max-w-6xl px-4 pb-4 sm:px-6">
          <div className="flex flex-wrap items-center gap-3 rounded-2xl border border-line-strong bg-surface/95 px-4 py-3 shadow-card backdrop-blur-xl">
            <span className="flex min-w-0 flex-1 items-center gap-2 text-sm">
              <span className={cx("size-2 shrink-0 rounded-full", error ? "bg-err" : "bg-warn")} />
              <span className="truncate">{error ?? (isNew ? "New channel, not saved yet" : "Unsaved changes")}</span>
            </span>
            <span className="hidden text-xs text-faint sm:inline"><Kbd>Ctrl</Kbd> <Kbd>S</Kbd></span>
            {isNew ? (
              <Button variant="ghost" onClick={() => navigate("/channels")}>Cancel</Button>
            ) : (
              <Button variant="ghost" onClick={() => { setF(saved); setError(null); }} disabled={busy}>Discard</Button>
            )}
            <Button onClick={save} loading={busy} disabled={!!urlErr}>{isNew ? "Create channel" : "Save changes"}</Button>
          </div>
        </div>
      </div>
    </div>
  );
}

function Section({ n, title, sub, children }: { n: number; title: string; sub: string; children: ReactNode }) {
  return (
    <section className="fade-in rounded-2xl border border-line bg-surface shadow-card">
      <header className="flex items-center gap-3 border-b border-line px-5 py-4 sm:px-6">
        <span className="grid size-7 place-items-center rounded-lg bg-surface-2 font-mono text-xs text-muted">{n}</span>
        <div className="min-w-0">
          <h2 className="text-sm font-semibold tracking-tight">{title}</h2>
          <p className="text-xs text-muted">{sub}</p>
        </div>
      </header>
      <div className="space-y-5 px-5 py-5 sm:px-6">{children}</div>
    </section>
  );
}

function Labeled({ label, hint, error, children }: { label: string; hint?: ReactNode; error?: string | null; children: ReactNode }) {
  return (
    <div role="group" aria-label={label}>
      <span className="mb-1.5 block text-sm font-medium">{label}</span>
      {children}
      {error ? <span className="mt-1.5 block text-xs text-err">{error}</span>
        : hint && <span className="mt-1.5 block text-xs leading-relaxed text-muted">{hint}</span>}
    </div>
  );
}

/** A phone-sized sketch of a short from this channel: caption, effects, watermark, title. */
function ShortPreview({ f, id }: { f: ChannelFields; id: string }) {
  const hue = channelHue(id);
  const viral = f.style === "viral";
  const title = f.title_examples.find((t) => t.trim()) || "Your title shows here";
  return (
    <div className="relative mx-auto aspect-[9/16] w-full max-w-[280px] overflow-hidden rounded-[28px] border-[6px] border-zinc-900 bg-zinc-900 shadow-2xl">
      <div className={cx("absolute inset-0", viral && "preview-zoom")}
        style={{ background: `radial-gradient(60% 40% at 40% 38%, hsl(${hue} 60% 55%), transparent 70%),
                              radial-gradient(50% 35% at 70% 60%, hsl(${(hue + 60) % 360} 55% 45%), transparent 70%),
                              linear-gradient(180deg, hsl(${hue} 30% 18%), hsl(${hue} 25% 8%))` }}>
        {/* two blurry "people" */}
        <div className="absolute top-[26%] left-[22%] size-16 rounded-full bg-white/25 blur-md" />
        <div className="absolute top-[38%] left-[14%] h-28 w-24 rounded-t-full bg-white/15 blur-md" />
        <div className="absolute top-[30%] right-[18%] size-14 rounded-full bg-white/20 blur-md" />
        <div className="absolute top-[41%] right-[10%] h-24 w-20 rounded-t-full bg-white/10 blur-md" />
      </div>
      {viral && <div className="preview-flash absolute inset-0 bg-white" />}
      <div className="absolute inset-x-0 top-3 flex justify-center">
        <span className="rounded-full bg-black/40 px-2 py-0.5 text-[9px] font-semibold tracking-wide text-white/90 uppercase backdrop-blur">
          {f.format === "story" ? "Story · 25–55 s" : "Moment · 15–60 s"}
        </span>
      </div>
      {viral && (
        <p className="absolute inset-x-0 top-[47%] text-center text-[15px] font-black tracking-tight text-[#FF3B3B] italic"
          style={{ WebkitTextStroke: "3px black", paintOrder: "stroke" }}>*HE STARTS RUNNING*</p>
      )}
      <p className="absolute inset-x-0 top-[58%] text-center text-[22px] leading-none font-black tracking-tight text-white uppercase"
        style={{ WebkitTextStroke: "4px black", paintOrder: "stroke" }}>
        no <span className="text-[#FFE14D]">way</span>
      </p>
      {f.watermark && f.handle && (
        <p className="absolute inset-x-0 top-[68%] text-center text-[10px] font-semibold text-white/55">{f.handle}</p>
      )}
      <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/85 via-black/50 to-transparent px-3 pt-10 pb-4">
        <div className="flex items-center gap-1.5">
          <ChannelAvatar id={id} name={f.name || "?"} size="sm" className="ring-0" />
          <span className="truncate text-[11px] font-semibold text-white">{f.handle || "@handle"}</span>
          <span className="rounded-full bg-white px-2 py-px text-[9px] font-semibold text-black">Subscribe</span>
        </div>
        <p className="mt-1.5 line-clamp-2 text-[12px] leading-snug text-white">{title}</p>
        {f.hashtags.length > 0 && <p className="mt-0.5 truncate text-[10px] text-sky-300">{f.hashtags.join(" ")}</p>}
      </div>
    </div>
  );
}
