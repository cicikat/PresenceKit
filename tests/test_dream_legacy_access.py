"""Exercise legacy permissions through mounted routes and the model-facing reader."""
import json
import subprocess
import sys

from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.dream.archive_reader import query
from core.dream.dream_state import apply_dream_artifact_sentinel
from tests.test_dream_recall import UID, CID


def seed(paths, did, **fields):
    archive = paths.dreams_archive_dir(char_id=CID)
    summaries = paths.dreams_summaries_dir(char_id=CID)
    for folder in (archive, summaries):
        folder.mkdir(parents=True, exist_ok=True)
    rows = [apply_dream_artifact_sentinel(dict(dream_id=did, role=role, ts=1710000000+i,
                                              content=text, director="隐秘真相"))
            for i, (role, text) in enumerate([("user", "下次呢"),
                                              ("assistant", "灯下见<scenario_control>秘密</scenario_control>")])]
    path = archive / f"dream_{did}.jsonl"
    path.write_bytes(b"\n".join(json.dumps(row).encode() for row in rows))
    meta = {"uid": UID, "dream_id": did, "archive_ok": True, **fields}
    (summaries / f"dream_{did}.summary.json").write_bytes(json.dumps(meta).encode())
    return path


def client(monkeypatch):
    from admin.routers import dream
    from admin.character_dependencies import require_character_reader
    from tests.fixtures.runtime_capabilities import read_registered_character
    monkeypatch.setattr("admin.routers.dream_common._owner_uid", lambda: UID)
    app = FastAPI()
    app.include_router(dream.router)
    app.dependency_overrides[require_character_reader] = lambda: read_registered_character
    for route in dream.router.routes:
        for dependency in route.dependant.dependencies:
            if hasattr(dependency.call, "_required_scopes"):
                app.dependency_overrides[dependency.call] = lambda: True
    return TestClient(app)


def test_preview_confirm_revoke_and_replace(sandbox, monkeypatch):
    """A stale preview or an earlier reference must never restore access."""
    path = seed(sandbox, "old")
    seed(sandbox, "mirror", dream_mode="mirror")
    seed(sandbox, "another", char_id="other")
    seed(sandbox, "unknown", uid="")
    seed(sandbox, "fork", branch_from={"turn": 1})
    assert not query(UID, CID)["items"]
    url = "/dream/recall-access"
    args = {"char_id": CID, "dream_id": "old"}
    with client(monkeypatch) as api:
        inventory = api.get(url, params={"char_id": CID})
        assert inventory.status_code == 200, inventory.text
        assert inventory.json()["counts"] == {"pending": 1, "isolated": 4}
        assert api.post(url, json={**args, "enabled": True}).status_code == 422
        def preview():
            return api.get(url, params=args).json()
        def set_access(token, enabled):
            return api.post(url, json={**args, "preview": token, "enabled": enabled})
        token = preview()["preview"]
        assert set_access(token, True).is_success
        assert set_access(token, True).is_success
        item, = query(UID, CID, keyword="灯下见")["items"]
        assert item["world"] == "未知"
        # A new process retains the decision but cannot redeem in-process references.
        code = """
import sys
from pathlib import Path
from core.sandbox import get_paths
from core.dream.archive_reader import query
root, uid, cid, ref = sys.argv[1:]
get_paths()._base = get_paths()._project_root = Path(root)
assert len(query(uid, cid)["items"]) == 1
assert not query(uid, cid, ref=ref)["items"]
"""
        subprocess.run([sys.executable, "-B", "-c", code, str(sandbox._base), UID, CID, item["ref"]],
                       timeout=30, check=True)
        assert not query("other", CID)["items"]
        assert set_access(preview()["preview"], False).is_success
        assert not query(UID, CID, ref=item["ref"])["items"]
        assert set_access(token, True).status_code == 409
        assert set_access(preview()["preview"], True).is_success
        assert not query(UID, CID, ref=item["ref"])["items"]
        data = path.read_bytes()
        path.unlink()
        assert not query(UID, CID)["items"]
        path.write_bytes(data)
        assert not query(UID, CID)["items"]


def test_scenario_visible_only(sandbox, monkeypatch):
    """Scenario metadata and hidden control blocks are never searchable."""
    for mode in ("full_script", "strict_stage"):
        seed(sandbox, mode, char_id=CID, dream_mode="scenario", scenario_injection_mode=mode,
             private_truths=["私密真相"])
    assert not query(UID, CID, keyword="灯下见")["items"]
    with client(monkeypatch) as api:
        for did in ("full_script", "strict_stage"):
            scope = dict(char_id=CID, dream_id=did)
            url = "/dream/recall-access"
            preview = api.get(url, params=scope).json()
            assert preview["status"] == "pending"
            assert api.post(url, json=dict(scope, enabled=True, preview=preview["preview"])).is_success
    assert len(query(UID, CID, keyword="灯下见")["items"]) == 2
    for word in ("秘密", "隐秘真相", "私密真相"):
        assert not query(UID, CID, keyword=word)["items"]
