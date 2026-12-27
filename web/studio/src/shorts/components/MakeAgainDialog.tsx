import { useCallback, useEffect, useState } from "react";
import { Modal } from "@kit/feedback";
import { Alert } from "@kit/ui";
import { errorText } from "@kit/lib";
import { api, type Job } from "../api";
import { planBody, planOf, planProblem } from "../plan";
import { PlanPicker } from "./PlanPicker";
import { Button } from "./ui";

/** The same choices as a new project, prefilled: saves them and writes the scripts again. */
export function MakeAgainDialog({ job, open, onClose, onJob }: { job: Job; open: boolean; onClose: () => void; onJob: (j: Job) => void }) {
  const [plan, setPlan] = useState(() => planOf(job));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const close = useCallback(() => { if (!busy) onClose(); }, [busy, onClose]);

  useEffect(() => {
    if (!open) return;
    setPlan(planOf(job));
    setError(null);
  }, [open]);  // eslint-disable-line react-hooks/exhaustive-deps

  async function start() {
    setBusy(true);
    setError(null);
    try {
      onJob(await api.setPlan(job.id, planBody(plan)));
      onClose();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  const problem = planProblem(plan);
  return (
    <Modal open={open} onClose={close} title="Make again" wide footer={
      <>
        <span className="mr-auto text-xs text-muted">
          {problem ?? (job.stats.clips > 0 ? "New clips replace the current ones and your approvals." : "")}
        </span>
        <Button variant="ghost" onClick={close} disabled={busy}>Cancel</Button>
        <Button onClick={start} loading={busy} disabled={!!problem}>Make again</Button>
      </>
    }>
      <div className="space-y-5">
        <PlanPicker plan={plan} onChange={setPlan} disabled={busy} />
        {error && <Alert>{error}</Alert>}
      </div>
    </Modal>
  );
}
