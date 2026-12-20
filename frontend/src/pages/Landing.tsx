import { Link } from "react-router-dom";

export default function Landing({ signedIn }: { signedIn: boolean }) {
  return (
    <div className="landing">
      <section className="hero">
        <p className="eyebrow">For the recipes that were never written down</p>
        <h1>
          “Namak? <em>Andaaz se.</em>”
        </h1>
        <p className="lede">
          Record Dadi, Nani or Mummy cooking — in Hindi, English or both. Andaaz Se turns it into a recipe you can
          follow, <strong>without pretending to know what “thoda sa” means.</strong> Every step links back to the
          moment she said it.
        </p>
        <div className="actions">
          <Link className="btn primary" to={signedIn ? "/capture" : "/login"}>Start a recording</Link>
          {signedIn && <Link className="btn" to="/recipes">My recipes</Link>}
        </div>
      </section>

      <section className="how" aria-labelledby="how">
        <h2 id="how">How it works</h2>
        <ol className="steps-row">
          <li><span className="num">1</span><h3>Record</h3><p>Cook as usual and talk. Phone mic is enough.</p></li>
          <li><span className="num">2</span><h3>Listen</h3><p>Amazon Transcribe writes down what was said, with timestamps.</p></li>
          <li><span className="num">3</span><h3>Structure</h3><p>An AI model on Amazon Bedrock pulls out ingredients and steps.</p></li>
          <li><span className="num">4</span><h3>Ask</h3><p>Vague amounts stay vague until <em>you</em> confirm them.</p></li>
        </ol>
      </section>

      <section className="sample card" aria-labelledby="sample">
        <h2 id="sample">What you get <span className="tag demo">Sample</span></h2>
        <ul className="ing-list">
          <li><span className="q exact">1 katori</span> arhar dal <span className="chip explicit">said clearly</span></li>
          <li><span className="q vague">thoda sa</span> jeera <span className="chip vague">needs your answer</span></li>
          <li><span className="q vague">ek mutthi</span> lahsun <span className="chip vague">needs your answer</span></li>
          <li><span className="q">—</span> hara dhaniya <span className="chip unknown">amount not said</span></li>
        </ul>
      </section>

      <section className="privacy" aria-labelledby="privacy">
        <h2 id="privacy">Privacy</h2>
        <p>
          Recordings are processed only on AWS, stored privately, and visible only to you. We ask for consent before
          anything is processed, and deleting a recipe deletes its audio and transcript.
        </p>
      </section>
    </div>
  );
}
