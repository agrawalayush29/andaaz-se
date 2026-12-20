import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../lib/api";
import type { RecipeSummary } from "../lib/types";

export default function Library() {
  const [items, setItems] = useState<RecipeSummary[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [q, setQ] = useState("");
  const [err, setErr] = useState<string | null>(null);

  const load = async (c?: string) => {
    setLoading(true);
    try {
      const r = await api.recipes(c);
      setItems((prev) => (c ? [...prev, ...r.items] : r.items));
      setCursor(r.next_cursor);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Couldn't load recipes.");
    } finally {
      setLoading(false);
    }
  };
  useEffect(() => { load(); }, []);

  const shown = items.filter((i) => i.title.toLowerCase().includes(q.trim().toLowerCase()));
  return (
    <div>
      <div className="row between">
        <h1>My recipes</h1>
        <Link className="btn primary" to="/capture">+ New recording</Link>
      </div>
      <input className="search" type="search" placeholder="Search by title" aria-label="Search recipes" value={q} onChange={(e) => setQ(e.target.value)} />
      {err && <p className="notice error">{err}</p>}
      {!loading && items.length === 0 && (
        <div className="card center">
          <p>No recipes yet. Record someone cooking and it will appear here.</p>
        </div>
      )}
      <ul className="library">
        {shown.map((r) => (
          <li key={r.recipe_id} className="card">
            <Link to={`/recipes/${r.recipe_id}`}><h2>{r.title}</h2></Link>
            <p className="muted small">Updated {new Date(r.updated_at).toLocaleDateString()}</p>
            {r.open_clarifications > 0 && <span className="chip vague">{r.open_clarifications} question{r.open_clarifications > 1 ? "s" : ""} for you</span>}
          </li>
        ))}
      </ul>
      {cursor && <button className="btn" disabled={loading} onClick={() => load(cursor)}>Load more</button>}
    </div>
  );
}
