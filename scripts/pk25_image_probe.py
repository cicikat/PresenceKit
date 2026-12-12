"""One isolated S7 cell. Dry-run by default. No production preset or role data."""
from __future__ import annotations

import argparse
import asyncio
from getpass import getpass
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
from urllib.parse import urlsplit

import httpx


async def run(args, secret=""):
    from core.image_protocol import engine, routes
    from core.image_protocol.errors import GenerationError
    from core.image_protocol.request import Request
    from core.sandbox import init_paths
    from core.tools import chat_artifacts

    preset = dict(name="probe", provider_kind="auto", model=args.model,
                  base_url=args.base_url, api_key=secret)
    row = {"instance": args.instance, "route": args.route, "model": args.model}
    if not args.live:
        return {**row, "status": "not_run", "planned": routes.hints(preset)}
    calls = []

    async def count(request):
        if request.method == "POST":
            if len(calls) >= args.max_submissions:
                raise GenerationError("unsupported_protocol", "达到本格请求上限")
            calls.append(1)

    def client(_, timeout):
        return httpx.AsyncClient(timeout=timeout, trust_env=False, event_hooks={"request": [count]})

    started = time.monotonic()
    with TemporaryDirectory(prefix="pk25-") as tmp:
        init_paths("test", test_session_id="probe", project_root=Path(tmp))
        chat_artifacts.begin_turn_collection()
        try:
            request = Request(preset, "A small blue circle on a white background.", None, None, None)
            batch = await engine.generate(request, args.instance, client, 120)
            cards = chat_artifacts.store_generated_images(batch.images, user_id="probe", char_id=args.instance)
            for card, (image, _) in zip(cards, batch.images):
                record = chat_artifacts.get_artifact_record(card["id"], uid="probe", char_id=args.instance)
                if chat_artifacts.artifact_file_path(record).read_bytes() != image:
                    raise GenerationError("storage")
            row.update(status="ok", protocol=batch.protocol, fallback=batch.fallback,
                       verified_files=len(cards), stored="temporary")
        except GenerationError as error:
            row.update(status=error.error_category, message=str(error), protocol=error.protocol,
                       fallback=error.fallback, verified_files=0)
        except Exception:
            row.update(status="local_failure", verified_files=0)
    return {**row, "duration_ms": int(1000 * (time.monotonic() - started)), "submissions": len(calls)}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--instance", required=True, choices=["a", "b"])
    p.add_argument("--route", required=True, choices=["circlecat", "direct"])
    p.add_argument("--base-url", required=True)
    p.add_argument("--model", required=True)
    p.add_argument("--live", action="store_true")
    p.add_argument("--max-submissions", type=int, choices=[1, 2], default=1)
    args = p.parse_args()
    url = urlsplit(args.base_url)
    if (url.scheme != "https" or not url.hostname or url.username is not None or url.password is not None
            or url.query or url.fragment):
        p.error("Use an HTTPS API root without credentials, query or fragment.")
    key = ""
    if args.live:
        if not sys.stdin.isatty():
            p.error("A local interactive terminal is required for a live call.")
        key = getpass("API key for this cell only: ").strip()
        if not key:
            p.error("No key supplied; no request submitted.")
    row = asyncio.run(run(args, key))
    print(json.dumps(row, ensure_ascii=False))
    return int(row["status"] not in ("ok", "not_run"))


if __name__ == "__main__":
    raise SystemExit(main())
