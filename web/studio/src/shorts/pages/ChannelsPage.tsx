import { ArrowUpRight, Clapperboard, Plus, Settings2, Sparkles, Tv } from "lucide-react";
import { cx, Link, navigate, plural, timeAgo, usePoll } from "@kit/lib";
import { Button, PageHeader } from "@kit/ui";
import { api, type Channel, type ChannelTemplate } from "../api";
import { ChannelAvatar, ChannelCover, Chip } from "../components/channel";

export const LANG_LABEL: Record<string, string> = { en: "English", hi: "Hindi", "": "Any language" };
export const FORMAT_LABEL: Record<string, string> = { story: "Story shorts", moments: "Best moments" };

/** Start a project for this channel: the New project dialog opens with it already picked. */
export function startProjectFor(id: string) {
  try {
    localStorage.setItem("new.channel", JSON.stringify(id));
  } catch {
    /* private mode: the dialog falls back to the first channel */
  }
  navigate("/");
}

export function ChannelsPage() {
  const list = usePoll(api.channels, () => 30000, "channels-page");
  const meta = usePoll(api.channelsMeta, () => null, "channels-meta");
  const channels = list.data;

  return (
    <div className="mx-auto max-w-6xl px-4 py-10 sm:px-6 sm:py-14">
      <PageHeader
        eyebrow="Channels"
        title="Your channels"
        aside={channels && channels.length > 0 && (
          <Button onClick={() => navigate("/channels/new")}><Plus className="size-4" /> New channel</Button>
        )}
      >
        Each channel has its own niche, edit style and title voice. Pick the channel when you start a project and its
        shorts come out made for it.
      </PageHeader>

      {list.error && !channels ? (
        <div className="rounded-2xl border border-err/30 bg-err/5 px-6 py-10 text-center">
          <p className="text-sm font-medium text-err">Couldn't load channels</p>
          <p className="mt-1 text-sm text-muted">{list.error}</p>
          <Button variant="outline" className="mt-4" onClick={list.reload}>Try again</Button>
        </div>
      ) : !channels ? (
        <div className="grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {[0, 1, 2].map((i) => <div key={i} className="shimmer h-72 rounded-2xl" />)}
        </div>
      ) : channels.length === 0 ? (
        <FirstChannel templates={meta.data?.templates ?? []} />
      ) : (
        <>
          <div className="grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-3">
            {channels.map((c, i) => <ChannelCard key={c.id} channel={c} delay={i} />)}
            <button
              onClick={() => navigate("/channels/new")}
              className="group flex min-h-72 flex-col items-center justify-center gap-3 rounded-2xl border-2 border-dashed border-line-strong text-muted transition hover:border-accent/50 hover:bg-accent-soft/40 hover:text-accent focus-visible:outline-2 focus-visible:outline-accent"
            >
              <span className="grid size-12 place-items-center rounded-full bg-surface-2 transition group-hover:scale-110 group-hover:bg-accent group-hover:text-white">
                <Plus className="size-5" />
              </span>
              <span className="text-sm font-medium">Add a channel</span>
              <span className="max-w-56 text-center text-xs text-faint">Gameplay, Hindi creators, podcasts… start from a template</span>
            </button>
          </div>
          {list.stale && <p className="mt-6 text-center text-xs text-warn">Showing the last known state: {list.error}</p>}
        </>
      )}
    </div>
  );
}

function ChannelCard({ channel: c, delay }: { channel: Channel; delay: number }) {
  return (
    <article
      className="fade-in group relative flex flex-col overflow-hidden rounded-2xl border border-line bg-surface shadow-card transition hover:-translate-y-0.5 hover:border-line-strong"
      style={{ animationDelay: `${delay * 50}ms` }}
    >
      <ChannelCover id={c.id} className="h-20">
        <div className="absolute top-3 right-3 z-10 flex gap-1.5">
          {c.url && (
            <a href={c.url} target="_blank" rel="noreferrer" title="Open on YouTube"
              className="grid size-8 place-items-center rounded-full bg-surface/80 text-muted backdrop-blur transition hover:text-fg">
              <ArrowUpRight className="size-4" />
            </a>
          )}
        </div>
      </ChannelCover>
      <div className="-mt-7 flex flex-1 flex-col px-5 pb-5">
        <ChannelAvatar id={c.id} name={c.name} size="lg" />
        <Link to={`/channels/${encodeURIComponent(c.id)}`} className="mt-3 outline-none after:absolute after:inset-0 after:content-[''] focus-visible:underline">
          <h2 className="truncate text-lg font-semibold tracking-tight group-hover:text-accent">{c.name}</h2>
        </Link>
        <p className="truncate text-sm text-muted">{c.handle || "No handle yet"}</p>
        <p className="mt-3 line-clamp-2 min-h-10 text-sm leading-relaxed text-muted">{c.niche || "No niche described yet."}</p>
        <div className="mt-3 flex flex-wrap gap-1.5">
          <Chip tone="accent">{FORMAT_LABEL[c.format] ?? c.format}</Chip>
          <Chip>{c.style === "viral" ? "Viral edit" : c.style === "clean" ? "Clean edit" : c.style}</Chip>
          <Chip>{LANG_LABEL[c.language] ?? c.language.toUpperCase()}</Chip>
        </div>
        <dl className="mt-4 grid grid-cols-3 gap-2 border-t border-line pt-4 text-center">
          <Metric label="Projects" value={c.projects} />
          <Metric label="Approved" value={c.approved} />
          <Metric label="In HD" value={c.exported} />
        </dl>
        <div className="relative z-10 mt-4 flex items-center gap-2">
          <Button className="flex-1" onClick={() => startProjectFor(c.id)}><Clapperboard className="size-4" /> New project</Button>
          <Button variant="outline" onClick={() => navigate(`/channels/${encodeURIComponent(c.id)}`)} aria-label={`Edit ${c.name}`}>
            <Settings2 className="size-4" /> Edit
          </Button>
        </div>
        <p className="mt-3 text-center text-xs text-faint">
          {c.last_project_at ? `Last project ${timeAgo(c.last_project_at)} · ${plural(c.clips, "clip")} found` : "No projects yet"}
        </p>
      </div>
    </article>
  );
}

function Metric({ label, value }: { label: string; value: number }) {
  return (
    <div>
      <dd className="font-mono text-lg font-semibold tabular-nums">{value}</dd>
      <dt className="text-[11px] text-muted">{label}</dt>
    </div>
  );
}

function FirstChannel({ templates }: { templates: ChannelTemplate[] }) {
  return (
    <div className="rounded-3xl border border-line bg-surface p-8 text-center shadow-card sm:p-12">
      <div className="mx-auto grid size-14 place-items-center rounded-2xl bg-accent-soft text-accent"><Tv className="size-6" /></div>
      <h2 className="mt-4 text-xl font-semibold tracking-tight">Add your first channel</h2>
      <p className="mx-auto mt-2 max-w-md text-sm text-muted">
        Tell the studio what the channel is about and how its shorts should look. Start from a template, everything can be changed.
      </p>
      <div className="mx-auto mt-8 grid max-w-3xl grid-cols-1 gap-3 text-left sm:grid-cols-2 lg:grid-cols-3">
        {templates.map((t) => <TemplateButton key={t.key} t={t} />)}
        <TemplateButton t={{ key: "blank", label: "Blank channel", blurb: "Set everything yourself", channel: {} }} />
      </div>
    </div>
  );
}

export function TemplateButton({ t, active, onClick }: { t: ChannelTemplate; active?: boolean; onClick?: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick ?? (() => navigate(`/channels/new?template=${t.key}`))}
      className={cx(
        "group flex items-start gap-3 rounded-2xl border p-4 text-left transition focus-visible:outline-2 focus-visible:outline-accent",
        active ? "border-accent bg-accent-soft/50 ring-1 ring-accent" : "border-line bg-surface hover:border-accent/40 hover:bg-surface-2",
      )}
    >
      <span className={cx("grid size-9 shrink-0 place-items-center rounded-xl transition",
        active ? "bg-accent text-white" : "bg-surface-2 text-muted group-hover:text-accent")}>
        {t.key === "blank" ? <Plus className="size-4" /> : <Sparkles className="size-4" />}
      </span>
      <span className="min-w-0">
        <span className="block text-sm font-medium">{t.label}</span>
        <span className="mt-0.5 block text-xs leading-relaxed text-muted">{t.blurb}</span>
      </span>
    </button>
  );
}
