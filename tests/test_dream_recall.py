"""Real close, no summary service. Reject cross-owner and replaced transcripts."""
import asyncio
import json

import pytest

from core.dream import dream_log, dream_pipeline, dream_state
from tests.fixtures.public_assets import TEST_CHAR_ID as CID

UID = "station_owner"


async def close(monkeypatch, did, gift, **extra):
    dream_state.write_state(UID, dict(status="DREAM_ACTIVE", dream_mode="sandbox",
                                      dream_id=did, char_id=CID, frozen_world="车站", **extra))
    for i in range(12):
        assert dream_log.append_turn(UID, did, "user", f"第{i}次等车", char_id=CID)
        reply = "雨" * 320 + gift + "<scenario_control>未公开</scenario_control>" if i == 11 else "等"
        assert dream_log.append_turn(UID, did, "assistant", reply, char_id=CID)
    with monkeypatch.context() as m:
        m.setattr(dream_pipeline.asyncio, "create_task", lambda c: c.close())
        results = await asyncio.gather(*(dream_pipeline.force_exit_dream(UID) for _ in range(2)))
        assert sum(bool(r.get("closed_now")) for r in results) == 1


@pytest.mark.asyncio
async def test_scoped_recall(sandbox, monkeypatch):
    monkeypatch.setattr("core.config_loader.get_config", lambda: {"scheduler": {"owner_id": UID}})
    await close(monkeypatch, "station_one", "蓝色车票")
    await close(monkeypatch, "station_two", "钥匙")
    await close(monkeypatch, "station_hidden", "暗号", scenario_core={"name": "秘密"})
    from core.dream import exit_observability as obs
    assert obs.get_record("station_one", char_id=CID)["recall"]["mode"] == "sandbox"
    from core.dream.archive_reader import query
    def read(uid=UID, cid=CID, **kwargs):
        return query(uid, cid, **kwargs)
    assert len(read()["items"]) == 2
    assert read(time_filter="上一次")["items"][0]["started_at"] == read(keyword="钥匙")["items"][0]["started_at"]
    result = read(keyword="车票")
    assert "station_one" not in str(result) and "未公开" not in str(result)
    hit, = result["items"]
    assert hit["line"] == 24 and hit["truncated"] and "蓝色车票" in hit["text"]
    ref = hit["ref"]
    assert read(ref=ref, line=24)["items"][-2]["text"] == "第11次等车"
    assert not read(uid="other", ref=ref)["items"]
    assert not read(cid="other", ref=ref)["items"]
    path = sandbox.dreams_archive_dir(char_id=CID) / "dream_station_one.jsonl"
    original = path.read_bytes()
    row = json.loads(original.splitlines()[0])
    row["dream_id"] = "wrong"
    path.write_bytes(original + json.dumps(row).encode())
    assert not read(keyword="车票")["items"]
    path.write_bytes(original)
    assert not read(ref=ref)["items"]
    path.unlink()
    assert not read(ref=ref)["items"]


def test_scan_retention_limit(sandbox, monkeypatch):
    """Rank by speech time despite reverse file order and expire a page reference."""
    import time
    import tracemalloc
    from core.dream import archive_reader as reader
    folder = sandbox.dreams_archive_dir(char_id=CID)
    folder.mkdir(parents=True)
    records = []
    for i in reversed(range(200)):
        did = f"sample_{i}"
        rows = [dream_state.apply_dream_artifact_sentinel(dict(
            dream_id=did, ts=1710000000+i*100+j, role="assistant" if j%2 else "user",
            content="雨"*320+"车票" if j == 23 else "车站")) for j in range(24)]
        (folder / f"dream_{did}.jsonl").write_bytes(b"\n".join(json.dumps(r).encode() for r in rows))
        proof = reader.close_evidence(CID, did, "车站", "interrupted", False)
        records.append(dict(uid=UID, char_id=CID, dream_id=did, recall=proof))
    sandbox.dreams_exit_lifecycle_path(char_id=CID).write_bytes(json.dumps(records).encode())
    counts = {}
    tracemalloc.start()
    try:
        start = time.perf_counter()
        result = reader.query(UID, CID, keyword="车票", diagnostics=counts)
        print(counts, time.perf_counter()-start, tracemalloc.get_traced_memory())
    finally:
        tracemalloc.stop()
    assert result["more"] and len(result["items"]) == 3
    assert all(item["truncated"] for item in result["items"])
    assert result["items"][0]["started_at"] == 1710019900
    assert reader.query(UID, CID, keyword="车票", page=1)["items"][0]["started_at"] == 1710019600
    token = result["items"][0]["ref"]
    monkeypatch.setattr(reader.time, "time", lambda: int(token.split(".")[0]))
    assert reader.query(UID, CID, ref=token)["status"] == "expired"
