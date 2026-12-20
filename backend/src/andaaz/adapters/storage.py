"""Private S3 media storage: server-generated keys, short-lived presigned
PUTs with signed content-type, and magic-byte validation after upload."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import boto3
from botocore.config import Config

AUDIO_TYPES: dict[str, str] = {
    "webm": "audio/webm", "m4a": "audio/mp4", "mp3": "audio/mpeg",
    "wav": "audio/wav", "ogg": "audio/ogg",
}
IMAGE_TYPES: dict[str, str] = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}


class InvalidMedia(ValueError):
    pass


def sniff(ext: str, head: bytes) -> bool:
    """Check file signature matches the declared extension."""
    checks = {
        "webm": head[:4] == b"\x1a\x45\xdf\xa3",
        "ogg": head[:4] == b"OggS",
        "wav": head[:4] == b"RIFF" and head[8:12] == b"WAVE",
        "mp3": head[:3] == b"ID3" or (len(head) > 1 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0),
        "m4a": head[4:8] == b"ftyp",
        "jpg": head[:3] == b"\xff\xd8\xff",
        "png": head[:8] == b"\x89PNG\r\n\x1a\n",
        "webp": head[:4] == b"RIFF" and head[8:12] == b"WEBP",
    }
    return checks.get(ext, False)


def audio_key(user_id: str, job_id: str, ext: str) -> str:
    return f"users/{user_id}/jobs/{job_id}/audio.{ext}"


def image_key(user_id: str, job_id: str, index: int, ext: str) -> str:
    return f"users/{user_id}/jobs/{job_id}/images/{index}.{ext}"


def transcript_key(user_id: str, job_id: str) -> str:
    return f"users/{user_id}/jobs/{job_id}/transcript/"


@dataclass
class PresignedUpload:
    url: str
    key: str
    content_type: str
    expires_in: int


class MediaStore:
    def __init__(self, bucket: str, client: Any | None = None) -> None:
        self.bucket = bucket
        self.s3 = client or boto3.client("s3", config=Config(signature_version="s3v4"))

    def presign_put(self, key: str, content_type: str, ttl: int) -> PresignedUpload:
        url = self.s3.generate_presigned_url(
            "put_object",
            Params={"Bucket": self.bucket, "Key": key, "ContentType": content_type},
            ExpiresIn=ttl,
        )
        return PresignedUpload(url=url, key=key, content_type=content_type, expires_in=ttl)

    def presign_get(self, key: str, ttl: int = 300) -> str:
        return self.s3.generate_presigned_url(
            "get_object", Params={"Bucket": self.bucket, "Key": key}, ExpiresIn=ttl
        )

    def validate_upload(self, key: str, ext: str, max_bytes: int, expected_type: str) -> int:
        try:
            head = self.s3.head_object(Bucket=self.bucket, Key=key)
        except self.s3.exceptions.ClientError as e:
            raise InvalidMedia("upload not found") from e
        size = int(head["ContentLength"])
        if size <= 0 or size > max_bytes:
            raise InvalidMedia(f"size {size} outside limits")
        if head.get("ContentType") != expected_type:
            raise InvalidMedia("content type mismatch")
        first = self.s3.get_object(Bucket=self.bucket, Key=key, Range="bytes=0-31")["Body"].read()
        if not sniff(ext, first):
            raise InvalidMedia("file signature does not match type")
        return size

    def get_json_bytes(self, key: str) -> bytes:
        return self.s3.get_object(Bucket=self.bucket, Key=key)["Body"].read()

    def put_json(self, key: str, body: str) -> None:
        self.s3.put_object(Bucket=self.bucket, Key=key, Body=body.encode(),
                           ContentType="application/json")

    def delete_prefix(self, prefix: str) -> int:
        n = 0
        for page in self.s3.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=prefix):
            objs = [{"Key": o["Key"]} for o in page.get("Contents", [])]
            if objs:
                self.s3.delete_objects(Bucket=self.bucket, Delete={"Objects": objs, "Quiet": True})
                n += len(objs)
        return n
