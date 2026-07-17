#!/usr/bin/env python3
"""Fetch a video transcript via the Supadata API.

Usage:
    python get_transcript.py <video_url> [--lang en] [--mode auto|native|generate] [--out transcript.txt]

Requires the SUPADATA_API_KEY environment variable.
Supports YouTube, TikTok, Instagram, X (Twitter), Facebook, and public file URLs.
Handles async jobs (HTTP 202) for long videos by polling until completion.

Exit codes: 0 success, 1 API/input error, 2 missing API key.
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = os.environ.get("SUPADATA_BASE_URL", "https://api.supadata.ai/v1") + "/transcript"
POLL_INTERVAL_S = 1.5
POLL_TIMEOUT_S = 600


def request(url: str, api_key: str):
    req = urllib.request.Request(url, headers={"x-api-key": api_key})
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read().decode())
        except Exception:
            body = {"error": str(e)}
        return e.code, body


def main():
    p = argparse.ArgumentParser()
    p.add_argument("video_url")
    p.add_argument("--lang", default=None, help="Preferred ISO 639-1 language code")
    p.add_argument("--mode", default="auto", choices=["auto", "native", "generate"])
    p.add_argument("--out", default=None, help="Write transcript text to this file")
    args = p.parse_args()

    api_key = os.environ.get("SUPADATA_API_KEY")
    if not api_key:
        print(
            "ERROR: SUPADATA_API_KEY is not set.\n"
            "Get a key at https://dash.supadata.ai/organizations/api-key and set it:\n"
            "  export SUPADATA_API_KEY=your_key",
            file=sys.stderr,
        )
        sys.exit(2)

    params = {"url": args.video_url, "text": "true", "mode": args.mode}
    if args.lang:
        params["lang"] = args.lang
    status, body = request(f"{BASE}?{urllib.parse.urlencode(params)}", api_key)

    # Async job for long videos: poll until done
    if status == 202 and "jobId" in body:
        job_url = f"{BASE}/{body['jobId']}"
        print(f"Long video - processing async (job {body['jobId']})...", file=sys.stderr)
        deadline = time.time() + POLL_TIMEOUT_S
        while time.time() < deadline:
            time.sleep(POLL_INTERVAL_S)
            status, body = request(job_url, api_key)
            job_status = body.get("status")
            if job_status == "completed":
                break
            if job_status == "failed":
                print(f"ERROR: transcription job failed: {body.get('error')}", file=sys.stderr)
                sys.exit(1)
        else:
            print("ERROR: timed out waiting for transcription job.", file=sys.stderr)
            sys.exit(1)

    if status == 206:
        print("ERROR: no transcript available for this video (206).", file=sys.stderr)
        sys.exit(1)
    if status not in (200, 202) or "content" not in body:
        hints = {
            401: "invalid API key",
            403: "video requires authentication or is restricted",
            404: "video not found or private",
            429: "rate limited - wait and retry",
        }
        hint = hints.get(status, "")
        print(f"ERROR: HTTP {status} {('- ' + hint) if hint else ''}\n{json.dumps(body, indent=2)}", file=sys.stderr)
        sys.exit(1)

    content = body["content"]
    if isinstance(content, list):  # timestamped chunks fallback
        content = " ".join(c.get("text", "") for c in content)
    if not content.strip():
        print("ERROR: transcription succeeded but no speech was detected.", file=sys.stderr)
        sys.exit(1)

    meta = f"[lang={body.get('lang')}] [availableLangs={','.join(body.get('availableLangs') or [])}] [chars={len(content)}]"
    print(meta, file=sys.stderr)

    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(content)
        print(f"Transcript written to {args.out}", file=sys.stderr)
    else:
        print(content)


if __name__ == "__main__":
    main()
