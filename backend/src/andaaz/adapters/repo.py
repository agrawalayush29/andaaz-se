"""DynamoDB single-table repository.

Key design (see docs/DATABASE.md):
  PK = USER#{sub}
  SK = JOB#{job_id} | RECIPE#{recipe_id} | QUOTA#{yyyy-mm-dd} | CONSENT#{iso_ts}

Ownership is structural: every operation takes the caller's `user_id` (from
verified JWT claims) and it is part of the key, so user A cannot address
user B's items even with a guessed id.
"""
from __future__ import annotations

import base64
import json
from datetime import UTC, datetime
from typing import Any

import boto3
from botocore.exceptions import ClientError

from ..domain.models import ConsentRecord, Job, Recipe, now
from ..domain.states import JobStatus, assert_transition, predecessors


class NotFound(LookupError):
    pass


class Conflict(RuntimeError):
    pass


class QuotaExceeded(RuntimeError):
    pass


def _pk(user_id: str) -> str:
    if not user_id or "#" in user_id:
        raise ValueError("invalid user id")
    return f"USER#{user_id}"


class Repository:
    def __init__(self, table_name: str, client: Any | None = None) -> None:
        self.table = (client or boto3.resource("dynamodb")).Table(table_name)

    # ------------------------------------------------------------------ jobs
    def create_job(self, job: Job) -> Job:
        try:
            self.table.put_item(
                Item={"PK": _pk(job.user_id), "SK": f"JOB#{job.job_id}", "type": "job",
                      "data": job.model_dump_json(), "status": job.status.value},
                ConditionExpression="attribute_not_exists(PK)",
            )
        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise Conflict("job exists") from e
            raise
        return job

    def get_job(self, user_id: str, job_id: str) -> Job:
        item = self.table.get_item(Key={"PK": _pk(user_id), "SK": f"JOB#{job_id}"}).get("Item")
        if not item:
            raise NotFound(job_id)
        return Job.model_validate_json(item["data"])

    def transition_job(self, user_id: str, job_id: str, target: JobStatus, **changes: Any) -> Job:
        """Conditional write: only succeeds if the stored status is a legal
        predecessor of `target`. Idempotent if already at `target`."""
        job = self.get_job(user_id, job_id)
        if job.status == target:
            return job
        assert_transition(job.status, target)
        updated = job.model_copy(update={"status": target, "updated_at": now(), **changes})
        allowed = predecessors(target)
        names = {f":s{i}": s.value for i, s in enumerate(allowed)}
        try:
            self.table.put_item(
                Item={"PK": _pk(user_id), "SK": f"JOB#{job_id}", "type": "job",
                      "data": updated.model_dump_json(), "status": target.value},
                ConditionExpression=f"#st IN ({', '.join(names)})",
                ExpressionAttributeNames={"#st": "status"},
                ExpressionAttributeValues=names,
            )
        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise Conflict(f"job {job_id} changed concurrently") from e
            raise
        return updated

    def add_job_image(self, job: Job, key: str) -> Job:
        updated = job.model_copy(update={"image_s3_keys": [*job.image_s3_keys, key], "updated_at": now()})
        try:
            self.table.put_item(
                Item={"PK": _pk(job.user_id), "SK": f"JOB#{job.job_id}", "type": "job",
                      "data": updated.model_dump_json(), "status": job.status.value,
                      "n_images": len(updated.image_s3_keys)},
                # status + image-count guard prevents lost updates from concurrent presigns
                ConditionExpression="#st = :pending AND (attribute_not_exists(n_images) OR n_images = :n)",
                ExpressionAttributeNames={"#st": "status"},
                ExpressionAttributeValues={":pending": JobStatus.UPLOAD_PENDING.value,
                                           ":n": len(job.image_s3_keys)},
            )
        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise Conflict("job changed concurrently") from e
            raise
        return updated

    # ---------------------------------------------------------------- quota
    def consume_daily_quota(self, user_id: str, limit: int) -> int:
        day = datetime.now(UTC).strftime("%Y-%m-%d")
        try:
            r = self.table.update_item(
                Key={"PK": _pk(user_id), "SK": f"QUOTA#{day}"},
                UpdateExpression="ADD jobs :one SET #ttl = if_not_exists(#ttl, :ttl)",
                ConditionExpression="attribute_not_exists(jobs) OR jobs < :limit",
                ExpressionAttributeNames={"#ttl": "ttl"},
                ExpressionAttributeValues={":one": 1, ":limit": limit,
                                           ":ttl": int(datetime.now(UTC).timestamp()) + 3 * 86400},
                ReturnValues="UPDATED_NEW",
            )
        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise QuotaExceeded(f"daily limit of {limit} recordings reached") from e
            raise
        return int(r["Attributes"]["jobs"])

    # -------------------------------------------------------------- consent
    def record_consent(self, c: ConsentRecord) -> None:
        self.table.put_item(Item={
            "PK": _pk(c.user_id), "SK": f"CONSENT#{c.accepted_at.isoformat()}",
            "type": "consent", "data": c.model_dump_json(),
        })

    # -------------------------------------------------------------- recipes
    def put_new_recipe(self, recipe: Recipe) -> Recipe:
        try:
            self.table.put_item(
                Item=self._recipe_item(recipe),
                ConditionExpression="attribute_not_exists(PK)",
            )
        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise Conflict("recipe exists") from e
            raise
        return recipe

    def get_recipe(self, user_id: str, recipe_id: str) -> Recipe:
        item = self.table.get_item(Key={"PK": _pk(user_id), "SK": f"RECIPE#{recipe_id}"}).get("Item")
        if not item:
            raise NotFound(recipe_id)
        return Recipe.model_validate_json(item["data"])

    def update_recipe(self, recipe: Recipe, expected_version: int) -> Recipe:
        """Optimistic concurrency: write only if stored version matches."""
        new = recipe.model_copy(update={"version": expected_version + 1, "updated_at": now()})
        try:
            self.table.put_item(
                Item=self._recipe_item(new),
                ConditionExpression="attribute_exists(PK) AND version = :v",
                ExpressionAttributeValues={":v": expected_version},
            )
        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise Conflict("recipe was modified; reload and retry") from e
            raise
        return new

    def delete_recipe(self, user_id: str, recipe_id: str) -> Recipe:
        recipe = self.get_recipe(user_id, recipe_id)
        self.table.delete_item(Key={"PK": _pk(user_id), "SK": f"RECIPE#{recipe_id}"})
        return recipe

    def list_recipes(self, user_id: str, limit: int = 20, cursor: str | None = None
                     ) -> tuple[list[dict[str, Any]], str | None]:
        kwargs: dict[str, Any] = {
            "KeyConditionExpression": "PK = :pk AND begins_with(SK, :sk)",
            "ExpressionAttributeValues": {":pk": _pk(user_id), ":sk": "RECIPE#"},
            "ProjectionExpression": "SK, title, updated_at, version, open_clarifications",
            "Limit": max(1, min(limit, 50)),
            "ScanIndexForward": False,
        }
        if cursor:
            start = self._decode_cursor(cursor)
            if start.get("PK") != _pk(user_id):  # cursor must belong to caller
                raise ValueError("invalid cursor")
            kwargs["ExclusiveStartKey"] = start
        r = self.table.query(**kwargs)
        items = [{"recipe_id": i["SK"].removeprefix("RECIPE#"), "title": i.get("title"),
                  "updated_at": i.get("updated_at"), "version": int(i.get("version", 1)),
                  "open_clarifications": int(i.get("open_clarifications", 0))}
                 for i in r.get("Items", [])]
        nxt = r.get("LastEvaluatedKey")
        return items, (base64.urlsafe_b64encode(json.dumps(nxt).encode()).decode() if nxt else None)

    @staticmethod
    def _decode_cursor(cursor: str) -> dict[str, Any]:
        try:
            data = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        except Exception as e:  # noqa: BLE001
            raise ValueError("invalid cursor") from e
        if not isinstance(data, dict) or set(data) != {"PK", "SK"}:
            raise ValueError("invalid cursor")
        return data

    @staticmethod
    def _recipe_item(r: Recipe) -> dict[str, Any]:
        return {
            "PK": _pk(r.user_id), "SK": f"RECIPE#{r.recipe_id}", "type": "recipe",
            "title": r.title, "updated_at": r.updated_at.isoformat(), "version": r.version,
            "open_clarifications": len(r.open_clarifications),
            "data": r.model_dump_json(),
        }
