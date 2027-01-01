# Andaaz Se — Winter Hacks 2026

> Don't just transcribe the recipe. Preserve the wisdom behind it.

**Repo:** https://github.com/agrawalayush29/andaaz-se · **Demo video:** https://youtu.be/u0m1uweBH-c

**Team:** Ayush Agrawal (lead), Shourya Pachouri, Ayush Gupta, Someah Varshney. See [CONTRIBUTORS.md](CONTRIBUTORS.md).

## The problem
Every winter, families make gajar ka halwa, sarson ka saag and pinni the way Dadi does, and almost none of it is
written down. Ask how much salt and the answer is *"andaaz se"* (by feel), *"thoda sa ghee"* (a little ghee), or
*"ek mutthi kaju"* (a handful of cashews). The knowledge lives in a voice, in Hindi, English or both, and it
disappears with the people who carry it.

Plain transcription doesn't capture it. An AI that "fills the gaps" is worse: it confidently turns *thoda sa*
into "1 tsp", and the family recipe quietly becomes someone else's.

**Who it's for:** a grandchild home for the winter holidays who wants to record Dadi cooking, and then actually
cook it themselves.

## What we built
1. **Capture:** record or upload a cooking session in the browser, with explicit consent. Audio goes straight
   to a private S3 bucket through a short-lived presigned URL; the type is checked by magic bytes.
2. **Listen:** Amazon Transcribe (hi-IN) produces timestamped Devanagari segments with confidence scores.
3. **Structure:** a Strands Agents agent on Amazon Bedrock extracts title, ingredients, steps and doneness cues
   (*"jab tak rang badal na jaaye"*, "until the colour changes") into a strict Pydantic schema. The agent has no
   tools, and the transcript is treated as untrusted data.
4. **Validate:** deterministic Python checks everything the model returns. This is the core idea.
   - Vague phrases (*thoda sa, ek mutthi, chutki bhar, swaad anusaar, andaaz se*, in Roman and Devanagari) are
     **never** turned into numbers.
   - Any amount that isn't actually in the cited transcript segment is dropped.
   - Invented segment links and timestamps are discarded, and the step is marked "not found in audio".
5. **Ask:** every unclear amount becomes a **question for the cook**. Answers are stored as "you confirmed",
   and the original words are kept.
6. **Trace:** every ingredient and step has a ▶ button that plays the exact moment it was said.
7. **Use:** scaling (4 → 8 servings) changes only exact amounts and leaves *andaaz se* alone. There's a
   cooking mode with big steps, cues, a timer and a checklist, a script toggle (मूल / Hinglish / English), and a
   private recipe library.

This tackles the organisers' stated "hard part" for this idea: *thoda sa* comes with a gesture the microphone
can't capture. Andaaz Se doesn't guess what the gesture meant; it asks.

## Where AWS fits
| Service | Role in Andaaz Se | Status |
|---|---|---|
| Amazon Transcribe | Hindi (hi-IN) speech-to-text with timestamps and confidence | ✅ live; shown in the demo |
| Amazon S3 | Private audio and transcripts; presigned browser upload | ✅ deployed; live in the demo |
| Amazon DynamoDB | Single table; every key starts with the user's id, so users can't reach each other's data | ✅ deployed; live in the demo |
| Strands Agents (AWS open source) | Bounded, tool-less extraction agent with structured output | ✅ code; makes the real call in the demo |
| Amazon Bedrock | Claude Haiku 5.5 via the **India-only** inference profile (Mumbai + Hyderabad), so recordings stay in India | ⚠️ AWS refuses Bedrock on our new account (`Operation not allowed`) |
| AWS Step Functions | Transcribe → bounded polling → extract → validate, with one catch-all into a visible FAILED state | ✅ deployed |
| AWS Lambda (Python 3.12, arm64) | API and workflow tasks | ✅ deployed |
| Amazon API Gateway (HTTP API) | 10 routes, every one behind a Cognito JWT authorizer | ✅ deployed; 401 without a token, shown in the demo |
| Amazon Cognito | Sign-up / sign-in (SRP, no client secret) | ✅ deployed |
| CloudWatch + X-Ray | Alarms, dashboard, tracing | ✅ deployed |
| AWS Budgets | Monthly cost alarm | ✅ in code |
| Amazon CloudFront (+ OAC) | Single-origin site hosting | ⚠️ in code; AWS requires account verification first |
| Amazon Polly | Voices in the demo video (narrator and the cook's sample recording) | ✅ used for the video |
| AWS CDK (TypeScript) | All infrastructure as code, with assertion tests | ✅ |

## Honest status
- **Real, live on AWS (shown in the video):**
  - the browser uploads to S3;
  - jobs and recipes are stored in DynamoDB;
  - Amazon Transcribe returned 7 hi-IN segments at 84–98% confidence;
  - the Strands agent calls Bedrock, and the account's refusal is visible in the live backend log;
  - the deployed API rejects requests without a token;
  - all of this runs from the localhost app (`scripts/live_aws_api.py`).
- **Not live yet:** Bedrock extraction, blocked by AWS for our new account. Until it opens, the recipe structure
  in the demo is a **labelled sample** (`tests/fixtures/sample_extraction_gajar.json`) written against the real
  transcript. Validation, questions, timestamps and evidence playback run for real on it, and the UI labels it.
- **Not run in the demo:** the Step Functions + Lambda pipeline is deployed but not executed in the demo (the
  localhost server runs the same task code directly). CloudFront is waiting on account verification.
- **Tests:** 45 backend tests (pytest + moto) and 9 CDK assertion tests pass. They cover cross-user access,
  spoofed files, prompt injection in transcripts, invented quantities and invented timestamps.

## How to run it
See [README.md](README.md). It covers three modes:
- **Offline:** fixtures only, no AWS needed.
- **Live-AWS localhost:** real S3, Transcribe, DynamoDB and the Bedrock call.
- **Deploy:** CDK.

## About the demo video
- It's a live screen recording at 1920×1080 of the app on `localhost:5173` in live-AWS mode. The only edits are
  highlight callouts, a backend-log panel showing the real server log, and a browser bar drawn with the real page
  URL.
- A terminal segment runs AWS CLI commands live: the S3 objects, the DynamoDB item, the Transcribe job, the
  deployed stacks, the state machine, and the API's 401.
- The narration and the cook's sample recording are synthetic **Amazon Polly** voices: generative "Kajal" (en-IN)
  for the narrator and neural "Kajal" (hi-IN) for the cook. The background tone is generated, not third-party
  music.

## AI tools used
- **Claude Code** (Anthropic, Claude Opus 5.5): review of our original spec, architecture, code generation,
  tests, debugging, AWS deployment help, documentation and producing the demo video.
- At runtime the app uses Amazon Bedrock (Claude Haiku 5.5) through Strands Agents.

## Open source used
React, Vite, React Router, Amplify JS (auth only), Pydantic, boto3, Strands Agents, AWS CDK, moto (test doubles),
Playwright (recording the demo).
