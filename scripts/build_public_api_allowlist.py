"""Generate the Nginx map that guards the public PresenceKit entry.

Default mode is ``deny-list`` (single-owner deployment): the map defaults to
allow (``default 1;``) and only a tiny hard-coded blacklist stays blocked —
the backend token + rate-limit layer is the real gate, so new routes work
with zero list maintenance.  ``--mode legacy-allowlist`` reproduces the old
default-deny map generated from actual route scopes for strict deployments.

Run from the installation root with its venv. This only writes the requested
map; operators still validate nginx and reload it explicitly.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

PRIVATE_PREFIXES = ("/admin", "/observability", "/logs", "/system")
RUNTIME_AUTH_PATHS = {"/auth/whoami", "/ws/desktop", "/ws/device"}

# Deny-list mode: only these URI patterns stay blocked at the gateway.
# secrets-book opens a local file on the host desktop, so it must never be
# reachable through the public reverse proxy; the OpenAPI/Swagger surfaces
# only feed scanners. Everything else is guarded by backend auth.
DENY_URI_PATTERNS: tuple[str, ...] = (
    r"^/system/secrets-book$",
    r"^/system/secrets-book/open$",
    r"^/openapi\.json$",
    r"^/docs(?:/.*)?$",
    r"^/redoc(?:/.*)?$",
)
_DENY_METHODS = r"(?:GET|POST|PUT|PATCH|DELETE|OPTIONS|HEAD)"


def deny_list_denied(path: str) -> bool:
    """True when *path* is on the tiny gateway blacklist (deny-list mode)."""
    return any(re.match(pattern, path) for pattern in DENY_URI_PATTERNS)


def deny_list_map() -> str:
    lines = [
        "# Generated in deny-list mode: default allow; backend token auth is the gate.",
        'map "$request_method:$uri" $presencekit_public_allowed {',
        "    default 1;",
    ]
    for pattern in DENY_URI_PATTERNS:
        key = f"~^{_DENY_METHODS}:{pattern.removeprefix('^')}"
        lines.append(f"    {json.dumps(key)} 0;")
    return "\n".join([*lines, "}", ""])


def _scopes(dependant) -> list[str]:
    output = list(getattr(dependant.call, "_required_scopes", ()))
    for child in dependant.dependencies:
        output.extend(_scopes(child))
    return output


def route_rules(app) -> list[tuple[str, str, bool]]:
    """Preserve backend route order, including explicit private-route denials.

    A broad client parameter route must never expose a preceding private route.
    /settings itself is not private: some of its reads are client contracts.
    """
    rules = []
    seen = set()
    options = set()
    for route in app.routes:
        dependant = getattr(route, "dependant", None)
        if dependant is None:
            continue
        required = _scopes(dependant)
        path = route.path
        private = ("admin" in required or path == "/"
                   or any(path == p or path.startswith(p + "/") for p in PRIVATE_PREFIXES))
        allowed = not private and bool(required or path in RUNTIME_AUTH_PATHS)
        pattern = re.sub(r"\(\?P<[^>]+>", "(?:", route.path_regex.pattern)
        methods = getattr(route, "methods", None) or {"GET"}
        for method in sorted(methods):
            key = method, pattern
            if key not in seen:
                rules.append((method, pattern, allowed))
                seen.add(key)
        if allowed:
            options.add(pattern)
    for pattern in sorted(options):
        if ("OPTIONS", pattern) not in seen:
            rules.append(("OPTIONS", pattern, True))
    return rules


def nginx_map(app=None, *, mode: str = "deny-list") -> str:
    if mode == "deny-list":
        return deny_list_map()
    if mode == "legacy-allowlist":
        if app is None:
            raise ValueError("legacy-allowlist mode requires the FastAPI app")
        lines = ['# Generated from route scopes; regenerate after backend upgrades.',
                 'map "$request_method:$uri" $presencekit_public_allowed {', '    default 0;']
        for method, pattern, allowed in route_rules(app):
            key = f"~^{method}:{pattern.removeprefix('^')}"
            lines.append(f"    {json.dumps(key)} {int(allowed)};")
        return "\n".join([*lines, "}", ""])
    raise ValueError(f"unknown mode: {mode!r}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--mode", choices=("deny-list", "legacy-allowlist"), default="deny-list",
        help="deny-list (default): default allow + tiny blacklist; "
             "legacy-allowlist: old default-deny map from route scopes",
    )
    args = parser.parse_args()
    if args.mode == "deny-list":
        args.output.write_bytes(deny_list_map().encode("utf-8"))
        print(f"Generated deny-list map ({len(DENY_URI_PATTERNS)} blocked URI patterns); "
              "default allow remains enabled.")
    else:
        from admin.admin_server import app
        args.output.write_bytes(nginx_map(app, mode="legacy-allowlist").encode("utf-8"))
        print(f"Generated {len(route_rules(app))} method/path rules; default deny remains enabled.")


if __name__ == "__main__":
    main()
