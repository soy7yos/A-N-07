from avtrace.build import build
from avtrace.classify import classify

REQS = [
    {"id": "SRS-001", "level": "srs", "type": "state", "verify_method": "test", "text": "a"},
    {"id": "SRS-002", "level": "srs", "type": "interface", "verify_method": "inspection", "text": "b"},
    {"id": "SRS-003", "level": "srs", "type": "function", "verify_method": "test", "text": "c"},
]
ARCH = {
    "functions": [{"id": "FN-0011", "call_id": "c1", "req_ids": ["SRS-001", "SRS-002"],
                   "evidence_chunks": ["srs:SRS-001", "srs:SRS-002"]}],
    "components": [], "links": [],
}
CHUNKS = [{"chunk_id": "srs:SRS-001", "ref_id": "SRS-001"}, {"chunk_id": "srs:SRS-002", "ref_id": "SRS-002"}]


def test_status():
    st = {r["req_id"]: r["status"] for r in build(REQS, ARCH)}
    assert st == {"SRS-001": "untested", "SRS-002": "linked", "SRS-003": "uncovered"}


def test_classify_types():
    results = [{"query_id": "Q1", "hit": False, "gold_ids": ["SRS-003"], "retrieved_refs": []}]
    rejected = [{"call_id": "c1", "reasons": ["없는 요구사항 ID ['SRS-999']"]}]
    # c1 검색 결과에 SRS-002가 없으면 남은 요소도 추론 오류로 다시 잡혀야 한다
    log = [{"call_id": "c1", "retrieved_ids": ["srs:SRS-001"], "schema_ok": True, "schema_errors": []},
           {"call_id": "c1-r1", "retrieved_ids": [], "schema_ok": False, "schema_errors": ["$: 필수 키 없음"]}]
    rows = classify(results, REQS, CHUNKS, ARCH, rejected, log)
    got = [(r["artifact_id"], r["error_type"]) for r in rows]
    assert got == [("Q1", "검색 실패"), ("SRS-003", "요구사항 누락"), ("c1#1", "추론 오류"),
                   ("FN-0011", "추론 오류"), ("c1-r1", "형식 오류")]
