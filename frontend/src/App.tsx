import { useEffect, useState, type ReactNode } from "react";
import { BrowserRouter, Link, Navigate, NavLink, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { auth, currentUser, LOCAL_MODE } from "./lib/auth";
import Capture from "./pages/Capture";
import Cook from "./pages/Cook";
import JobPage from "./pages/JobPage";
import Landing from "./pages/Landing";
import Library from "./pages/Library";
import Login from "./pages/Login";
import RecipePage from "./pages/RecipePage";

function useUser() {
  const [user, setUser] = useState<string | null | undefined>(undefined);
  const loc = useLocation();
  useEffect(() => { currentUser().then(setUser); }, [loc.pathname]);
  return user;
}

function Protected({ user, children }: { user: string | null | undefined; children: ReactNode }) {
  const loc = useLocation();
  if (user === undefined) return <p className="muted center">Loading…</p>;
  if (!user) return <Navigate to="/login" state={{ from: loc.pathname }} replace />;
  return <>{children}</>;
}

function Shell() {
  const user = useUser();
  const nav = useNavigate();
  return (
    <>
      {LOCAL_MODE && (
        <div className="local-banner" role="status">
          {import.meta.env.VITE_LOCAL_BANNER ?? "LOCAL MODE — sample fixtures, not live AI. Nothing here was transcribed or extracted by AWS."}
        </div>
      )}
      <header className="topbar">
        <Link to="/" className="brand" aria-label="Andaaz Se home">
          <span className="brand-mark" aria-hidden>अ</span> Andaaz Se
        </Link>
        <nav>
          {user && <NavLink to="/capture">Record</NavLink>}
          {user && <NavLink to="/recipes">My recipes</NavLink>}
          {user && !LOCAL_MODE && (
            <button className="link" onClick={async () => { await auth.signOut(); nav("/"); }}>Sign out</button>
          )}
          {user === null && <NavLink to="/login">Sign in</NavLink>}
        </nav>
      </header>
      <main>
        <Routes>
          <Route path="/" element={<Landing signedIn={!!user} />} />
          <Route path="/login" element={<Login />} />
          <Route path="/capture" element={<Protected user={user}><Capture /></Protected>} />
          <Route path="/jobs/:jobId" element={<Protected user={user}><JobPage /></Protected>} />
          <Route path="/recipes" element={<Protected user={user}><Library /></Protected>} />
          <Route path="/recipes/:recipeId" element={<Protected user={user}><RecipePage /></Protected>} />
          <Route path="/recipes/:recipeId/cook" element={<Protected user={user}><Cook /></Protected>} />
          <Route path="*" element={<p className="center">Page not found. <Link to="/">Go home</Link></p>} />
        </Routes>
      </main>
      <footer className="footer">Your recordings are private to you. Delete a recipe and its audio goes with it.</footer>
    </>
  );
}

export default function App() {
  return <BrowserRouter><Shell /></BrowserRouter>;
}
