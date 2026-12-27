import type { Clip, Job, PlanBody, RankingLength, ScriptFormat, VideoType, Writer } from "./api";

/** The choices of a project: three kinds of video, three kinds of script, and who writes it. */
export interface Plan {
  type: VideoType | null;      // null = not chosen yet
  formats: ScriptFormat[];
  ranking: RankingLength;
  writer: Writer;
  focus: string;
}

export type MainType = "stream" | "gameplay" | "podcast";

export const TYPES: { value: MainType; label: string; hint: string }[] = [
  { value: "stream", label: "Stream / vlog", hint: "Like IShowSpeed or MrBeast" },
  { value: "gameplay", label: "Gameplay + facecam", hint: "A game with a camera box" },
  { value: "podcast", label: "Podcast", hint: "Two or more people talking" },
];

const SHORT = "30\u2060–\u206060\u00a0s";  // never broken over two lines

export const FORMATS: { value: ScriptFormat; label: string; hint: string }[] = [
  { value: "moment", label: "One big moment", hint: `One scene, no cuts away. ${SHORT}` },
  { value: "story", label: "Story cut", hint: `Hook, action, payoff from several shots. ${SHORT}` },
  { value: "ranking", label: "Ranking", hint: "A countdown, like Top 5 fails" },
];

export const WRITERS: { value: Writer; label: string; hint: string }[] = [
  { value: "auto", label: "Free AI", hint: "Runs by itself" },
  { value: "claude", label: "Claude Code", hint: "Better scripts, uses your Claude plan" },
];

/** Older projects say "talking", "other" or nothing: they are streams / vlogs. */
export const mainType = (t: VideoType | null | undefined): MainType => (t === "gameplay" || t === "podcast" ? t : "stream");

export const typeLabel = (t: VideoType | null | undefined) => TYPES.find((x) => x.value === mainType(t))!.label;
export const formatLabel = (f: ScriptFormat) => FORMATS.find((x) => x.value === f)?.label ?? f;
export const writerLabel = (w: Writer | null | undefined) => (w === "claude" ? "Claude Code" : "Free AI");

/** A clip's format; clips made before formats are sorted by how they were cut. */
export const clipFormat = (c: Clip): ScriptFormat => c.format ?? (c.mode === "mix" || c.mode === "story" ? "story" : "moment");

export const newPlan = (writer: Writer = "auto"): Plan =>
  ({ type: null, formats: ["moment", "story"], ranking: "short", writer, focus: "" });

export const planOf = (j: Job): Plan => ({
  type: mainType(j.video_type),
  formats: j.formats?.length ? j.formats : ["moment", "story"],
  ranking: j.ranking_length ?? "short",
  writer: j.writer ?? "auto",
  focus: j.focus?.text ?? "",
});

export const planBody = (p: Plan): PlanBody => ({
  video_type: p.type ?? undefined,
  formats: p.formats,
  ranking_length: p.formats.includes("ranking") ? p.ranking : undefined,
  writer: p.writer,
  focus: p.focus.trim(),
});

/** Why the plan can't be used yet (null = it can). */
export const planProblem = (p: Plan) =>
  !p.type ? "Choose what kind of video this is" : !p.formats.length ? "Choose at least one thing to make" : null;
