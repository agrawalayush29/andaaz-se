# Andaaz Se

> Don't just transcribe the recipe. Preserve the wisdom behind it.

**[Watch the demo video](https://youtu.be/u0m1uweBH-c)** (2 min 23 s)

Record a family member cooking (Hindi / English / Hinglish). Amazon Transcribe writes down what was said with
timestamps, a Strands agent on Amazon Bedrock structures it into a recipe, and **deterministic code** makes sure
vague amounts like *thoda sa*, *ek mutthi*, *andaaz se* are never turned into invented numbers — they become
questions only the cook can answer. Every ingredient and step links back to the moment it was said.

AWS-only: S3 + CloudFront (OAC), Cognito, API Gateway HTTP API, Lambda (Python 3.12, arm64), Step Functions,
Transcribe, Bedrock, DynamoDB, CloudWatch/X-Ray, Budgets — all defined in AWS CDK (TypeScript).

## Status (honest)

- **Deployed (ap-south-1, dev):** the Data, Identity and Backend stacks: S3, DynamoDB, Cognito, API Gateway, Lambda,
  Step Functions, and CloudWatch alarms.
- **Live AWS from localhost:** the demo runs the real app on localhost against real S3, DynamoDB and Amazon Transcribe
  (hi-IN). See "Live-AWS localhost mode" below.
- **Blocked by AWS on our new account:** Bedrock (`Operation not allowed` on every model) and CloudFront (account
  verification). Until Bedrock opens, recipe *structure* in the demo is a labelled sample; transcription, timestamps,
  validation and storage are real.
- **Tests:** 45 backend (pytest + moto) and 9 CDK assertion tests pass.

Full details: [docs/IMPLEMENTATION_STATUS.md](docs/IMPLEMENTATION_STATUS.md) · Hackathon writeup: [WRITEUP.md](WRITEUP.md) · Team: [CONTRIBUTORS.md](CONTRIBUTORS.md)

## Layout

```
backend/src/andaaz/   domain/ (models, states, quantities, normalize)  adapters/ (DynamoDB, S3, Transcribe output)
                      api/app.py (Lambda API)  workers/tasks.py (Step Functions tasks)  agents/extractor.py (Strands)
infrastructure/cdk/   Data, Identity, Backend (API + workflow + alarms), Edge (CloudFront) stacks + assertion tests
frontend/             React + TypeScript + Vite
scripts/              local_api.py (offline dev server), live_aws_api.py (localhost on real AWS), build_layer.sh, preflight.py
tests/                unit/ (pytest, moto for AWS doubles), fixtures/
docs/                 MASTER_PROMPT_REVIEW.md, IMPLEMENTATION_STATUS.md, DATABASE.md
```

## Run locally (no AWS needed)

Uses the real API code against an emulated DynamoDB/S3 and a **hand-written fixture** instead of
Transcribe/Bedrock. The UI shows a permanent "LOCAL MODE" banner and every recipe is tagged `LOCAL_FAKE`.

```powershell
python -m venv backend/.venv; backend/.venv/Scripts/python -m pip install pydantic==2.14.4 boto3==1.35.90 "moto[server,dynamodb,s3]==5.0.26" pytest==8.3.4 ruff==0.8.4 strands-agents==1.70.0 uv==0.9.18
```
```powershell
backend/.venv/Scripts/python scripts/local_api.py
```
```powershell
cd frontend; copy .env.example .env.local; npm install; npm run dev
```
Open http://localhost:5173 and upload any audio file (e.g. `tests/fixtures/tone_3s.wav`).

## Test

```powershell
backend/.venv/Scripts/python -m pytest -q
```
```powershell
cd infrastructure/cdk; npm test
```

## Deploy (needs your approval — creates billable resources)

```powershell
aws sso login
```
```powershell
backend/.venv/Scripts/python scripts/preflight.py --region ap-south-1 --allowed-regions ap-south-1
```
Pick a model/profile from `docs/REGION_MODEL_MATRIX.generated.md`, then:
```powershell
bash scripts/build_layer.sh; cd frontend; npm run build; cd ../infrastructure/cdk
```
```powershell
npx cdk diff -c bedrockModelId=<id> -c alarmEmail=<you@example.com>
```
```powershell
npx cdk deploy --all -c bedrockModelId=<id> -c alarmEmail=<you@example.com>
```
Then put the `UserPoolId` / `UserPoolClientId` outputs into `frontend/.env.local` (`VITE_AUTH_MODE=cognito`),
rebuild the frontend and redeploy the Edge stack.

## Live-AWS localhost mode (used for the demo video)

The localhost app, backed by the deployed DynamoDB table and S3 bucket, with real Amazon Transcribe (hi-IN) and a
real Bedrock call through Strands Agents:

```powershell
$env:AWS_PROFILE="andaaz"; $env:TABLE_NAME="<Data stack table>"; $env:MEDIA_BUCKET="<Data stack bucket>"
backend/.venv/Scripts/python scripts/live_aws_api.py
npm --prefix frontend run dev -- --mode live
```

How it works:
- The browser uploads straight to S3 using a presigned URL.
- The backend log panel (`/api/__devlog`) shows every AWS call as it happens.
- There is no Cognito; a fixed dev user is used. This mode is for local demos only.

If the account isn't allowed to invoke Bedrock yet, the refusal is logged and a labelled sample extraction is used instead (`tests/fixtures/sample_extraction_gajar.json`, tagged `LOCAL_FAKE`). Transcription, timestamps, validation and storage stay real.
