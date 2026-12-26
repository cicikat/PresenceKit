"""Run from the repository root with python -m scripts.chat_image_backfill --help.

Inventory is read-only. Run again with --apply and indexing enabled to fill gaps.
Interrupt between requests or stop by disabling chat_index. Reruns skip completed rows.
"""
import argparse
import asyncio
import hashlib
import json
from collections import Counter

from core.chat_image_history import original, uploads
from core.chat_images import index_route
from core.character_document_library import search
from core.media_processor import MAX_IMAGE_SIZE, MediaIngestError, ingest_image_bytes


async def run(uid, char_id, *, apply=False, limit=100, offset=0, interval=1.0):
    if not 1 <= limit <= 1000 or offset < 0 or interval < 0.25:
        raise ValueError("limit 1..1000, offset >= 0, interval >= 0.25")
    signature = index_route()
    if apply and not signature:
        raise ValueError("Enable image_presets.chat_index before applying")
    counts = Counter()
    seen = set()
    for _, _, images in uploads(uid, char_id, limit=limit, offset=offset):
        counts["turns"] += 1
        for digest in images:
            if not digest:
                counts["unavailable"] += 1
                continue
            if digest in seen:
                counts["duplicate"] += 1
                continue
            seen.add(digest)
            if search(uid, char_id, source="upload_image", sha256=digest):
                counts["indexed"] += 1
                continue
            try:
                record = original(uid, char_id, digest)
                if record.size > MAX_IMAGE_SIZE:
                    counts["oversize"] += 1
                    continue
                if not apply:
                    counts["recoverable"] += 1
                    continue
                if signature != index_route():
                    counts["stopped"] += 1
                    return counts
                data = record.path.read_bytes()
                if hashlib.sha256(data).hexdigest() != digest:
                    counts["unavailable"] += 1
                    continue
                try:
                    await ingest_image_bytes([(data, record.filename)], uid=uid, char_id=char_id,
                                             reuse_original=True)
                    indexed = search(uid, char_id, source="upload_image", sha256=digest)
                    counts["created" if indexed else "failed"] += 1
                except MediaIngestError:
                    counts["failed"] += 1
                await asyncio.sleep(interval)
            except (OSError, ValueError):
                counts["unavailable"] += 1
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uid", required=True)
    parser.add_argument("--char-id", required=True)
    parser.add_argument("--limit", type=int, default=100, help="recent upload turns")
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--interval", type=float, default=1.0)
    parser.add_argument("--apply", action="store_true")
    counts = asyncio.run(run(**vars(parser.parse_args())))
    print(json.dumps(counts, sort_keys=True))
    return int(bool(counts["failed"] or counts["stopped"]))


if __name__ == "__main__":
    raise SystemExit(main())
