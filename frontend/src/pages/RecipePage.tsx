import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, ApiError } from "../lib/api";
import type { Certainty, Clarification, Evidence, Ingredient, Quantity, Recipe, ScaledIngredient, Transcript } from "../lib/types";

type Script = "original" | "romanized" | "english";

const CERTAINTY: Record<Certainty, { label: string; cls: string; help: string }> = {
  explicit: { label: "said clearly", cls: "explicit", help: "Stated in the recording" },
  inferred: { label: "inferred", cls: "inferred", help: "Mentioned, but the amount wasn't clear" },
  visual: { label: "from photo", cls: "inferred", help: "Seen in a photo you added" },
  estimated: { label: "estimate", cls: "vague", help: "Model estimate — not measured" },
  user_confirmed: { label: "you confirmed", cls: "confirmed", help: "Answered by you" },
  unknown: { label: "not found in audio", cls: "unknown", help: "Couldn't be linked to the recording" },
};

const fmt = (ms: number) => `${Math.floor(ms / 60000)}:${String(Math.floor((ms % 60000) / 1000)).padStart(2, "0")}`;

function qtyLabel(q: Quantity): string {
  if (q.kind === "unknown") return "—";
  return q.text;
}

function pick(script: Script, original: string, romanized: string | null, english: string) {
  return script === "original" ? original : script === "romanized" ? romanized ?? original : english;
}

export default function RecipePage() {
  const { recipeId = "" } = useParams();
  const [recipe, setRecipe] = useState<Recipe | null>(null);
  const [transcript, setTranscript] = useState<Transcript | null>(null);
  const [script, setScript] = useState<Script>("romanized");
  const [err, setErr] = useState<string | null>(null);
  const [scaled, setScaled] = useState<Record<string, ScaledIngredient["result"]> | null>(null);
  const [target, setTarget] = useState<number>(0);
  const [playing, setPlaying] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const audio = useRef<HTMLAudioElement>(null);
  const stopAt = useRef<number | null>(null);
  const nav = useNavigate();

  useEffect(() => {
    const ctrl = new AbortController();
    api.recipe(recipeId, ctrl.signal).then((r) => { setRecipe(r); setTarget(r.servings ?? 0); }).catch((e) => !ctrl.signal.aborted && setErr(e.message));
    api.transcript(recipeId, ctrl.signal).then(setTranscript).catch(() => undefined);
    return () => ctrl.abort();
  }, [recipeId]);

  const evidence = useMemo(() => new Map((recipe?.evidence ?? []).map((e) => [e.evidence_id, e])), [recipe]);
  const open = recipe?.clarifications.filter((c) => !c.confirmed_at) ?? [];
  const isLocal = recipe?.processing?.source === "LOCAL_FAKE";

  function play(ev: Evidence) {
    const a = audio.current;
    if (!a || ev.start_ms == null) return;
    a.currentTime = ev.start_ms / 1000;
    stopAt.current = ev.end_ms != null ? ev.end_ms / 1000 : null;
    setPlaying(ev.evidence_id);
    a.play().catch(() => setPlaying(null));
  }

  function EvidenceLinks({ ids }: { ids: string[] }) {
    if (!ids.length) return null;
    return (
      <span className="evidence">
        {ids.map((id) => evidence.get(id)).filter((e): e is Evidence => !!e && e.start_ms != null).map((e) => (
          <button key={e.evidence_id} className={`ev ${playing === e.evidence_id ? "on" : ""}`} disabled={!recipe?.audio_url}
            onClick={() => play(e)} aria-label={`Play recording from ${fmt(e.start_ms!)} to ${fmt(e.end_ms ?? e.start_ms!)}`}>
            ▶ {fmt(e.start_ms!)}–{fmt(e.end_ms ?? e.start_ms!)}
          </button>
        ))}
      </span>
    );
  }

  async function doScale() {
    if (!recipe || !target) return;
    try {
      const r = await api.scale(recipe.recipe_id, target);
      setScaled(Object.fromEntries(r.ingredients.map((i) => [i.ingredient_id, i.result])));
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Couldn't scale.");
    }
  }

  async function remove() {
    if (!recipe || !confirm("Delete this recipe, its recording and transcript? This cannot be undone.")) return;
    await api.remove(recipe.recipe_id);
    nav("/recipes", { replace: true });
  }

  if (err && !recipe) return <p className="notice error">{err}</p>;
  if (!recipe) return <p className="muted center">Loading recipe…</p>;

  return (
    <article className="recipe">
      {isLocal && <p className="tag demo block">{import.meta.env.VITE_SAMPLE_TAG ?? "Sample / Demo — generated from local fixtures, not by AWS AI"}</p>}
      <header className="recipe-head">
        {editing ? (
          <EditHeader recipe={recipe} onDone={(r) => { if (r) { setRecipe({ ...recipe, ...r }); setTarget(r.servings ?? 0); } setEditing(false); }} />
        ) : (
          <>
            <h1>{recipe.title}</h1>
            {recipe.description && <p className="lede">{recipe.description}</p>}
            <p className="meta">
              {recipe.servings ? `Serves ${recipe.servings}` : "Servings not stated"}
              {recipe.equipment.length > 0 && ` · ${recipe.equipment.join(", ")}`}
              {recipe.processing?.model_id && <> · <span title={`prompt ${recipe.processing.prompt_version}`}>model {recipe.processing.model_id}</span></>}
            </p>
          </>
        )}
        <div className="row wrap">
          <div className="seg" role="group" aria-label="Script">
            {(["original", "romanized", "english"] as Script[]).map((s) => (
              <button key={s} aria-pressed={script === s} onClick={() => setScript(s)}>
                {s === "original" ? "मूल" : s === "romanized" ? "Hinglish" : "English"}
              </button>
            ))}
          </div>
          <Link className="btn primary" to={`/recipes/${recipe.recipe_id}/cook`}>Cooking mode</Link>
          {!editing && <button className="btn" onClick={() => setEditing(true)}>Edit</button>}
          <button className="btn danger-outline" onClick={remove}>Delete</button>
        </div>
        {recipe.audio_url && (
          <audio ref={audio} controls src={recipe.audio_url} className="recording"
            onTimeUpdate={(e) => { if (stopAt.current && e.currentTarget.currentTime >= stopAt.current) { e.currentTarget.pause(); stopAt.current = null; setPlaying(null); } }}
            onPause={() => setPlaying(null)} />
        )}
      </header>

      {err && <p className="notice error" role="alert">{err}</p>}

      {open.length > 0 && (
        <section className="card clarify" aria-labelledby="q-title">
          <h2 id="q-title">{open.length} question{open.length > 1 ? "s" : ""} only you can answer</h2>
          <p className="muted small">We never guess amounts like “thoda sa”. Answer what you know — the original words are kept.</p>
          {open.map((c) => (
            <ClarificationForm key={c.clarification_id} c={c} recipe={recipe} onSaved={(r) => { setRecipe({ ...r, audio_url: recipe.audio_url, evidence: r.evidence }); setScaled(null); }} />
          ))}
        </section>
      )}

      <div className="cols">
        <section aria-labelledby="ing-title">
          <h2 id="ing-title">Ingredients</h2>
          <div className="scale row">
            <label>Scale to <input type="number" min={1} max={200} value={target || ""} onChange={(e) => setTarget(Number(e.target.value))} /> servings</label>
            <button className="btn small" onClick={doScale} disabled={!recipe.servings || !target}>Scale</button>
            {!recipe.servings && <span className="muted small">Set servings (Edit) to enable scaling.</span>}
          </div>
          <ul className="ing-list">
            {recipe.ingredients.map((i) => (
              <IngredientRow key={i.ingredient_id} i={i} script={script} scaled={scaled?.[i.ingredient_id]}>
                <EvidenceLinks ids={i.evidence_ids} />
              </IngredientRow>
            ))}
          </ul>
        </section>

        <section aria-labelledby="steps-title">
          <h2 id="steps-title">Steps</h2>
          <ol className="step-list">
            {recipe.steps.map((s) => (
              <li key={s.step_id} className={s.requires_confirmation ? "flag" : ""}>
                <p lang={script === "original" ? "hi" : undefined}>{pick(script, s.instruction_original, s.instruction_romanized, s.instruction_normalized)}</p>
                {s.cues.length > 0 && <p className="cue">Cue: {s.cues.join(" · ")}</p>}
                {s.duration_text && <p className="cue">Time: {s.duration_text}</p>}
                <div className="row wrap">
                  <span className={`chip ${CERTAINTY[s.certainty].cls}`} title={CERTAINTY[s.certainty].help}>{CERTAINTY[s.certainty].label}</span>
                  <EvidenceLinks ids={s.evidence_ids} />
                </div>
              </li>
            ))}
          </ol>
        </section>
      </div>

      {transcript && (
        <details className="card transcript">
          <summary>Full transcript ({transcript.segments.length} segments, {transcript.source === "aws_transcribe" ? "Amazon Transcribe" : "local fixture"})</summary>
          <ol>
            {transcript.segments.map((s) => (
              <li key={s.segment_id}>
                <button className="ev" disabled={!recipe.audio_url} onClick={() => play({ evidence_id: s.segment_id, type: "transcript", segment_ids: [], start_ms: s.start_ms, end_ms: s.end_ms })}>
                  ▶ {fmt(s.start_ms)}
                </button>
                <span lang="hi">{s.text}</span>
                {s.confidence != null && <span className="muted small" title="Mean word confidence reported by Amazon Transcribe"> · {Math.round(s.confidence * 100)}%</span>}
              </li>
            ))}
          </ol>
        </details>
      )}
    </article>
  );
}

function IngredientRow({ i, script, scaled, children }: { i: Ingredient; script: Script; scaled?: ScaledIngredient["result"]; children: React.ReactNode }) {
  const c = CERTAINTY[i.certainty];
  let qty = <span className={`q ${i.quantity.kind}`}>{qtyLabel(i.quantity)}</span>;
  if (scaled) {
    qty = scaled.scaled
      ? <span className="q exact" title={`originally “${i.quantity.text}”`}>{scaled.scaled_value}{scaled.scaled_value_max ? `–${scaled.scaled_value_max}` : ""} {i.quantity.unit ?? ""}</span>
      : <span className={`q ${i.quantity.kind}`} title={scaled.note ?? ""}>{qtyLabel(i.quantity)} <small>(not scaled)</small></span>;
  }
  return (
    <li className={i.requires_confirmation ? "flag" : ""}>
      {qty} <span lang={script === "original" ? "hi" : undefined}>{pick(script, i.name_original, i.name_romanized, i.name_normalized)}</span>
      <span className={`chip ${i.quantity.kind === "vague" && i.certainty !== "user_confirmed" ? "vague" : c.cls}`} title={i.quantity.vague_reason ?? c.help}>
        {i.quantity.kind === "vague" && i.certainty !== "user_confirmed" ? i.quantity.vague_reason : c.label}
      </span>
      {i.quantity.unit_ambiguous && i.certainty !== "user_confirmed" && <span className="chip vague" title="Spoon/katori/glass sizes vary">size unclear</span>}
      {children}
    </li>
  );
}

function ClarificationForm({ c, recipe, onSaved }: { c: Clarification; recipe: Recipe; onSaved: (r: Recipe) => void }) {
  const [answer, setAnswer] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  return (
    <form className="q-form" onSubmit={async (e) => {
      e.preventDefault();
      setBusy(true);
      setErr(null);
      try {
        onSaved(await api.clarify(recipe.recipe_id, c.clarification_id, answer.trim(), recipe.version));
      } catch (e) {
        setErr(e instanceof ApiError && e.status === 409 ? "This recipe changed elsewhere — reload the page." : e instanceof Error ? e.message : "Failed");
      } finally {
        setBusy(false);
      }
    }}>
      <label>{c.question}
        <div className="row">
          <input required maxLength={500} value={answer} onChange={(e) => setAnswer(e.target.value)} placeholder="e.g. 1 tsp, or ‘to taste’" />
          <button className="btn small primary" disabled={busy || !answer.trim()}>Save</button>
        </div>
      </label>
      {err && <p className="notice error small">{err}</p>}
    </form>
  );
}

function EditHeader({ recipe, onDone }: { recipe: Recipe; onDone: (r: Recipe | null) => void }) {
  const [title, setTitle] = useState(recipe.title);
  const [servings, setServings] = useState<number | "">(recipe.servings ?? "");
  const [err, setErr] = useState<string | null>(null);
  return (
    <form className="edit-head" onSubmit={async (e) => {
      e.preventDefault();
      try {
        const r = await api.patch(recipe.recipe_id, recipe.version, { title: title.trim(), servings: servings === "" ? null : servings });
        onDone({ ...r, audio_url: recipe.audio_url, evidence: recipe.evidence });
      } catch (e) {
        setErr(e instanceof ApiError && e.status === 409 ? "Recipe changed elsewhere — reload." : "Couldn't save.");
      }
    }}>
      <label>Title<input required maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} /></label>
      <label>Servings<input type="number" min={1} max={200} value={servings} onChange={(e) => setServings(e.target.value ? Number(e.target.value) : "")} /></label>
      {err && <p className="notice error">{err}</p>}
      <div className="row"><button className="btn primary small">Save</button><button type="button" className="btn small" onClick={() => onDone(null)}>Cancel</button></div>
    </form>
  );
}
