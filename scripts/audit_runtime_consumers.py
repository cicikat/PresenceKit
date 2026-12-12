"""Inventory tracked runtime consumers across three Git snapshots. Never reads private config."""
from __future__ import annotations

import argparse
import ast
import collections
import json
from pathlib import Path
import re
import subprocess

SOURCES = {
    "backend": ("core/", "admin/", "channels/", "main.py"),
    "desktop": ("src/", "src-tauri/src/"),
    "mobile": ("lib/", "android/app/src/main/"),
}
SUFFIXES = (".py", ".js", ".ts", ".tsx", ".rs", ".kt", ".dart", ".html")


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args])


def source_files(root, revision, prefixes):
    listing = git(root, "ls-tree", "-rz", revision, "--", *prefixes)
    files = {}
    for entry in listing.split(b"\0"):
        if not entry:
            continue
        meta, path = entry.decode().split("\t", 1)
        if path.endswith(SUFFIXES) and not re.search(r"/(__tests__|vendor)/|\.(test|spec)\.", path):
            files[path] = meta.split()[-1]
    rows = subprocess.run(["git", "-C", str(root), "cat-file", "--batch"],
                          input="".join(f"{sha}\n" for sha in files.values()).encode(),
                          stdout=subprocess.PIPE, check=True).stdout
    pos = 0
    for path in files:
        end = rows.index(b"\n", pos)
        size = int(rows[pos:end].split()[-1])
        yield path, rows[end + 1:end + 1 + size].decode("utf-8", errors="replace")
        pos = end + size + 2


def inventory(roots, ref):
    refs = {key: git(root, "rev-parse", "--verify", ref + "^{commit}").decode().strip()
            for key, root in roots.items()}
    words = collections.defaultdict(set)
    clients = collections.defaultdict(set)
    routes, flags, data, counts = {}, {}, {}, collections.Counter()
    for key, root in roots.items():
        for path, source in source_files(root, refs[key], SOURCES[key]):
            counts[key] += 1
            label = f"{key}/{path}"
            if key != "backend" or path.startswith("admin/static/"):
                for match in re.finditer(r"""['"\x60](/[a-zA-Z][\w/-]*)""", source):
                    clients[match[1].rstrip("/")].add(label)
            if key != "backend" or not path.endswith(".py"):
                continue
            for word in set(re.findall(r"\b[a-zA-Z_]\w*\b", source)):
                words[word].add(path)
            if path == "admin/routers/settings_feature_flags.py":
                for node in ast.parse(source).body:
                    if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) == "FLAGS":
                        flags = ast.literal_eval(node.value)
            elif path == "core/data_registry.py":
                data = dict(re.findall(r"""['"](\w+)['"]:\s*PathMeta\(['"](\w+)""", source))
            elif path.startswith("admin/"):
                for method, route in re.findall(
                    r"""@\w+\.(get|post|put|patch|delete|websocket)\(\s*['"](/[^'"]*)""", source
                ):
                    prefix = route.partition("{")[0].rstrip("/")
                    routes[f"{method.upper()} {route} [{path}]"] = prefix
    if not all((flags, data, routes, clients)) or len(counts) != len(roots):
        raise ValueError("Incomplete inventory; check revisions, roots and declaration formats")
    return {
        "commits": refs, "files": counts,
        "routes": {route: sorted(clients.get(prefix, ())) for route, prefix in routes.items()},
        "client_literals": {k: sorted(v) for k, v in clients.items()},
        "flags": {k: {"section": v[0], "references": sorted(set.intersection(
            *(words[part] for part in v[0].split("."))) - {
            "admin/routers/settings_feature_flags.py", "core/feature_flag_scope.py"})}
                  for k, v in flags.items()},
        "paths": {k: {"durability": v, "references": sorted(words[k] - {
            "core/data_paths.py", "core/data_registry.py"})} for k, v in data.items()},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--desktop", type=Path, required=True)
    parser.add_argument("--mobile", type=Path, required=True)
    parser.add_argument("--ref", default="origin/main")
    args = parser.parse_args()
    roots = {"backend": Path(__file__).resolve().parents[1],
             "desktop": args.desktop, "mobile": args.mobile}
    # Literal matches include comments and omit dynamic dispatch / router prefixes.
    # Report candidates only. Never delete or fail CI on the absence of a match.
    print(json.dumps(inventory(roots, args.ref), ensure_ascii=True, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
