import { ApiError, json, request } from "@kit/http";
import { stagesProgress, type Stage } from "@kit/types";

export { ApiError };
export type { Stage };
export type StageStatus = Stage["status"];
export type JobStatus = "queued" | "running" | "waiting" | "done" | "failed" | "interrupted"; // waiting: for Claude Code to write the scripts

export interface ExportState {
  status: "queued" | "running" | "done" | "failed";
  progress: number | null;
  message: string | null;
  dir: string | null;
  files: string[];
  finished_at: string | null;
  queue: string[];
  current: string | null;
}

export interface JobStats {
  clips: number;
  approved: number;
  rejected: number;
  exported: number;
  clip_seconds: number;
  picked_by: "gemini" | "heuristic" | null;
}

export type FocusMode = "prefer" | "only";

/** What kind of video it is. "talking" and "other" are older names for "stream" (see plan.ts). */
export type VideoType = "stream" | "gameplay" | "podcast" | "talking" | "other";
/** What is made from it: one continuous scene, several shots cut into a story, or a countdown. */
export type ScriptFormat = "moment" | "story" | "ranking";
export type RankingLength = "short" | "long"; // long = 2-4 min, 16:9
export type Writer = "auto" | "claude";

/** The choices of a project (New project and Make again). */
export interface PlanBody {
  video_type?: VideoType;
  formats?: ScriptFormat[];
  ranking_length?: RankingLength;
  writer?: Writer;
  focus?: string;
}
export interface CreateOptions extends PlanBody { channel?: string }

/** A YouTube channel the studio makes shorts for (data/channels/<id>.yaml), edited on the Channels page. */
export interface ChannelFields {
  name: string;
  handle: string;
  url: string;
  language: string;
  niche: string;
  creators: string[];
  format: "moments" | "story";
  style: string;
  video_type: VideoType | null;
  title_style: string;
  title_examples: string[];
  hashtags: string[];
  watermark: boolean;
  sources: string[];
  settings_yaml: string;   // advanced overrides of configs/shorts.yaml, as YAML
}

export interface Channel extends ChannelFields {
  id: string;
  projects: number;
  clips: number;
  approved: number;
  exported: number;
  last_project_at: string | null;
}

export interface ChannelOption { id: string; label: string; blurb?: string; features?: string[] }
export interface ChannelTemplate { key: string; label: string; blurb: string; channel: Partial<ChannelFields> & { settings?: object } }
export interface ChannelsMeta {
  styles: ChannelOption[];
  formats: ChannelOption[];
  video_types: ChannelOption[];
  languages: ChannelOption[];
  templates: ChannelTemplate[];
}

/** What a pasted link is, before anything is downloaded. */
export interface Probe {
  id: string;
  title: string;
  channel: string;
  duration: number | null;
  thumbnail: string | null;
  view_count: number | null;
  upload_date: string | null; // YYYYMMDD
  categories: string[];
  chapters: number;
  description: string;
  is_live: boolean;
  is_youtube: boolean;
  suggested_type: VideoType;
  job: Job | null; // already a project
}

/** The creator's note: what the AI should look for. */
export interface Focus {
  text: string;
  mode: FocusMode;
}

/** One line of a project's activity log (the Pipeline console). */
export interface LogEntry {
  i: number;
  t: string;  // ISO time
  level: "info" | "ok" | "warn" | "error";
  stage: string | null;
  msg: string;
}
export interface LogPage { entries: LogEntry[]; last: number; truncated: boolean }

export interface Job {
  id: string;
  source: string;
  title: string;
  duration: number | null;
  is_youtube: boolean;
  status: JobStatus;
  error: string | null;
  created_at: string;
  updated_at: string;
  stages: Stage[];
  width: number | null;
  height: number | null;
  fps: number | null;
  export: ExportState | null;
  stopping: boolean;
  stats: JobStats;
  progress: number;
  server_time: string;
  focus: Focus | null;        // applies to the next pick
  picked_focus: Focus | null; // the current picks were made with this
  channel: string | null; // the channel these shorts are for (null = made before channels)
  kind: "video" | "compilation"; // compilation: one Short built from the archive's moments
  video_type?: VideoType | null;
  formats?: ScriptFormat[];  // [] = made before script formats
  ranking_length?: RankingLength | null;
  writer?: Writer | null;
}

export type CompFormat = "auto" | "countdown" | "montage";

export interface CompRequest { theme: string; format: CompFormat; moments: number | null; take: number }

export interface CompMoment {
  job: string;            // the project it comes from
  clip: string;
  video: string;          // that project's video title
  pieces: number[][];     // source seconds in that video
  label: string;          // "#3" in a countdown
  why: string;
  text: string;
  duration: number;
  exists: boolean;        // that project is still there
}

export interface CompPlan {
  title: string;
  hook_text: string;
  format: "countdown" | "montage";
  moments: CompMoment[];
  candidates: number;
  videos: number;
}

export interface CompilationData { request: CompRequest; plan: CompPlan | null }

export interface Check {
  name: string;
  ok: boolean;
  detail: string;
  required: boolean;
}

export interface SystemInfo {
  ready: boolean;
  disk_free_gb: number;
  ram_available_gb: number;
  checks: Check[];
}

export interface Sentence {
  id: number;
  start: number;
  end: number;
  text: string;
}

export interface TranscriptData {
  model: string;
  word_count: number;
  sentences: Sentence[];
}

export type Review = "approved" | "rejected" | null;

export interface ClipScores {
  hook: number;
  standalone: number;
  payoff: number;
  energy: number;
}

export interface Clip {
  id: string;
  rank: number;
  start: number;
  end: number;
  duration: number;
  title: string;
  hook: string;
  reason: string;
  mode?: "moment" | "story" | "mix";
  segments?: [number, number][];  // mix: the source ranges it plays, in order (start/end are then its own timeline)
  scores: ClipScores;
  score: number;
  emphasis_words: string[];
  text: string;
  hook_text: string;
  show_hook?: boolean;
  hook_y?: number | null;   // banner's vertical centre set in the editor (fraction); null = the default
  context?: string;
  loop?: boolean;
  focus_match?: boolean | null;
  description: string;
  hashtags: string[];
  heat: number | null;
  review: Review;
  ready: boolean;
  url: string | null;
  thumb_url?: string | null;  // a still of the preview (cards load the video only on hover)
  final_url: string | null;
  upload_text: string;
  format?: ScriptFormat;
  landscape?: boolean;        // a long ranking: 16:9
  parts?: ClipPart[];
  why?: string;
  qa?: ClipQa | null;         // null = not checked yet
}

/** One shot of a clip's script (source seconds). */
export interface ClipPart { start: number; end: number; beat?: string; label?: string }
export interface ClipQa { verdict: "ok" | "warn" | "fail"; issues: { code: string; message: string }[] }

/** Where a clip starts in the source video (a mix: its first moment). */
export const sourceStart = (c: Pick<Clip, "start" | "segments">) => c.segments?.[0]?.[0] ?? c.start;

export interface ClipsData {
  source: "gemini" | "heuristic";
  model: string | null;
  note: string | null;
  candidates: number;
  rejected: Record<string, number>;
  author?: string;            // who wrote the scripts: "claude", "free AI" or ""
  clips: Clip[];
}

export type ClipEdit = Partial<Pick<Clip, "title" | "hook_text" | "show_hook" | "hook_y" | "description" | "hashtags">>;

/** The trim panel: the clip's range (source seconds), 5 s on each side of it, and the transcript there. */
export interface TrimData {
  start: number;
  end: number;
  review: [number, number];
  pad_s: number;
  min_s: number;
  max_s: number;
  sentences: { id: number; start: number; end: number; text: string; words: [number, number, string][] }[];
  proxy_url: string;
}

/** One window keyframe from the clip editor (source frame inside the clip). x null = follow the auto framing. */
export interface FrameKey {
  f: number;
  x: number | null;
  a: number;
}

/** The facecam frame set in the editor (whole clip): centre and height, fractions of the source. Its width
 * follows the shape of the cam's slot in the layout. */
export interface CamBox {
  x: number;
  y: number;
  h: number;
}

export interface EditorShot {
  start: number;
  end: number;
  mode: "track" | "fit" | "center" | "split" | "duo" | "manual";
  why: string;
  x: number[] | null;
  cams: number[][];
  face_x?: number[];         // facecam shot: the face's position inside each cam (fractions of the cam)
  face_y?: number[];
  cam_view: CamView | null; // facecam shot: how the layout draws it
}

/** Window sizes of the cam-on-top layout set in the editor (whole clip), fractions of the output. */
export interface SplitSize {
  cam_h: number;   // cam panel height (of the short's height); the gameplay area is the rest
  cam_w: number;   // cam window width (of the short's width), centred
  game_w: number;  // gameplay window width (of the short's width), centred
  game_h: number;  // gameplay window height (of the area under the cam), centred
}

/** A facecam shot on the 9:16 frame (fractions of the output, sources as fractions of the frame). */
export interface CamView {
  area: [number, number];   // the gameplay's (top, height)
  screen_x: number;         // automatic gameplay crop: centre x and shape
  screen_a: number;
  tiles: { src: number[]; dst: number[] }[];  // each cam: source box [x0, y0, x1, y1] -> output box [x, y, w, h]
  pip: boolean;             // corner cam (else the cam panel on top)
  sized?: boolean;          // window sizes set in the editor: windows over a blurred fill
  game?: number[];          // sized: the gameplay window on the output [x, y, w, h]
}

/** The captions as the render burns them in, on the clip's own (uncut) timeline: seconds from the clip start. */
export interface CaptionLine {
  start: number;
  end: number;
  y: number | null;         // the line's centre, fraction of the height; null = bottom edge at `position`
  words: { text: string; start: number; end: number; emphasis: boolean }[];
}

export interface EditorCaptions {
  enabled: boolean;
  position: number;         // default line: bottom edge, fraction of the height
  size: number;             // px on 1080x1920
  font: string;
  text_color: string;
  highlight_color: string;  // the word being spoken
  emphasis_color: string;
  outline: number;
  shadow: number;
  pop_scale: number;
  lines: CaptionLine[];
}

export interface EditorData {
  fps: number;
  n_frames: number;
  src_w: number;
  src_h: number;
  analysed: boolean;
  shots: EditorShot[];
  faces: { f: number; faces: number[][] }[];
  keys: FrameKey[];
  keep_cam: boolean;        // facecam shots: keys set only the gameplay window, the cam stays
  cam: CamBox | null;       // facecam frame set in the editor (null = the automatic cam crop)
  split: SplitSize | null;  // window sizes of the cam-on-top layout (null = automatic)
  keep: [number, number][] | null;
  flash: [number, number] | null;
  layout: { out_w: number; out_h: number; fit_y: number; fit_dim: number; keep_h?: number; screen_layout: ScreenLayout; background: Background; max_aspect: number };
  hook: { enabled: boolean; auto: boolean; text: string; position: number; y: number | null; duration_s: number; size: number; max_chars_per_line: number };
  captions: EditorCaptions;
  clip: Clip;
  prev: string | null;
  next: string | null;
  index: number;
  count: number;
  proxy_url: string;
}

export type ScreenLayout = "split" | "pip" | "track";
export type Background = "blur" | "white" | "tweet";
/** What is around one clip's picture when it doesn't fill the screen (clip editor). */
export type ClipBackground = "blur" | "white";

export interface Layout {
  screen_layout: ScreenLayout;
  cam_size: number | null; // null = auto (sized to the cam within cam_range)
  cam_range: [number, number];
  background: Background;
  smart_layout: boolean;
  custom: boolean; // this video has its own layout (else the defaults)
  video_type: VideoType | null; // chosen when the project was created (null = older project)
}

export interface SettingField {
  key: string;
  label: string;
  type: "bool" | "int" | "float" | "choice" | "color";
  help: string;
  min: number | null;
  max: number | null;
  step: number | null;
  unit: string;
  options: { value: string; label: string }[];
  applies: "new" | "render" | "export";
  value: unknown;
  default: unknown;
  custom: boolean;
}

export interface SettingsData {
  groups: { id: string; label: string; help: string; fields: SettingField[] }[];
}

export interface CardSettings {
  name: string;
  handle: string;
  theme: "dark" | "light";
  verified: boolean;
  footer: "date" | "none";
  has_avatar: boolean;
}

export interface StorageData {
  projects: { id: string; title: string; status: JobStatus; created_at: string; workspace_bytes: number; exports_bytes: number }[];
  uploads_bytes: number;
  total_bytes: number;
  disk_free_gb: number;
}

const S = "/api/shorts";
const J = (id: string) => `${S}/jobs/${encodeURIComponent(id)}`;

export const api = {
  system: () => request<SystemInfo>(`${S}/system`, { timeoutMs: 20000 }),
  jobs: () => request<Job[]>(`${S}/jobs`),
  channels: () => request<Channel[]>(`${S}/channels`),
  channelsMeta: () => request<ChannelsMeta>(`${S}/channels-meta`),
  createChannel: (c: ChannelFields) => request<Channel>(`${S}/channels`, json("POST", c)),
  updateChannel: (id: string, c: ChannelFields) => request<Channel>(`${S}/channels/${encodeURIComponent(id)}`, json("PUT", c)),
  deleteChannel: (id: string) => request<void>(`${S}/channels/${encodeURIComponent(id)}`, json("DELETE")),
  job: (id: string) => request<Job>(J(id)),
  log: (id: string, after = -1) => request<LogPage>(`${J(id)}/log?after=${after}`),
  probe: (url: string) => request<Probe>(`${S}/probe?url=${encodeURIComponent(url)}`, { timeoutMs: 90000 }),
  create: (url: string, options: CreateOptions) =>
    request<Job>(`${S}/jobs`, { ...json("POST", { url, ...options }), timeoutMs: 90000 }),
  /** Save the choices and write the scripts again. */
  setPlan: (id: string, plan: PlanBody) => request<Job>(`${J(id)}/plan`, json("PUT", plan)),
  setFocus: (id: string, text: string, mode: FocusMode, repick = true) =>
    request<Job>(`${J(id)}/focus`, json("PUT", { text, mode, repick })),
  retry: (id: string) => request<Job>(`${J(id)}/retry`, json("POST")),
  stop: (id: string) => request<Job>(`${J(id)}/stop`, json("POST")),
  remove: (id: string, exports = false) => request<void>(`${J(id)}?exports=${exports}`, json("DELETE")),
  transcript: (id: string) => request<TranscriptData>(`${J(id)}/transcript`, { timeoutMs: 60000 }),
  clips: (id: string) => request<ClipsData>(`${J(id)}/clips`),
  editClip: (id: string, clipId: string, body: ClipEdit) =>
    request<{ clip: Clip; rerender: boolean }>(`${J(id)}/clips/${encodeURIComponent(clipId)}`, json("PATCH", body)),
  exportClips: (id: string, clipIds: string[] | null) => request<Job>(`${J(id)}/export`, json("POST", { clip_ids: clipIds })),
  stopExport: (id: string) => request<Job>(`${J(id)}/export/stop`, json("POST")),
  zipUrl: (id: string) => `${J(id)}/exports.zip`,
  rerender: (id: string) => request<Job>(`${J(id)}/rerender`, json("POST")),
  layout: (id: string) => request<Layout>(`${J(id)}/layout`),
  setLayout: (id: string, l: Pick<Layout, "screen_layout" | "cam_size" | "background" | "smart_layout">) =>
    request<Layout>(`${J(id)}/layout`, json("PUT", l)),
  editor: (id: string, clipId: string) => request<EditorData>(`${J(id)}/clips/${encodeURIComponent(clipId)}/editor`),
  warmProxy: (id: string, clipId: string) =>
    request<void>(`${J(id)}/clips/${encodeURIComponent(clipId)}/proxy`, { method: "POST", timeoutMs: 300000 }),
  setFraming: (id: string, clipId: string, keys: FrameKey[], keepCam: boolean, cam: CamBox | null, split: SplitSize | null, background: ClipBackground) =>
    request<{ keys: FrameKey[]; keep_cam: boolean; cam: CamBox | null; split: SplitSize | null; background: ClipBackground; rerender: boolean }>(
      `${J(id)}/clips/${encodeURIComponent(clipId)}/framing`, json("PUT", { keys, keep_cam: keepCam, cam, split, background })),
  trim: (id: string, clipId: string) => request<TrimData>(`${J(id)}/clips/${encodeURIComponent(clipId)}/trim`),
  setTrim: (id: string, clipId: string, start: number, end: number) =>
    request<{ clip: Clip; dropped_keys: number; rerender: boolean }>(
      `${J(id)}/clips/${encodeURIComponent(clipId)}/trim`, json("PUT", { start, end })),
  reselect: (id: string) => request<Job>(`${J(id)}/reselect`, json("POST")),
  createCompilation: (body: { theme: string; channel?: string; format: CompFormat; moments: number | null }) =>
    request<Job>(`${S}/compilations`, json("POST", body)),
  compilation: (id: string) => request<CompilationData>(`${J(id)}/compilation`),
  editCompilation: (id: string, body: { theme?: string; format?: CompFormat; moments?: number | null }) =>
    request<Job>(`${J(id)}/compilation`, json("PUT", body)),
  review: (id: string, clipId: string, review: Review) =>
    request<{ id: string; review: Review }>(`${J(id)}/clips/${encodeURIComponent(clipId)}/review`, json("PUT", { review })),
  reviews: (id: string, clipIds: string[], review: Review) =>
    request<{ updated: number }>(`${J(id)}/reviews`, json("PUT", { clip_ids: clipIds, review })),
  storage: () => request<StorageData>(`${S}/storage`, { timeoutMs: 120000 }),
  settings: () => request<SettingsData>(`${S}/settings`),
  saveSettings: (changes: Record<string, unknown>) => request<SettingsData>(`${S}/settings`, json("PUT", changes)),
  card: () => request<CardSettings>(`${S}/settings/card`),
  saveCard: (body: Partial<CardSettings> & { remove_avatar?: boolean }) => request<CardSettings>(`${S}/settings/card`, json("PUT", body)),
  uploadAvatar: (file: File) => request<CardSettings>(`${S}/settings/avatar`, { method: "PUT", body: file, timeoutMs: 60000 }),
  cardPreview: (text: string, v: number) => `${S}/settings/card/preview?text=${encodeURIComponent(text)}&v=${v}`,
};

export const isActive = (s: JobStatus) => s === "queued" || s === "running";
export const isExporting = (j: Job) => j.export?.status === "queued" || j.export?.status === "running";

/** 0..1, stages weighted by their typical share of a run (same formula as the server's `progress`). */
export function overallProgress(job: Job): number {
  return job.stages?.length ? stagesProgress(job.stages) : job.progress ?? 0;
}

export const currentStage = (job: Job) => job.stages.find((s) => s.status === "running");

/** Server clock minus browser clock, in ms (0 if unknown). */
export function clockSkew(job: Job | undefined, receivedAt: number | undefined): number {
  if (!job?.server_time || !receivedAt) return 0;
  const t = new Date(job.server_time).getTime();
  return isFinite(t) ? t - receivedAt : 0;
}

export const thumbnailUrl = (job: Job) =>
  job.is_youtube ? `https://i.ytimg.com/vi/${job.id}/hqdefault.jpg`
    : job.kind === "compilation" && job.stats.clips > 0 && job.status === "done" ? `${J(job.id)}/cover?v=${job.updated_at}` : null;

export const jobHref = (id: string) => `/jobs/${encodeURIComponent(id)}`;
export const editorHref = (id: string, clipId: string) => `/jobs/${encodeURIComponent(id)}/clips/${encodeURIComponent(clipId)}`;

/** Streams a local video to the server (XHR: fetch has no upload progress). Resolves with the new job. */
export function uploadVideo(
  file: File,
  onProgress: (loaded: number, total: number) => void,
  options: CreateOptions = {},
): { done: Promise<Job>; abort: () => void } {
  const xhr = new XMLHttpRequest();
  const done = new Promise<Job>((resolve, reject) => {
    const params = new URLSearchParams();
    for (const [k, v] of Object.entries(options)) if (v !== undefined && v !== null) params.set(k, String(v));
    const q = params.toString() ? `?${params}` : "";
    xhr.open("PUT", `${S}/uploads/${encodeURIComponent(file.name)}${q}`);
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded, e.total);
    xhr.onload = () => {
      let body: { detail?: string } & Partial<Job> = {};
      try {
        body = JSON.parse(xhr.responseText);
      } catch {
        /* not json */
      }
      if (xhr.status >= 200 && xhr.status < 300) resolve(body as Job);
      else reject(new ApiError(typeof body.detail === "string" ? body.detail : `Upload failed (${xhr.status})`, xhr.status));
    };
    xhr.onerror = () => reject(new ApiError("Upload failed: the connection to Studio was lost", 0));
    xhr.onabort = () => reject(new ApiError("Upload cancelled", -1));
    xhr.send(file);
  });
  return { done, abort: () => xhr.abort() };
}
