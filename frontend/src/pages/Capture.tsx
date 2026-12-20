import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, ApiError } from "../lib/api";

const EXT_BY_MIME: Record<string, string> = {
  "audio/webm": "webm", "audio/mp4": "m4a", "audio/x-m4a": "m4a", "audio/mpeg": "mp3",
  "audio/wav": "wav", "audio/x-wav": "wav", "audio/ogg": "ogg",
};
const MAX_BYTES = 100 * 1024 * 1024;

function extFor(blob: Blob, name?: string): string | null {
  const base = blob.type.split(";")[0];
  if (EXT_BY_MIME[base]) return EXT_BY_MIME[base];
  const fromName = name?.split(".").pop()?.toLowerCase();
  return fromName && Object.values(EXT_BY_MIME).includes(fromName) ? fromName : null;
}

export default function Capture() {
  const [audio, setAudio] = useState<{ blob: Blob; name?: string } | null>(null);
  const [recording, setRecording] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const [consent, setConsent] = useState(false);
  const [progress, setProgress] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const recorder = useRef<MediaRecorder | null>(null);
  const previewUrl = audio ? URL.createObjectURL(audio.blob) : null;
  const nav = useNavigate();

  useEffect(() => () => { if (previewUrl) URL.revokeObjectURL(previewUrl); }, [previewUrl]);
  useEffect(() => {
    if (!recording) return;
    const t = setInterval(() => setElapsed((s) => s + 1), 1000);
    return () => clearInterval(t);
  }, [recording]);

  async function startRec() {
    setError(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
      const mime = ["audio/webm;codecs=opus", "audio/mp4", "audio/ogg;codecs=opus"].find((m) => MediaRecorder.isTypeSupported(m));
      const rec = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
      const chunks: Blob[] = [];
      rec.ondataavailable = (e) => e.data.size && chunks.push(e.data);
      rec.onstop = () => {
        stream.getTracks().forEach((t) => t.stop());
        setAudio({ blob: new Blob(chunks, { type: rec.mimeType.split(";")[0] }) });
      };
      rec.start(1000);
      recorder.current = rec;
      setElapsed(0);
      setRecording(true);
    } catch {
      setError("Couldn't access the microphone. Check browser permissions, or upload a file instead.");
    }
  }

  function stopRec() {
    recorder.current?.stop();
    setRecording(false);
  }

  async function submit() {
    if (!audio) return;
    const ext = extFor(audio.blob, audio.name);
    if (!ext) return setError("Unsupported audio format. Use WebM, M4A, MP3, WAV or OGG.");
    if (audio.blob.size > MAX_BYTES) return setError("That file is over 100 MB. Trim it to 30 minutes or less.");
    setError(null);
    try {
      setProgress(0);
      const p = await api.presign("audio", ext, audio.blob.size);
      await api.upload(p.upload_url, p.content_type, audio.blob, setProgress);
      setProgress(1);
      await api.startJob(p.job_id);
      nav(`/jobs/${p.job_id}`);
    } catch (e) {
      setProgress(null);
      setError(e instanceof ApiError ? e.message : "Upload failed. Please try again.");
    }
  }

  const mmss = `${Math.floor(elapsed / 60)}:${String(elapsed % 60).padStart(2, "0")}`;
  return (
    <div className="capture">
      <h1>Capture a recipe</h1>
      <p className="muted">Speak naturally while cooking — Hindi, English or a mix. Mention amounts as you'd normally say them.</p>

      <section className="card">
        <h2>1 · Recording</h2>
        <div className="rec-row">
          {!recording ? (
            <button className="btn primary big" onClick={startRec} disabled={progress !== null}>● Record</button>
          ) : (
            <button className="btn danger big" onClick={stopRec} aria-live="polite">■ Stop ({mmss})</button>
          )}
          <span className="muted">or</span>
          <label className="btn file">
            Upload audio
            <input type="file" accept="audio/*,.m4a,.webm" hidden
              onChange={(e) => { const f = e.target.files?.[0]; if (f) setAudio({ blob: f, name: f.name }); }} />
          </label>
        </div>
        {previewUrl && !recording && (
          <div className="preview">
            <audio controls src={previewUrl} />
            <span className="muted small">{(audio!.blob.size / 1024 / 1024).toFixed(1)} MB</span>
          </div>
        )}
        <p className="muted small">Up to 30 minutes / 100 MB. Language: Hindi (India); English words are kept as spoken.</p>
      </section>

      <section className="card">
        <h2>2 · Consent</h2>
        <label className="check">
          <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
          <span>
            Everyone audible in this recording agrees to it being stored privately and processed on AWS (Amazon
            Transcribe for speech-to-text, Amazon Bedrock for recipe extraction). I can delete it at any time.
          </span>
        </label>
      </section>

      {error && <p className="notice error" role="alert">{error}</p>}
      <button className="btn primary big" disabled={!audio || !consent || recording || progress !== null} onClick={submit}>
        {progress === null ? "Process recording" : progress < 1 ? `Uploading… ${Math.round(progress * 100)}%` : "Starting…"}
      </button>
    </div>
  );
}
