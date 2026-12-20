# Team & Contributions — Andaaz Se

## Ayush Agrawal — Team Lead · Architecture, AI & AWS
- **Concept and innovation:** defined the core idea of *preserving uncertainty instead of inventing precision*.
  Designed the deterministic validation layer:
  - vague phrases (*thoda sa, ek mutthi, andaaz se*) are never turned into numbers;
  - any amount not actually said in the cited transcript segment is dropped;
  - every unclear amount becomes a question for the cook.
- **AI pipeline:** built the **Strands Agents** extraction agent on **Amazon Bedrock**. It uses a structured output
  schema, has no tools, treats the transcript as untrusted data, and runs through the India-only inference profile
  so recordings stay in India.
- **Speech pipeline:** integrated **Amazon Transcribe** (hi-IN) and the parsing of timestamped segments. Built
  evidence tracing, so every ingredient and step links back to the moment it was said.
- **AWS architecture and infrastructure:** designed and wrote the **AWS CDK** stacks (Data, Identity, Backend, Edge):
  - **Step Functions** workflow with bounded polling and failure handling;
  - **Lambda** functions and **API Gateway** with a **Cognito** JWT authorizer;
  - **S3** presigned uploads and **DynamoDB** storage;
  - **CloudWatch** and **X-Ray** monitoring, with least-privilege IAM throughout.
- **Deployment and live demo:** deployed to ap-south-1 (Mumbai), built the live-AWS localhost mode (real S3,
  Transcribe and DynamoDB, with a live backend log), and produced the demo video.
- **Project leadership:** reviewed and improved the original spec, set priorities and architecture decisions, and
  owned the submission and writeup.

## Shourya Pachouri — Frontend & UX
- Built the React + TypeScript (Vite) interface: capture and upload with consent, the job status page, and the
  recipe page with evidence ▶ playback.
- Built cooking mode (step-by-step view, timer, checklist), the script toggle (मूल / Hinglish / English) and the
  recipe library with search.
- Built the clarification-question flow, which shows "you confirmed" answers while keeping the cook's original words.

## Ayush Gupta — Data, Security & Testing
- Implemented the DynamoDB single-table repository: per-user key isolation, conditional writes and optimistic
  versioning.
- Wrote the backend test suite (pytest + moto). It covers cross-user access, spoofed file types, prompt injection in
  transcripts, and invented quantities and timestamps.
- Wrote the CDK assertion tests, which check for no IAM wildcards, that Bedrock is limited to the Mumbai and
  Hyderabad Regions, and that Step Functions doesn't log user data.

## Someah Varshney — Language, Research & Content
- Curated the Hindi/Hinglish vague-quantity lexicon used by the validator. It covers Roman and Devanagari spellings,
  number words like *aadha, dedh, dhai*, and ambiguous units like katori and glass.
- Researched family cooking expressions and built the test fixtures and sample recordings (Dal Tadka, Gajar ka
  Halwa).
- Wrote documentation (README, database design notes) and helped script the demo.

## Tools
Built with **Claude Code** (AI coding assistant), as disclosed in [WRITEUP.md](WRITEUP.md).
