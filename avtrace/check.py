"""충돌·누락·인터페이스 불일치를 정한 규칙대로 찾아 trace_report.json에 담는다.

판정 규칙(학습자 결정, 2026-12-13):
- 누락: 자식 SRS가 하나도 없는 SYS. CON은 사용 목적이라 요구사항으로 세지 않는다
- 인터페이스 불일치: interfaces.yaml을 hardware.yaml의 센서 주기, 그리고 SRS 문장 속 숫자와 비교한다
- 충돌: 전체 SRS에서 두 문장이 같은 필드 이름을 쓰고 같은 단위로 서로 다른 숫자를 정하면 충돌
"""
import argparse
import json
import re
from itertools import combinations
from pathlib import Path

import yaml

from avspec.index import SPEC_PKG
from avspec.search import read_jsonl
from avtrace.build import links

NUM_UNIT = re.compile(r"(-?\d+(?:\.\d+)?)\s*(m/s\^2|mV|ms|Pa|deg|V|m)(?![A-Za-z_])")
DECLARED_UNIT = re.compile(r"([A-Za-z/^]+)\s*단위")
RANGE = re.compile(r"(-?\d+(?:\.\d+)?)\s*(\S+)\s*부터\s*(-?\d+(?:\.\d+)?)\s*\S+\s*까지")
PERIOD = re.compile(r"(\d+)\s*ms\s*(?:주기|마다)")


def words(text):
    return set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", text))


def mentioned_fields(text, iface):
    """문장에 나온 (메시지, 필드). 메시지 이름이 같이 나오면 그 메시지 필드만, 없으면 같은 이름의 필드 전부."""
    w = words(text)
    msgs = [m for m in iface["messages"] if m["message_id"] in w] or iface["messages"]
    return [(m, f) for m in msgs for f in m["fields"] if f["name"] in w]


def unrefined(reqs):
    parents = {r["parent"] for r in reqs if r["level"] == "srs"}
    return sorted(r["id"] for r in reqs if r["level"] == "sys" and r["id"] not in parents)


def interface_mismatches(srs, iface, hw):
    by_msg = {m["message_id"]: m for m in iface["messages"]}
    out = []
    for s in hw["sensors"]:
        m = by_msg[s["output_message"]]
        if s["period_ms"] != m["period_ms"]:
            out.append({"message_id": m["message_id"], "field": "period_ms", "source_a": "interfaces.yaml",
                        "source_b": "hardware.yaml", "detail": f"{m['period_ms']} ms vs {s['period_ms']} ms"})

    for r in srs:
        t = r["text"]
        for m in (by_msg[x] for x in sorted(words(t) & by_msg.keys())):
            if (p := PERIOD.search(t)) and int(p.group(1)) != m["period_ms"]:
                out.append({"message_id": m["message_id"], "field": "period_ms", "source_a": "interfaces.yaml",
                            "source_b": r["id"], "detail": f"{m['period_ms']} ms vs {p.group(1)} ms"})
        for m, f in mentioned_fields(t, iface):
            if f["unit"] == "enum":
                continue
            lo, hi = f["range"]
            if (d := DECLARED_UNIT.search(t)) and d.group(1) != f["unit"]:
                out.append({"message_id": m["message_id"], "field": f["name"], "source_a": "interfaces.yaml",
                            "source_b": r["id"], "detail": f"단위 {f['unit']} vs {d.group(1)}"})
            if rg := RANGE.search(t):
                a, b = float(rg.group(1)), float(rg.group(3))
                if (a, b) != (lo, hi):
                    out.append({"message_id": m["message_id"], "field": f["name"], "source_a": "interfaces.yaml",
                                "source_b": r["id"], "detail": f"범위 [{lo}, {hi}] vs [{rg.group(1)}, {rg.group(3)}]"})
                continue
            # 범위를 따로 적지 않은 문장은 그 필드 단위로 적힌 값이 인터페이스 범위 안에 있어야 한다
            bad = [v for v, u in NUM_UNIT.findall(t) if u == f["unit"] and not lo <= float(v) <= hi]
            if bad:
                out.append({"message_id": m["message_id"], "field": f["name"], "source_a": "interfaces.yaml",
                            "source_b": r["id"], "detail": f"범위 [{lo}, {hi}] 밖의 값 {bad}"})
    return out


def conflicts(srs, iface):
    fields = {f["name"]: f["unit"] for m in iface["messages"] for f in m["fields"]}
    # 요구사항마다 {필드: 그 필드 단위로 적힌 값 집합}
    vals = {}
    for r in srs:
        nums = NUM_UNIT.findall(r["text"])
        for name in words(r["text"]) & fields.keys():
            vs = {float(v) for v, u in nums if u == fields[name]}
            if vs:
                vals.setdefault(r["id"], {})[name] = vs
    out = []
    for a, b in combinations(sorted(vals), 2):
        for name in sorted(vals[a].keys() & vals[b].keys()):
            # 값이 하나라도 겹치면 같은 값을 다른 조건으로 쓴 것일 수 있어 충돌로 보지 않는다
            if not vals[a][name] & vals[b][name]:
                out.append({"req_a": a, "req_b": b, "parameter": name,
                            "value_a": sorted(vals[a][name]), "value_b": sorted(vals[b][name])})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", required=True)
    ap.add_argument("--arch", required=True)
    ap.add_argument("--output", required=True)
    a = ap.parse_args()

    reqs = read_jsonl(Path(a.spec) / "requirements.jsonl")
    srs = [r for r in reqs if r["level"] == "srs"]
    arch = json.loads((Path(a.arch) / "architecture.json").read_text(encoding="utf-8"))
    iface = yaml.safe_load((SPEC_PKG / "interfaces.yaml").read_text(encoding="utf-8"))
    hw = yaml.safe_load((SPEC_PKG / "hardware.yaml").read_text(encoding="utf-8"))

    linked = links(arch)
    uncovered = sorted(r["id"] for r in srs if r["id"] not in linked)
    unref, conf, mism = unrefined(reqs), conflicts(srs, iface), interface_mismatches(srs, iface, hw)
    report = {
        "summary": {"requirements": len(srs), "linked": len(srs) - len(uncovered), "uncovered": len(uncovered),
                    "unrefined": len(unref), "conflicts": len(conf), "interface_mismatches": len(mism)},
        "uncovered_requirements": uncovered,
        "unrefined_requirements": unref,
        "conflicts": conf,
        "interface_mismatches": mism,
    }
    out = Path(a.output)
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "trace_report.json", "w", encoding="utf-8", newline="\n") as f:
        json.dump(report, f, ensure_ascii=False, indent=1, sort_keys=True)
    print(" ".join(f"{k}={v}" for k, v in report["summary"].items()))


if __name__ == "__main__":
    main()
