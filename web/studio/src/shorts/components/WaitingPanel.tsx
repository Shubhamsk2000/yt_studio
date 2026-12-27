import { useState } from "react";
import { Copy, Sparkles } from "lucide-react";
import { useToast } from "@kit/feedback";
import { api, type Job } from "../api";
import { copyText, errorText } from "../lib";
import { Button } from "./ui";

/** The video is ready and Claude Code has to be started: the command, or hand it to the free AI. */
export function WaitingPanel({ job, onJob }: { job: Job; onJob: (j: Job) => void }) {
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const command = `/make-shorts ${job.id}`;

  async function useFree() {
    setBusy(true);
    try {
      onJob(await api.setPlan(job.id, { writer: "auto" }));
    } catch (e) {
      toast.err("Couldn't switch to the free AI", errorText(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="fade-in rounded-2xl border border-accent/40 bg-accent-soft p-5" aria-labelledby="waiting-title">
      <h2 id="waiting-title" className="flex items-center gap-2 text-base font-semibold tracking-tight">
        <Sparkles className="size-4.5 shrink-0 text-accent" /> Ready for Claude Code to write the script
      </h2>
      <p className="mt-1 text-sm text-muted">The video is prepared. Run this in Claude Code and watch the progress here.</p>
      <div className="mt-4 flex flex-wrap items-center gap-2">
        <div className="flex min-w-0 grow items-center gap-2 rounded-xl border border-line-strong bg-surface p-1 pl-3.5 sm:grow-0">
          <code className="min-w-0 flex-1 truncate font-mono text-sm sm:pr-4" title={command}>{command}</code>
          <Button onClick={async () => ((await copyText(command)) ? toast.ok("Command copied") : toast.err("Copy failed", "Select the text and copy it by hand"))}>
            <Copy className="size-4" /> Copy
          </Button>
        </div>
        <Button variant="outline" onClick={useFree} loading={busy} className="h-11">Use free AI instead</Button>
      </div>
    </section>
  );
}
