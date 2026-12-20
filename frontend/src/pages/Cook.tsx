import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "../lib/api";
import type { Recipe } from "../lib/types";

export default function Cook() {
  const { recipeId = "" } = useParams();
  const [recipe, setRecipe] = useState<Recipe | null>(null);
  const [i, setI] = useState(0);
  const [have, setHave] = useState<Set<string>>(new Set());
  const [timer, setTimer] = useState<number | null>(null);
  const [mins, setMins] = useState(5);

  useEffect(() => { api.recipe(recipeId).then(setRecipe); }, [recipeId]);
  useEffect(() => {
    if (timer === null || timer <= 0) return;
    const t = setTimeout(() => setTimer((s) => (s ?? 1) - 1), 1000);
    return () => clearTimeout(t);
  }, [timer]);
  useEffect(() => {
    // keep the screen awake while cooking, where supported
    let lock: { release: () => Promise<void> } | undefined;
    (navigator as Navigator & { wakeLock?: { request: (t: "screen") => Promise<typeof lock> } }).wakeLock
      ?.request("screen").then((l) => { lock = l; }).catch(() => undefined);
    return () => { lock?.release(); };
  }, []);

  if (!recipe) return <p className="muted center">Loading…</p>;
  const step = recipe.steps[i];
  const toggle = (id: string) => setHave((s) => { const n = new Set(s); n.has(id) ? n.delete(id) : n.add(id); return n; });

  return (
    <div className="cook">
      <div className="row between">
        <Link to={`/recipes/${recipe.recipe_id}`}>← {recipe.title}</Link>
        <span className="muted">Step {i + 1} of {recipe.steps.length}</span>
      </div>
      <progress max={recipe.steps.length} value={i + 1} aria-label="Progress" />

      {step && (
        <section className="cook-step" aria-live="polite">
          <p className="big-text">{step.instruction_romanized ?? step.instruction_original}</p>
          <p className="muted">{step.instruction_normalized}</p>
          {step.cues.length > 0 && <p className="cue">Look for: {step.cues.join(" · ")}</p>}
        </section>
      )}
      <div className="row center-row">
        <button className="btn big" disabled={i === 0} onClick={() => setI(i - 1)}>← Back</button>
        <button className="btn primary big" disabled={i >= recipe.steps.length - 1} onClick={() => setI(i + 1)}>Next →</button>
      </div>

      <div className="cols">
        <section className="card">
          <h2>Timer</h2>
          {timer === null || timer <= 0 ? (
            <div className="row">
              <input type="number" min={1} max={180} value={mins} onChange={(e) => setMins(Number(e.target.value))} aria-label="Minutes" />
              <button className="btn" onClick={() => setTimer(mins * 60)}>Start {mins} min</button>
              {timer === 0 && <strong role="alert">Time's up!</strong>}
            </div>
          ) : (
            <div className="row">
              <span className="big-text">{Math.floor(timer / 60)}:{String(timer % 60).padStart(2, "0")}</span>
              <button className="btn" onClick={() => setTimer(null)}>Stop</button>
            </div>
          )}
        </section>
        <section className="card">
          <h2>Ingredients</h2>
          <ul className="checklist">
            {recipe.ingredients.map((g) => (
              <li key={g.ingredient_id}>
                <label className="check">
                  <input type="checkbox" checked={have.has(g.ingredient_id)} onChange={() => toggle(g.ingredient_id)} />
                  <span className={have.has(g.ingredient_id) ? "done" : ""}>
                    <b className={`q ${g.quantity.kind}`}>{g.quantity.kind === "unknown" ? "—" : g.quantity.text}</b> {g.name_romanized ?? g.name_original}
                  </span>
                </label>
              </li>
            ))}
          </ul>
        </section>
      </div>
    </div>
  );
}
