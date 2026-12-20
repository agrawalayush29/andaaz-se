"""Region / model / language preflight (READ-ONLY AWS calls, no resources created).

Checks, for the target Region:
  * caller identity (account id only; credentials are never printed)
  * Bedrock foundation models + inference profiles you can use, text+image input
  * destination Regions of each inference profile (data-residency gate)
  * Amazon Transcribe reachability for hi-IN batch

    backend/.venv/Scripts/python scripts/preflight.py --region ap-south-1 --allowed-regions ap-south-1
Writes docs/REGION_MODEL_MATRIX.generated.md. Exit code 2 = blocker found.
"""
from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

import boto3
from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError

OUT = Path(__file__).resolve().parents[1] / "docs" / "REGION_MODEL_MATRIX.generated.md"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--region", default="ap-south-1")
    ap.add_argument("--allowed-regions", default="ap-south-1",
                    help="comma list of Regions data may be processed in")
    a = ap.parse_args()
    allowed = {r.strip() for r in a.allowed_regions.split(",") if r.strip()}
    lines = [f"# Region / model matrix ({a.region})", "", f"Generated {datetime.now(UTC):%Y-%m-%d %H:%M} UTC. "
             f"Approved data Regions: {', '.join(sorted(allowed))}", ""]
    blockers: list[str] = []
    try:
        acct = boto3.client("sts", region_name=a.region).get_caller_identity()["Account"]
        lines.append(f"Account: `{acct}`\n")
    except (NoCredentialsError, ClientError, BotoCoreError) as e:
        print(f"BLOCKER: no valid AWS credentials ({type(e).__name__}). Run `aws sso login` or configure a profile.")
        return 2

    br = boto3.client("bedrock", region_name=a.region)
    try:
        models = br.list_foundation_models(byOutputModality="TEXT")["modelSummaries"]
    except ClientError as e:
        blockers.append(f"Bedrock not available/authorised in {a.region}: {e.response['Error']['Code']}")
        models = []
    lines += ["## In-Region foundation models (ON_DEMAND, text out)", "", "| model id | inputs | streaming |", "|---|---|---|"]
    in_region = [m for m in models if "ON_DEMAND" in m.get("inferenceTypesSupported", [])]
    for m in sorted(in_region, key=lambda m: m["modelId"]):
        lines.append(f"| `{m['modelId']}` | {', '.join(m.get('inputModalities', []))} | {m.get('responseStreamingSupported')} |")

    lines += ["", "## Inference profiles", "", "| profile id | destination Regions | within approved? |", "|---|---|---|"]
    try:
        profiles = br.list_inference_profiles(typeEquals="SYSTEM_DEFINED")["inferenceProfileSummaries"]
    except ClientError:
        profiles = []
    for p in sorted(profiles, key=lambda p: p["inferenceProfileId"]):
        regions = sorted({m["modelArn"].split(":")[3] for m in p.get("models", [])})
        ok = set(regions) <= allowed
        lines.append(f"| `{p['inferenceProfileId']}` | {', '.join(regions)} | {'yes' if ok else '**no**'} |")
    usable = len(in_region) + sum(1 for p in profiles
                                  if {m['modelArn'].split(':')[3] for m in p.get('models', [])} <= allowed)
    if not usable:
        blockers.append("No Bedrock model/profile usable within the approved Regions.")
    lines.append("\nModel *access* (agreement/entitlement) must still be confirmed with a test invocation.")

    try:
        boto3.client("transcribe", region_name=a.region).list_transcription_jobs(MaxResults=1)
        lines += ["", f"## Transcribe\n\nReachable in {a.region}. hi-IN batch support: confirm against the "
                  "supported-languages page and the Hinglish test corpus (WER is measured, not assumed)."]
    except ClientError as e:
        blockers.append(f"Transcribe not reachable in {a.region}: {e.response['Error']['Code']}")

    if blockers:
        lines += ["", "## BLOCKERS", *[f"- {b}" for b in blockers]]
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {OUT}")
    for b in blockers:
        print("BLOCKER:", b)
    return 2 if blockers else 0


if __name__ == "__main__":
    sys.exit(main())
