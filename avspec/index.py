"""requirements.jsonl과 spec_pkg의 yaml 2개로 검색 청크 91개(chunks.jsonl)를 만든다."""
import argparse
import json
from pathlib import Path

import yaml

SPEC_PKG = Path("spec_pkg")  # 명령어 인자에 없는 yaml은 받은 자료 폴더에서 직접 읽는다(출력 규격 요구사항 2)


def req_chunks(spec_out):
    """요구사항 한 건당 청크 하나. 문장 앞에 ID·종류·비행 단계를 붙인다."""
    chunks = []
    for line in (spec_out / "requirements.jsonl").read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        # ID·type·phase를 문장에 넣어 "SRS-014", "safety", "BOOST" 같은 낱말로 물어도 걸리게 한다
        head = " ".join(v for v in (r["id"], r["type"], r["phase"]) if v)
        chunks.append({"kind": r["level"], "ref_id": r["id"], "text": f'{head} {r["text"]}'})
    return chunks


def msg_chunks(iface):
    """메시지 한 건당 청크 하나. 필드 이름·단위·범위와 주기·생산자·소비자를 문장으로 푼다."""
    chunks = []
    for m in iface["messages"]:
        fields = " ".join(f'{f["name"]} {f["unit"]} {f["range"]}' for f in m.get("fields", []))
        text = (f'{m["message_id"]} {m.get("description", "")} 생산자 {m["producer"]} '
                f'소비자 {" ".join(m["consumers"])} 주기 {m["period_ms"]} ms 필드 {fields}')
        chunks.append({"kind": "msg", "ref_id": m["message_id"], "text": text})
    return chunks


def hw_chunks(hw):
    """센서 한 건당, 프로세서 하나당 청크 하나."""
    chunks = [{"kind": "sensor", "ref_id": s["sensor_id"],
               "text": f'{s["sensor_id"]} {s["description"]} 주기 {s["period_ms"]} ms 출력 {s["output_message"]}'}
              for s in hw["sensors"]]
    p = hw["processor"]
    chunks.append({"kind": "cpu", "ref_id": p["processor_id"],
                   "text": f'{p["processor_id"]} {p["description"]} 프레임 {p["frame_ms"]} ms'})
    return chunks


def build(spec_out):
    iface = yaml.safe_load((SPEC_PKG / "interfaces.yaml").read_text(encoding="utf-8"))
    hw = yaml.safe_load((SPEC_PKG / "hardware.yaml").read_text(encoding="utf-8"))
    chunks = req_chunks(spec_out) + msg_chunks(iface) + hw_chunks(hw)
    # chunk_id는 순번 대신 kind:ref_id로 둔다 — 명세 행 순서가 바뀌어도 같은 대상은 같은 ID를 받는다
    return [{"chunk_id": f'{c["kind"]}:{c["ref_id"]}', **c} for c in chunks]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True, type=Path)
    ap.add_argument("--output", required=True, type=Path)
    a = ap.parse_args()

    chunks = build(a.input)
    a.output.mkdir(parents=True, exist_ok=True)
    # 줄바꿈 \n 고정·키 정렬로 써서 두 번 만들어도 바이트까지 같게 한다
    with open(a.output / "chunks.jsonl", "w", encoding="utf-8", newline="\n") as f:
        for c in chunks:
            f.write(json.dumps(c, ensure_ascii=False, sort_keys=True) + "\n")
    kinds = {}
    for c in chunks:
        kinds[c["kind"]] = kinds.get(c["kind"], 0) + 1
    print(f"chunks={len(chunks)} " + " ".join(f"{k}={v}" for k, v in kinds.items()))


if __name__ == "__main__":
    main()
