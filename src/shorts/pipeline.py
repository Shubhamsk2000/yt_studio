"""Stage order + runner shared by the CLI and the web server."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .config import Config, job_plan
from .models import VideoMeta, load_json
from common.progress import Hooks
from .stages import captions, compile, download, reframe, render, select, sources, transcribe
from common.lock import job_lock


@dataclass(frozen=True)
class StageDef:
    key: str
    label: str
    implemented: bool
    weight: float = 1.0   # share of a typical run's wall time (overall progress is weighted by it)


# weights: measured on a 2 vCPU server, 20-40 min source, ~15 clips (transcription dominates)
STAGES = [
    StageDef("download", "Download", True, 0.10),
    StageDef("transcribe", "Transcribe", True, 0.38),
    StageDef("select", "Find moments", True, 0.10),
    StageDef("sources", "Clip video", True, 0.04),
    StageDef("reframe", "Reframe to 9:16", True, 0.14),
    StageDef("captions", "Pacing & captions", True, 0.03),
    StageDef("render", "Render previews", True, 0.21),
]
# a compilation (stages/compile.py): picks moments from the archive and joins them, then the same last stages
COMPILATION_STAGES = [
    StageDef("select", "Pick moments", True, 0.12),
    StageDef("assemble", "Join moments", True, 0.18),
    StageDef("sources", "Clip video", True, 0.08),
    StageDef("reframe", "Reframe to 9:16", True, 0.25),
    StageDef("captions", "Pacing & captions", True, 0.04),
    StageDef("render", "Render preview", True, 0.33),
]
WEIGHTS = {s.key: s.weight for s in STAGES}


def stages_for(kind: str) -> list[StageDef]:
    return COMPILATION_STAGES if kind == "compilation" else STAGES


class WaitingForClaude(Exception):
    """The scenes are listed; Claude Code writes the scripts (the /make-shorts skill), then the job goes on."""


def run(source: str, cfg: Config, hooks: Hooks, job: download.JobRef | None = None) -> Path:
    job = job or download.resolve_job(source, cfg)
    with job_lock(job.dir):
        hooks.stage_start("download")
        job_dir, meta = download.run(source, cfg, report=hooks.reporter("download"), job=job)
        hooks.stage_done("download", download.describe(meta))

        hooks.stage_start("transcribe")
        _, summary = transcribe.run(job_dir, meta, cfg, report=hooks.reporter("transcribe"))
        hooks.stage_done("transcribe", summary)

        hooks.stage_start("select")
        if job_plan(job_dir).formats:
            from .stages import script
            sel, summary = script.run(job_dir, meta, cfg, report=hooks.reporter("select"))
            if sel is None:
                raise WaitingForClaude(summary)
        else:
            _, summary = select.run(job_dir, meta, cfg, report=hooks.reporter("select"))
        hooks.stage_done("select", summary)

        hooks.stage_start("sources")
        summary = sources.run(job_dir, meta, cfg, report=hooks.reporter("sources"))
        hooks.stage_done("sources", summary)

        hooks.stage_start("reframe")
        summary = reframe.run(job_dir, meta, cfg, report=hooks.reporter("reframe"))
        hooks.stage_done("reframe", summary)

        hooks.stage_start("captions")
        summary = captions.run(job_dir, cfg, report=hooks.reporter("captions"))
        hooks.stage_done("captions", summary)

        hooks.stage_start("render")
        summary = render.run(job_dir, meta, cfg, report=hooks.reporter("render"))
        if job_plan(job_dir).formats:
            from .stages import qa
            summary += " · " + qa.run(job_dir, cfg, report=hooks.reporter("render"))
        hooks.stage_done("render", summary)
    return job_dir


def run_compilation(job_dir: Path, cfg: Config, hooks: Hooks) -> Path:
    with job_lock(job_dir):
        hooks.stage_start("select")
        summary = compile.run_select(job_dir, cfg, report=hooks.reporter("select"))
        hooks.stage_done("select", summary)

        hooks.stage_start("assemble")
        summary = compile.run_assemble(job_dir, cfg, report=hooks.reporter("assemble"))
        hooks.stage_done("assemble", summary)

        meta = load_json(VideoMeta, job_dir / download.META)
        for key, fn in (("sources", lambda r: sources.run(job_dir, meta, cfg, report=r)),
                        ("reframe", lambda r: reframe.run(job_dir, meta, cfg, report=r)),
                        ("captions", lambda r: captions.run(job_dir, cfg, report=r)),
                        ("render", lambda r: render.run(job_dir, meta, cfg, report=r))):
            hooks.stage_start(key)
            summary = fn(hooks.reporter(key))
            hooks.stage_done(key, summary)
    return job_dir
