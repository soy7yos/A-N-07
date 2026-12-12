"""chunks.jsonl을 TF-IDF로 색인해 질의마다 상위 k개 청크를 찾고 적중 지표를 기록한다."""
import argparse
import json
from pathlib import Path

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer


def read_jsonl(path):
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def search(chunks, queries, k):
    # 낱말 대신 글자 2~4개 조각으로 자른다 — "정점으로"와 "정점을"처럼 조사가 달라도 "정점"이 겹친다.
    # 형태소 분석기는 라이브러리를 하나 더 들여야 해서 쓰지 않았다
    vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4))
    doc_m = vec.fit_transform([c["text"] for c in chunks])
    q_m = vec.transform([q["query"] for q in queries])
    sims = (q_m @ doc_m.T).toarray()  # TfidfVectorizer는 길이 1로 정규화하므로 내적이 곧 코사인 유사도

    results = []
    for q, row in zip(queries, sims):
        # 점수가 같으면 청크 파일 순서로 — stable 정렬이라 실행마다 순위가 바뀌지 않는다
        top = np.argsort(-row, kind="stable")[:k]
        hits = [chunks[i] for i in top]
        refs = [c["ref_id"] for c in hits]
        results.append({
            "query_id": q["query_id"], "query": q["query"], "gold_ids": q["gold_ids"],
            "retrieved_ids": [c["chunk_id"] for c in hits], "retrieved_refs": refs,
            "scores": [round(float(row[i]), 6) for i in top],
            "hit": any(g in refs for g in q["gold_ids"]),
        })
    return results


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--index", required=True, type=Path)
    ap.add_argument("--queries", required=True, type=Path)
    ap.add_argument("--top-k", type=int, default=5)
    ap.add_argument("--output", required=True, type=Path)
    a = ap.parse_args()

    results = search(read_jsonl(a.index / "chunks.jsonl"), read_jsonl(a.queries), a.top_k)
    hits = sum(r["hit"] for r in results)
    metrics = {
        "k": a.top_k, "queries": len(results), "hits": hits,
        "recall_at_k": hits / len(results),  # 출력 규격: 반올림하지 않은 hits / queries
        "failures": [{k: r[k] for k in ("query_id", "gold_ids", "retrieved_ids")}
                     for r in results if not r["hit"]],
    }
    a.output.mkdir(parents=True, exist_ok=True)
    with open(a.output / "retrieval_results.jsonl", "w", encoding="utf-8", newline="\n") as f:
        for r in results:
            f.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")
    (a.output / "retrieval_metrics.json").write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f'k={a.top_k} queries={len(results)} hits={hits} recall_at_k={metrics["recall_at_k"]}')
    for fl in metrics["failures"]:
        print(f'miss {fl["query_id"]} gold={fl["gold_ids"]} got={fl["retrieved_ids"]}')


if __name__ == "__main__":
    main()
