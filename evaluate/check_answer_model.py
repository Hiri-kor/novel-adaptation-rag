"""답변 모델 교체 전 점검 — 후보 모델이 ANSWER_MODEL이 맡은 일을 모두 해내는지 확인한다.

ANSWER_MODEL은 질의응답(프롬프트 3)만이 아니라 원작-영화 비교표(F2010), 조건 탐색 최종 판정(F2011),
논문 선별(F2016)에도 쓰인다. compare_models는 질의응답만 봤으므로 나머지를 여기서 본다.

실행 (novel-lab 폴더에서):
    python -m evaluate.check_answer_model qa        # A. 처음 보는 질문 12개 (근거 원문도 저장)
    python -m evaluate.check_answer_model qa-current  # A. 같은 질문을 현재 모델로 1회 (비교용)
    python -m evaluate.check_answer_model compare   # B. 비교표 6편 × 2회
    python -m evaluate.check_answer_model finder    # C. 조건 탐색 6개 × 2회 (+ 현재 모델 1회)
    python -m evaluate.check_answer_model papers    # D. 논문 선별 3편 (후보 모델·현재 모델 각 1회)

결과: docs/answer_model_check/<항목>.json — 판정은 사람이 근거와 대조해 docs/answer_model_check.md에 적는다.
"""

import json
import sys
import time

import config
from collect.pipeline import collect_for_question
from data_prep.novels import load_items
from rag.graph import build_context, cited_sources, retrieve
from rag.llm import get_chat
from rag.prompts import ANSWER_PROMPT

CANDIDATE = "gpt-6-luna"
CURRENT = "gpt-5.4-mini"  # 점검 당시 모델. 10-22에 CANDIDATE로 교체됨
OUT = config.ROOT / "docs" / "answer_model_check"

# 프롬프트를 다듬을 때 쓰지 않은 질문. 정답은 실행 후 근거 원문(qa_context.txt)을 읽고 정한다.
QA = [
    ("위대한 개츠비", "2013년 영화의 감독은 누구인가?"),
    ("위대한 개츠비", "이 소설에서 이야기를 들려주는 화자는 누구인가?"),
    ("나미야 잡화점의 기적", "이 소설의 줄거리를 간단히 알려줘"),
    ("고리오 영감", "작가는 누구이며 어떤 연작에 속하는 작품인가?"),
    ("프랑켄슈타인", "괴물을 만든 과학자의 이름과 그가 괴물을 만든 방법은?"),
    ("앵무새 죽이기", "1962년 영화에서 애티커스 핀치 역을 맡은 배우는 누구인가?"),
    ("앵무새 죽이기", "이 소설이 받은 상은 무엇인가?"),
    ("채식주의자 (소설)", "이 소설이 받은 국제적인 상은 무엇인가?"),
    ("일본 침몰", "2006년 영화의 감독은 누구인가?"),
    ("우리들의 행복한 시간", "영화에서 사형수 윤수 역을 맡은 배우는 누구인가?"),
    ("위대한 개츠비", "피츠제럴드가 이 소설의 원고료로 받은 금액은 얼마인가?"),
    ("나미야 잡화점의 기적", "작가가 이 소설을 쓰는 데 걸린 기간은 얼마인가?"),
]
COMPARE = [
    ("쥬라기 공원 (소설)", "쥬라기 공원 (영화)"),
    ("일본 침몰", "일본 침몰 (2006년 영화)"),
    ("위대한 유산 (소설)", "위대한 유산 (1998년 영화)"),
    ("앵무새 죽이기", "알라바마 이야기"),
    ("우리들의 행복한 시간", "우리들의 행복한 시간 (영화)"),
    ("위대한 개츠비", "위대한 개츠비 (2013년 영화)"),
]
FINDER = [  # 앞의 셋은 검증 T09~T11, 뒤의 셋은 처음 보는 조건 (현재 모델로도 1회)
    "1990년대에 출간된 미국 과학 소설", "1990년대 미국 소설", "2000년 이후 영화화된 일본 소설",
    "1950년대에 출간된 영국 추리 소설", "전쟁을 배경으로 한 미국 소설", "여성 작가가 쓴 일본 소설",
]
PAPERS = ["위대한 개츠비", "프랑켄슈타인", "폭풍의 언덕"]


def use_model(model: str) -> None:
    """이번 실행에서 답변 모델을 바꾼다. get_answer_chat()은 호출할 때마다 config를 읽는다."""
    config.ANSWER_MODEL = model


def save(name: str, data) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{name}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"저장: {OUT / name}.json")


def run_qa(items: dict, model: str = CANDIDATE, repeat: int = 2, name: str = "qa") -> None:
    rows, contexts = [], []
    for title, question in QA:
        item = items[title]
        collected = collect_for_question(item, question)
        sources = retrieve({"item": item, "question": question, "focus_doc_ids": collected.focus_doc_ids})["sources"]
        prompt = ANSWER_PROMPT.format(context=build_context(sources), item_title=item["title"], question=question)
        contexts.append(f"#### {title} — {question}\n{build_context(sources)}\n")
        runs = []
        for _ in range(repeat):
            start = time.time()
            text = get_chat(model).invoke(prompt).content
            runs.append({"text": text, "seconds": round(time.time() - start, 1),
                         "cited": [n for n, _ in cited_sources(text, sources)]})
        rows.append({"title": title, "question": question, "sources": [s["title"] for s in sources], "runs": runs})
        print(f"{title} — {question}: " + " / ".join(f"{r['seconds']}s" for r in runs))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{name}_context.txt").write_text("\n".join(contexts), encoding="utf-8")
    save(name, rows)


def run_compare(items: dict) -> None:
    from service.features import compare_with_film

    use_model(CANDIDATE)
    rows = []
    for title, film_title in COMPARE:
        item = items[title]
        film = next(f for f in item["films"] if f.get("wiki_title") == film_title)
        runs = []
        for _ in range(2):
            start = time.time()
            text, sources = compare_with_film(item, film)
            runs.append({"text": text, "seconds": round(time.time() - start, 1),
                         "cited": [n for n, _ in cited_sources(text, sources)], "n_sources": len(sources)})
        rows.append({"title": title, "film": film_title, "runs": runs})
        print(f"{title} vs {film_title}: {runs[0]['seconds']}s / {runs[1]['seconds']}s")
    save("compare", rows)


def run_finder(items: dict) -> None:
    from service.features import find_novels

    rows = []
    for n, condition in enumerate(FINDER):
        for model, repeat in ((CANDIDATE, 2), (CURRENT, 1 if n >= 3 else 0)):
            use_model(model)
            for _ in range(repeat):
                debug: dict = {}
                results, cond = find_novels(condition, items, _debug=debug)
                rows.append({"condition": condition, "model": model, "parsed": cond,
                             "pool": debug.get("pool"), "candidates": debug.get("candidates"),
                             "raw": debug.get("raw"),
                             "results": [{"title": r["item"]["title"], "reason": r["reason"],
                                          "country": r["item"].get("country"), "year": r["item"].get("year"),
                                          "genres": r["item"].get("genres")} for r in results]})
                print(f"{condition} [{model}]: {len(results)}편")
    save("finder", rows)


def run_papers(items: dict) -> None:
    from collect.papers import english_title, search_papers, select_papers

    rows = []
    for title in PAPERS:
        item = items[title]
        en_title = english_title(item["title"])
        en_author = english_title(item["author"]) if item.get("author") else None
        found = {}
        for query in (f"{en_title} {en_author or ''}".strip(), f"{en_title} film adaptation"):
            for paper in search_papers(query):
                found.setdefault(paper["work_id"], paper)
        allowed = [p for p in found.values() if p["sources"]
                   and en_title.lower() in f"{p['title']} {p['abstract']}".lower()]
        picks = {}
        for model in (CANDIDATE, CURRENT):
            use_model(model)
            picks[model] = [p["title"] for p in select_papers(item, en_title, en_author, allowed)]
        rows.append({"title": title, "candidates": [{"title": p["title"], "abstract": p["abstract"][:400]} for p in allowed],
                     "picks": picks})
        print(f"{title}: 후보 {len(allowed)} · {CANDIDATE} {len(picks[CANDIDATE])}편 · {CURRENT} {len(picks[CURRENT])}편")
    save("papers", rows)


def main() -> None:
    items = {it["title"]: it for it in load_items()}
    jobs = {"qa": run_qa, "qa-current": lambda it: run_qa(it, CURRENT, 1, "qa_current"),
            "compare": run_compare, "finder": run_finder, "papers": run_papers}
    for name in sys.argv[1:] or jobs:
        jobs[name](items)


if __name__ == "__main__":
    main()
