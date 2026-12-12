"""Aggregate owner timing logs from stdin. Output contains no raw log lines."""
import json
import math
import sys

MARK = "[owner_chat/baseline] "


def summarize(lines):
    groups = {}
    for line in lines:
        if MARK not in line:
            continue
        try:
            row = json.loads(line.partition(MARK)[2])
        except ValueError:
            continue
        if not isinstance(row, dict) or row.get("channel") not in ("mobile", "desktop", "qq", "other"):
            continue
        status = "ok" if row.get("stage") == "complete" else "failed"
        groups.setdefault(f"{row['channel']}/{status}", []).append(row)
    report = {}
    for key, rows in groups.items():
        def total(field):
            return sum(r[field] for r in rows if type(r.get(field)) is int)
        paired = total("paired_input")
        data = dict(turns=len(rows), attempts=total("attempts"), measured=total("measured"),
                    known_input_tokens=total("input_tokens") if total("measured") else None,
                    paired_input=paired, cache_ratio=total("cached") / paired if paired else None)
        for field in ("wait_ms", "probe_ms", "ctx_ms", "prompt_ms", "first_push_ms",
                      "attempt_ms", "total_ms", "input_tokens"):
            vals = sorted(r[field] for r in rows if type(r.get(field)) is int
                          and (field != "input_tokens" or r.get("attempts") == r.get("measured")))
            if vals:
                data[field] = dict(n=len(vals), p50=vals[math.ceil(len(vals)*.5)-1],
                                   p95=vals[math.ceil(len(vals)*.95)-1])
        report[key] = data
    return report


if __name__ == "__main__":
    print(json.dumps(summarize(sys.stdin), indent=2, sort_keys=True))
