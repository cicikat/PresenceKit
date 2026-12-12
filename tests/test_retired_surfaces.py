"""Guard static retirement contracts without treating external API clients as dead code."""
from pathlib import Path
import json
import re

from admin.routers.settings_feature_flags import FLAGS
from core.tool_runtime.registry import build_registry

ROOT = Path(__file__).resolve().parents[1]


def test_builtin_catalogs_track_executable_tools_in_both_directions():
    """Catch stale catalog rows, missing adapters and accidental removal of live translations."""
    tools = {}
    build_registry(tools)
    assert tools
    assert all(callable(spec.get("invoke") or spec.get("func")) for spec in tools.values())
    annotations = json.loads((ROOT / "bundled/i18n/tools-en.json").read_text(encoding="utf-8"))
    assert annotations.keys() == tools.keys()
    ui = (ROOT / "admin/static/i18n.js").read_text(encoding="utf-8")
    names = set(re.findall(r"""['"]tools\.description\.(\w+)['"]\s*:""", ui))
    assert names == tools.keys()


def test_retired_features_stay_out_of_active_surfaces():
    """Block retired tools, settings and HTTP routes even if translations return with them."""
    from admin.admin_server import app

    tools = {}
    build_registry(tools)
    assert not ({"read_finance_records", "save_quote", "search_quotes", "read_quote", "write_quote_note"} & tools.keys())
    assert "finance_ingest" not in FLAGS
    retired = ("/finance", "/settings/finance", "/observability/finance",
               "/perception/visual", "/perception/visual-trace")
    paths = {route.path for route in app.routes}
    assert "/settings/feature-flags" in paths
    assert not {p for p in paths if any(p == root or p.startswith(root + "/") for root in retired)}
    active = (ROOT / "docs/known-issues.md").read_text(encoding="utf-8")
    assert not re.search(r"^#+ .*自动记账", active, re.MULTILINE)
