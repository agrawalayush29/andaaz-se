# DynamoDB design

Single table, on-demand, PITR on, TTL attribute `ttl`.

| Entity | PK | SK | Notes |
|---|---|---|---|
| Job | `USER#{sub}` | `JOB#{job_id}` | `status` attribute mirrored for conditional writes; `n_images` guards concurrent image presigns |
| Recipe | `USER#{sub}` | `RECIPE#{recipe_id}` | full recipe JSON in `data`; `title`, `updated_at`, `version`, `open_clarifications` projected for the library |
| Quota | `USER#{sub}` | `QUOTA#{yyyy-mm-dd}` | atomic `ADD jobs 1` with `jobs < limit`; expires via TTL after 3 days |
| Consent | `USER#{sub}` | `CONSENT#{iso_ts}` | append-only |

`sub` always comes from the verified Cognito JWT, so every key is owner-scoped by construction — there is no
code path that reads another user's partition. Pagination cursors are base64 `LastEvaluatedKey` and are
rejected unless their `PK` equals the caller's.

## Access patterns
1. Get/transition one job — `GetItem` + `PutItem` with `status IN (legal predecessors)`.
2. Get/update one recipe — `GetItem` + `PutItem` with `version = :expected` (optimistic lock → HTTP 409).
3. List my recipes, newest id first — `Query PK = USER#sub AND begins_with(SK, "RECIPE#")`, projected.
4. Daily quota — `UpdateItem` conditional counter.

No GSI is needed for P0. Transcripts live in S3 (`users/{sub}/jobs/{job_id}/transcript.json`), not DynamoDB.
