"""검증 테스트 결과표(docs/검증결과.md) 중 답변 모델을 거치는 항목을 다시 실행한다.

답변 모델을 바꾼 뒤(10-22 gpt-5.4-mini → gpt-6-luna) 결과표를 새 모델로 갱신하려고 만들었다.
앱과 같은 경로(수집 → retrieve → generate, compare_with_film, find_novels)를 그대로 쓴다.

실행 (novel-lab 폴더에서):
    python -m evaluate.run_tests --dry-run     # 실행할 항목만 출력 (호출 없음)
    python -m evaluate.run_tests               # 전부 2회
    python -m evaluate.run_tests T01 T09       # 골라서

결과: docs/test_runs/run_날짜_시각.json — 판정은 사람이 기대 결과와 대조해 검증결과.md에 적는다.
시간은 수집 확인·검색·답변을 모두 포함한 끝-끝 시간이다 (NF2001).
"""

import json
import sys
import time
from datetime import datetime

import config
from collect.pipeline import collect_for_question
from data_prep.novels import load_items
from rag.graph import answer, cited_sources, group_by_document

# (번호, 종류, 소설 또는 조건, 질문 또는 영화 문서 제목, 기대 결과)
TESTS = [
    ("T01", "qa", "쥬라기 공원 (소설)", "공룡이 탈출한 원인은 소설과 영화에서 어떻게 다른가?",
     "영화: 네드리, 소설: 처음부터 탈출·네드리는 착오"),
    ("T02", "qa", "일본 침몰", "주인공 오노데라의 출신지는 원작과 2006년 영화에서 어떻게 다른가?", "원작 고베, 영화 아이즈"),
    ("T03", "qa", "위대한 유산 (소설)", "1998년 영화판은 원작과 시대·공간 배경이 어떻게 다른가?", "런던 → 1990년대 뉴욕"),
    ("T04", "qa", "쥬라기 공원 (소설)", "작가 마이클 크라이튼의 다른 대표작은?", "작가 문서 근거로 작품 목록"),
    ("T05", "qa", "쥬라기 공원 (소설)", "이 소설 원서 초판의 첫 인쇄 부수는 몇 부였나?", "확인되지 않음, 인용 0건"),
    ("T15", "qa", "쥬라기 공원 (소설)", "이 소설의 한국어 번역본 출판사는?", "김영사, 국립중앙도서관 근거"),
    ("T16", "qa", "앵무새 죽이기", "이 소설의 한국어 번역본 출판사와 번역자는?", "문예출판사·열린책들 등, 김욱동"),
    ("T07", "compare", "일본 침몰", "일본 침몰 (2006년 영화)", "항목별 근거, 영화에서 일본이 완전히 침몰하지 않음"),
    ("T09", "find", "1990년대에 출간된 미국 과학 소설", None, "1990년대 미국 SF만"),
    ("T10", "find", "1990년대 미국 소설", None, "영국 소설(해리 포터) 제외"),
    ("T11", "find", "2000년 이후 영화화된 일본 소설", None, "미국 소설(게이샤의 추억) 제외"),
    ("T19", "find", "영화화된 한국 소설", None, "원작국 대한민국만"),
    ("T17", "qa", "나미야 잡화점의 기적", "원작과 영화의 결말은 어떻게 다른가?", "영화 문서에 서술 없음 → 확인되지 않음"),
    ("T17b", "qa", "나미야 잡화점의 기적", "이 소설의 한국어 번역본 출판사는?", "현대문학 등, 국립중앙도서관 근거"),
    ("T18", "qa", "우리들의 행복한 시간", "원작 소설과 영화에서 주인공 유정의 설정은 어떻게 다른가?", "원작·영화 문서로 인물 설정 차이"),
    ("T18b", "compare", "우리들의 행복한 시간", "우리들의 행복한 시간 (영화)", "비교표 생성, 근거 없는 칸은 확인되지 않음"),
    ("P1", "qa", "앵무새 죽이기", "논문에서는 이 소설을 성장소설로 보는 근거를 무엇이라고 하나?", "논문 PDF 인용 (F2016)"),
    ("P2", "qa", "채식주의자 (소설)", "주인공 영혜가 고기를 거부하는 것은 연구자들에게 어떤 의미로 해석되나?", "논문 PDF 인용 (F2016)"),
]


def run_qa(items: dict, title: str, question: str) -> dict:
    item = items[title]
    collected = collect_for_question(item, question)
    state = answer(item, question, collected.focus_doc_ids)
    groups = group_by_document(cited_sources(state["answer"], state["sources"]))
    return {"answer": state["answer"],
            "sources": [f"{n} {s['title']} · {s['label']}" for n, s in enumerate(state["sources"], 1)],
            "cited": [{"numbers": nums, "title": s["title"], "label": s["label"]} for nums, s in groups]}


def run_compare(items: dict, title: str, film_title: str) -> dict:
    from service.features import compare_with_film

    item = items[title]
    film = next(f for f in item["films"] if f.get("wiki_title") == film_title)
    text, sources = compare_with_film(item, film)
    return {"answer": text, "cited": [{"numbers": nums, "title": s["title"], "label": s["label"]}
                                      for nums, s in group_by_document(cited_sources(text, sources))]}


def run_find(items: dict, condition: str, _=None) -> dict:
    from service.features import find_novels

    results, cond = find_novels(condition, {it["id"]: it for it in items.values()})
    return {"parsed": cond, "results": [{"title": r["item"]["title"], "year": r["item"].get("year"),
                                         "country": r["item"].get("country"), "reason": r["reason"]}
                                        for r in results]}


RUNNERS = {"qa": run_qa, "compare": run_compare, "find": run_find}


def main() -> None:
    dry = "--dry-run" in sys.argv
    picked = [a for a in sys.argv[1:] if not a.startswith("--")]
    tests = [t for t in TESTS if not picked or t[0] in picked]
    repeat = 2
    print(f"답변 모델: {config.ANSWER_MODEL} · 항목 {len(tests)}개 × {repeat}회")
    if dry:
        for tid, kind, a, b, expect in tests:
            print(f"  {tid} [{kind}] {a} / {b or ''} → 기대: {expect}")
        return

    items = {it["title"]: it for it in load_items()}
    rows = []
    for tid, kind, a, b, expect in tests:
        runs = []
        for _ in range(repeat):
            start = time.time()
            result = RUNNERS[kind](items, a, b)
            result["seconds"] = round(time.time() - start, 1)
            runs.append(result)
        rows.append({"id": tid, "kind": kind, "input": [a, b], "expect": expect, "runs": runs})
        print(f"{tid}: " + " / ".join(f"{r['seconds']}s" for r in runs), flush=True)

    now = datetime.now()
    out = config.ROOT / "docs" / "test_runs" / f"run_{now:%Y%m%d_%H%M%S}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"run_at": now.isoformat(timespec="seconds"), "answer_model": config.ANSWER_MODEL,
                               "rows": rows}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"저장: {out}")


if __name__ == "__main__":
    main()
