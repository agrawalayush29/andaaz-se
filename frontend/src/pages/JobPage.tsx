import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../lib/api";
import type { JobStatus, JobView } from "../lib/types";

const STAGES: { status: JobStatus; label: string }[] = [
  { status: "QUEUED", label: "Uploaded & queued" },
  { status: "TRANSCRIBING", label: "Transcribing speech (Amazon Transcribe)" },
  { status: "EXTRACTING", label: "Extracting recipe (Amazon Bedrock)" },
  { status: "VALIDATING", label: "Checking every item against the recording" },
];
const ORDER: JobStatus[] = ["UPLOAD_PENDING", "UPLOADED", "QUEUED", "TRANSCRIBING", "EXTRACTING", "VALIDATING", "NEEDS_CLARIFICATION", "COMPLETED"];
const ERRORS: Record<string, string> = {
  NOT_A_RECIPE: "We couldn't find a recipe in that recording.",
  TRANSCRIBE_FAILED: "Speech-to-text failed for this file. Try a clearer recording or a different format.",
  TRANSCRIBE_TIMEOUT: "Transcription took too long. Try a shorter recording.",
  MODEL_OUTPUT_INVALID: "The AI response couldn't be validated. Please try again.",
  INVALID_MEDIA: "That file isn't a supported audio recording.",
};

export default function JobPage() {
  const { jobId = "" } = useParams();
  const [job, setJob] = useState<JobView | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const nav = useNavigate();

  useEffect(() => {
    const ctrl = new AbortController();
    let delay = 1500;
    let timer: ReturnType<typeof setTimeout>;
    const started = Date.now();
    const poll = async () => {
      try {
        const j = await api.job(jobId, ctrl.signal);
        setJob(j);
        if ((j.status === "COMPLETED" || j.status === "NEEDS_CLARIFICATION") && j.recipe_id) {
          return nav(`/recipes/${j.recipe_id}`, { replace: true });
        }
        if (j.status === "FAILED" || j.status === "CANCELLED") return;
        if (Date.now() - started > 45 * 60_000) return setErr("Still processing after 45 minutes. Check back later from My recipes.");
        delay = Math.min(delay * 1.4, 8000); // bounded backoff
        timer = setTimeout(poll, delay);
      } catch (e) {
        if (!ctrl.signal.aborted) setErr(e instanceof Error ? e.message : "Couldn't load job.");
      }
    };
    poll();
    return () => { ctrl.abort(); clearTimeout(timer); };
  }, [jobId, nav]);

  const idx = job ? ORDER.indexOf(job.status) : -1;
  return (
    <div className="card narrow">
      <h1>Processing your recording</h1>
      <p className="muted small">These are the real states reported by the backend — no simulated progress.</p>
      <ol className="progress-list" aria-live="polite">
        {STAGES.map((s) => {
          const i = ORDER.indexOf(s.status);
          const state = job?.status === "FAILED" ? (i <= idx ? "done" : "") : i < idx ? "done" : i === idx ? "active" : "";
          return <li key={s.status} className={state}>{s.label}</li>;
        })}
      </ol>
      {job?.status === "FAILED" && (
        <div className="notice error" role="alert">
          {ERRORS[job.error_code ?? ""] ?? "Processing failed."} <Link to="/capture">Try another recording</Link>
        </div>
      )}
      {err && <p className="notice error" role="alert">{err}</p>}
    </div>
  );
}
