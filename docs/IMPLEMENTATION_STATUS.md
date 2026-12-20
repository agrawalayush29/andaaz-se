# Implementation status — 2026-12-20

Legend: ✅ implemented & tested · 🟡 implemented, not yet run on AWS · 🧪 local fixture only · ⬜ planned

## Stage 1 — audit, domain, contracts
| Item | Status | Evidence |
|---|---|---|
| Repo audit | ✅ | Folder was empty; no non-AWS dependencies to migrate. |
| Domain models (Job, Recipe, Ingredient, Step, Evidence, Clarification, ConsentRecord) | ✅ | `backend/src/andaaz/domain/models.py`, strict Pydantic, `extra=forbid` |
| Job state machine + transition table | ✅ | `domain/states.py`; tests in `tests/unit/test_domain.py` |
| Deterministic quantity engine (Roman + Devanagari, vague lexicon, ranges, scaling) | ✅ | `domain/quantities.py`; 20+ cases |
| Evidence validation + hallucination guardrail | ✅ | `domain/normalize.py`; invented segment ids & unsupported quantities are dropped |
| API contracts (10 routes incl. `/transcript`) | ✅ | `api/app.py`; flow + isolation tests |
| DynamoDB key design, conditional writes, optimistic locking, pagination | ✅ | `adapters/repo.py`, `docs/DATABASE.md` |
| ADR set / full doc list from v1 Stage 5 | ⬜ | Decisions are recorded in `MASTER_PROMPT_REVIEW.md` for now |

## Stage 2 — infrastructure
| Item | Status | Evidence |
|---|---|---|
| CDK stacks: Data, Identity, Backend (API+workflow+observability), Edge | 🟡 | `cdk synth` clean; 8 assertion tests pass |
| Private S3 + OAC, single origin `/api/*`, CSP & security headers | 🟡 | `edge-stack.ts` |
| Cognito SRP client (no secret), JWT authorizer on every route | 🟡 | tests assert 10/10 routes are JWT |
| Bedrock IAM scoped to configured model + approved Regions | 🟡 | test asserts no `bedrock:*` wildcard Region |
| Alarms, dashboard, X-Ray, log retention, budget | 🟡 | `backend-stack.ts` |
| Synth-time security aspect (public buckets, admin/wildcard IAM) | ✅ | `lib/security-checks.ts` |
| CodePipeline/CodeBuild | ⬜ | P1 |
| WAF | ⬜ | P1 (needs us-east-1 WebACL for CloudFront) |

## Stage 3 — AI workflow
| Item | Status | Evidence |
|---|---|---|
| Step Functions: Transcribe SDK integration + bounded poll (120×15 s) + catch-all → FAILED | 🟡 | definition inspected after synth |
| Transcribe JSON parser (audio_segments or punctuation grouping) | ✅ | tests |
| Strands agent, no tools, structured output, delimited untrusted transcript | 🟡 | written against strands-agents 1.70.0 API; **not yet invoked against Bedrock** |
| Prompt-injection tests | ✅ | delimiter escape + "injected 500 gram" guardrail tests |
| Hindi/Hinglish test corpus with real recordings | ⬜ | **Needs real recordings from your family** |
| Preflight (Region/model/Transcribe) | 🟡 | `scripts/preflight.py` — blocked today: AWS credentials expired |

## Stage 4 — frontend
| Item | Status |
|---|---|
| Landing, auth (sign-in/up/verify/reset), capture (record/upload + consent), real job status, recipe view with evidence playback, 3-script toggle, clarifications, scaling, edit, delete, library, cooking mode | ✅ in local mode (clicked through end-to-end); 🟡 against Cognito/AWS |
| Image evidence upload UI | ⬜ (API supports it) |
| Transcript correction → re-extract | ⬜ P1 |
| Playwright / a11y tests | ⬜ |

## Stage 5
Not started (requires deployment).

## Known limitations
- Hinglish transcription quality is unmeasured. `hi-IN` output is Devanagari; English words may be transliterated.
- Media is not malware-scanned; raw audio has no lifecycle expiry (deleted only with the recipe).
- Media-bucket CORS allows `https://*.cloudfront.net` (presigned signature is the real boundary); tighten with a custom domain.
- Library search filters the current page only.
- Duration (≤30 min) is enforced by Transcribe timeout, not checked before processing.

## Deployment log — 2026-12-20 (dev, ap-south-1)
| Stack | Status |
|---|---|
| CDKToolkit (bootstrap) | ✅ deployed (default CloudFormation execution policy = AdministratorAccess; tighten later) |
| Andaaz-dev-Data | ✅ deployed |
| Andaaz-dev-Identity | ✅ deployed (Cognito user pool, SRP auth) |
| Andaaz-dev-Backend | ✅ deployed — API `https://iqeqxa000i.execute-api.ap-south-1.amazonaws.com`; smoke: no/forged token → 401, direct Lambda invoke → 200 from DynamoDB |
| Andaaz-dev-Edge | ❌ blocked: "Your account must be verified before you can add new CloudFront resources" (AWS Support) |

Account-level blockers (need an AWS Support case): CloudFront verification; Bedrock `Operation not allowed` on every model.
New-account Lambda concurrency limit is 10, so `extractConcurrency` is unset for dev (set `-c extractConcurrency=5` once the limit is raised).
Until CloudFront works: `npm --prefix frontend run dev -- --mode aws` runs the UI locally against the deployed backend.

Live-AWS localhost mode (`scripts/live_aws_api.py`) was exercised end to end on 2026-12-20: browser → S3 presigned upload → DynamoDB → Amazon Transcribe hi-IN (COMPLETED, 7 segments, 84–98% confidence) → Strands/Bedrock call (refused by the account) → labelled sample extraction → deterministic validation → DynamoDB.
