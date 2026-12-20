# Andaaz Se — Winter Hacks 2026 writeup

## The problem
Every winter, families make gajar ka halwa, sarson ka saag and pinni the way Dadi does, and nobody has it
written down. When you ask, the answer is "namak? andaaz se" ("salt? by feel"), "thoda sa ghee", or "ek mutthi
kaju". The knowledge lives in a voice, in Hindi, English or both, and it gets lost.

Ordinary transcription isn't enough, and an AI that "fills in the gaps" is worse: it confidently turns "thoda sa"
into "1 tsp" and the family recipe quietly becomes someone else's.

**Who it's for:** a grandchild home for the winter holidays who wants to record Dadi cooking, and then actually
cook it themselves.

## What we built
1. **Record or upload** a cooking session in the browser, with explicit consent.
2. **Amazon Transcribe (hi-IN)** produces a timestamped transcript.
3. A **Strands Agents** agent on **Amazon Bedrock** extracts ingredients, steps and cues ("jab tak rang badal na
   jaaye", "until the colour changes") into a strict schema. It has no tools; the transcript is treated as
   untrusted data.
4. **Deterministic Python** (not the AI) checks everything:
   - vague phrases (thoda sa, ek mutthi, chutki, swaad anusaar, andaaz se, in Roman and Devanagari) are never
     turned into numbers;
   - any amount the model claims that is not actually in the cited part of the transcript is dropped;
   - any step the model can't link to a real transcript segment is marked "not found in audio".
5. Every unclear amount becomes a **question for the cook**. Answers are stored as "you confirmed", and the
   original words are kept.
6. **Evidence timeline:** every ingredient and step has a ▶ button that plays the exact moment it was said.
7. **Scaling** (4 → 8 servings) multiplies only exact amounts and leaves "andaaz se" unscaled.
8. **Cooking mode** with large steps, a timer and an ingredient checklist. Script toggle: मूल / Hinglish / English.

This answers the organisers' "hard part" for this idea ("thoda sa comes with a gesture the microphone can't
capture"): instead of guessing what the gesture meant, the app asks.

## Where AWS fits
| AWS | Role | Status |
|---|---|---|
| Amazon Transcribe | Hindi (hi-IN) batch speech-to-text with timestamps | ✅ run for real in ap-south-1 (shown in video) |
| Strands Agents (AWS open source) | Bounded, tool-less recipe extraction agent with structured output | ✅ code; see Bedrock note |
| Amazon Bedrock | Claude Haiku 5.5 via the **India-only** inference profile (Mumbai + Hyderabad only) | ⚠️ our new account is blocked by AWS until it's verified |
| AWS Step Functions | Transcribe → bounded polling → extract → validate, with one catch-all into a visible FAILED state | ✅ deployed |
| AWS Lambda (Python 3.12, arm64) | API and workflow tasks | ✅ deployed |
| Amazon API Gateway (HTTP API) | 10 routes, every one behind a Cognito JWT authorizer | ✅ deployed |
| Amazon Cognito | Sign-up / sign-in (SRP, no client secret) | ✅ deployed |
| Amazon DynamoDB | Single table; every key starts with the user's id, so users can't reach each other's data | ✅ deployed |
| Amazon S3 | Private media; short-lived presigned uploads; file type checked by magic bytes | ✅ deployed |
| CloudWatch + X-Ray | Alarms, dashboard, tracing | ✅ deployed |
| CloudFront (+ OAC) | Single-origin site | ⚠️ in code; AWS requires account verification first |
| AWS CDK (TypeScript) | All of the above as code, with assertion tests | ✅ |

## Honest status
- **Works:** the full journey (upload → processing → recipe → questions → scaling → cooking mode) runs in the app.
- **Real Transcribe:** shown on real AWS in the video.
- **AI extraction step in the demo:** this uses a clearly labelled local sample ("LOCAL MODE"). Our brand-new AWS
  account gets `Operation not allowed` from Bedrock on every model, which is an AWS-side restriction pending
  account verification.
- **Tests:** 45 backend tests and 9 infrastructure tests pass. They cover cross-user access, spoofed files,
  prompt injection and invented quantities.

## AI tools used
- **Claude Code** (Anthropic): architecture review of our spec, code generation, tests, debugging and docs.
- The app itself uses Amazon Bedrock (Claude Haiku 5.5) at runtime.

## About the demo video
- It's a live screen recording of the app on localhost in **live-AWS mode** (`scripts/live_aws_api.py`). On screen:
  - the browser uploads straight to the real S3 bucket;
  - the job and recipe are saved in the real DynamoDB table;
  - a real Amazon Transcribe hi-IN job runs, with its timestamps and confidence shown;
  - the Strands agent really calls Bedrock, and the account's refusal appears in the live backend log;
  - a terminal runs AWS CLI commands live to show the S3 objects, the DynamoDB item, the Transcribe job, the deployed stacks and the state machine, and the API's 401.
- The recipe *structure* is a labelled sample (`tests/fixtures/sample_extraction_gajar.json`), written against the real transcript because Bedrock isn't enabled yet. Validation, questions, timestamps and evidence playback run for real on it.
- The narration and the cook's sample recording are synthetic voices from **Amazon Polly**: the generative "Kajal" (en-IN) voice for the narration, and the neural "Kajal" (hi-IN) voice for the cook.

## Open source used
React, Vite, Pydantic, boto3, Strands Agents, AWS CDK, Amplify JS (auth), moto (test doubles only).
