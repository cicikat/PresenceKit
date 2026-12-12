"""Import the bundled retro Noto Blob stickers into an explicit installation."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path
import sys

_SOURCE = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", required=True, type=Path, help="target installation root")
    parser.add_argument("--pack", help="put images in this role pack instead of the shared pool")
    parser.add_argument("--char-id", default="default", help="character used for the small-model route")
    parser.add_argument("--apply", action="store_true", help="actually write; default only checks the plan")
    parser.add_argument("--model-labels", action="store_true",
                        help="explicitly send each new public image to configured role_helper")
    args = parser.parse_args()
    root = args.project_root.expanduser().resolve()
    if not root.is_dir():
        parser.error("project root must be an existing directory")
    if args.model_labels and args.apply:
        config = root / "config.yaml"
        if not config.is_file():
            parser.error("model labels require config.yaml in the target installation")
        os.environ["PRESENCEKIT_CONFIG_PATH"] = str(config)
        os.chdir(root)
    sys.path.insert(0, str(_SOURCE))
    from core.sandbox import init_paths
    from core.sticker_pack_import import import_retro_blob_pack

    init_paths(mode="production", project_root=root)
    try:
        report = asyncio.run(import_retro_blob_pack(
            pack=args.pack, char_id=args.char_id, apply=args.apply, model_labels=args.model_labels,
        ))
    except (TimeoutError, asyncio.TimeoutError):
        parser.exit(1, "Sticker labeling timed out; no new image or label was written.\n")
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Sticker import stopped ({type(exc).__name__}). "
                    "Check the bundle, selected pool, and optional role_helper configuration.\n")
    print(json.dumps(report, ensure_ascii=True, sort_keys=True))


if __name__ == "__main__":
    main()
