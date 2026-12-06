"""서비스 기능 영역 — 도메인 특화 기능(F2010)과 조건 기반 탐색(F2011).

둘 다 색인된 문서만 근거로 쓰고, 근거를 함께 돌려준다.
"""

from rag.graph import build_context, source_label
from data_prep.novels import condition_label, matches_conditions, to_index_text
from rag.llm import get_answer_chat, get_chat, parse_json_array, parse_json_object
from rag.prompts import COMPARE_PROMPT, CONDITION_PROMPT, FILTER_PROMPT
from store.vector import doc_titles, get_meta, search_in_doc, search_meta

COMPARE_ASPECTS = ["줄거리 전개", "결말", "주요 인물 설정", "시대·공간 배경"]


# ── F2010: 원작-영화 비교표 ─────────────────────────────────────────
def comparable_films(item: dict) -> list[dict]:
    """비교할 수 있는 영화 = 위키 문서가 있고, 이 소설 범위로 실제 수집된 영화."""
    collected = set(doc_titles(item["id"]))
    return [f for f in item.get("films", []) if f.get("wiki_title") in collected]


def compare_with_film(item: dict, film: dict) -> tuple[str, list[dict]]:
    """항목별로 소설 문서와 영화 문서에서 근거를 같은 수만큼 가져와 비교표를 만든다.

    전체 검색으로 Top-k를 뽑으면 한쪽 문서 청크만 몰릴 수 있어서 문서별로 따로 검색한다.
    """
    sources, seen = [], set()

    meta = get_meta(item["id"])
    if meta:
        sources.append({"key": f"meta:{item['id']}", "title": meta.metadata.get("label"),
                        "url": meta.metadata.get("url"), "label": source_label(meta.metadata),
                        "text": meta.page_content})
        seen.add(sources[0]["key"])

    for aspect in COMPARE_ASPECTS:
        for doc_title in (item["title"], film["wiki_title"]):
            for doc in search_in_doc(item["id"], doc_title, f"{aspect} 원작과 영화의 차이", k=2):
                m = doc.metadata
                key = f"{m['item_id']}:{m['doc_id']}:{m['chunk_no']}"
                if key in seen:
                    continue
                seen.add(key)
                sources.append({"key": key, "title": m["doc_title"], "url": m["url"],
                                "label": source_label(m), "text": doc.page_content})

    prompt = COMPARE_PROMPT.format(
        item_title=item["title"], film_title=film["wiki_title"],
        aspects=", ".join(COMPARE_ASPECTS), context=build_context(sources),
    )
    return get_answer_chat().invoke(prompt).content, sources


# ── F2011: 조건 기반 소설 탐색 ──────────────────────────────────────
def parse_condition(condition: str) -> dict:
    """1단계: 자연어 조건 → {연도 범위, 국가, 첫 영화 연도, 키워드}."""
    cond = parse_json_object(get_chat().invoke(CONDITION_PROMPT.format(condition=condition)).content)
    for key in ("year_min", "year_max", "film_year_min", "film_year_max"):
        if not isinstance(cond.get(key), int):
            cond[key] = None
    return cond


def find_novels(condition: str, items_by_id: dict[str, dict], k: int = 20,
                _debug: dict | None = None) -> tuple[list[dict], dict]:
    """자연어 조건 → 구조화 → 코드로 연도·국가 필터 → 키워드 의미 검색 순으로 k개 → LLM 최종 선별.

    의미 검색만으로는 '1990년대', '미국' 같은 속성 조건이 후보에 반영되지 않아 정답이 빠졌다.
    반환: ([{"item": 소설, "reason": 이유}], 해석한 조건)
    """
    cond = parse_condition(condition)
    pool = {i for i, it in items_by_id.items() if matches_conditions(it, cond)}
    if not pool:
        return [], cond

    # 키워드 의미 검색 순서로 후보를 정렬한다. 검색에 안 걸린 후보는 뒤에 붙인다.
    order = [d.metadata["item_id"] for d in search_meta(cond.get("keywords") or condition,
                                                        k=len(items_by_id))]
    ranked = [i for i in order if i in pool] + sorted(pool - set(order))
    candidates = [items_by_id[i] for i in ranked[:k]]

    keywords = str(cond.get("keywords") or "").strip()
    checked = condition_label({**cond, "keywords": None})
    if _debug is not None:
        _debug.update(pool=len(pool), candidates=[it["title"] for it in candidates])
    if not keywords:
        # 남은 조건이 없으면 코드 필터 결과가 곧 답이다.
        return [{"item": it, "reason": f"조건 일치: {checked}"} for it in candidates], cond

    listing = "\n\n".join(f"{n}. {to_index_text(it)}" for n, it in enumerate(candidates, 1))
    # 최종 판정은 답변 모델로, 후보마다 true/false를 강제한다.
    # ("맞는 것만 골라라" 형식에서는 nano·mini 모두 맞는 후보가 있어도 []를 냈다)
    raw = get_answer_chat().invoke(FILTER_PROMPT.format(
        checked=checked, keywords=keywords, candidates=listing)).content
    judged = parse_json_array(raw)
    if _debug is not None:
        _debug.update(pool=len(pool), candidates=[it["title"] for it in candidates], raw=raw)
    results, used = [], set()
    for p in judged:
        if not isinstance(p, dict) or p.get("match") is not True:
            continue
        n = p.get("n")
        if isinstance(n, str) and n.strip().isdigit():
            n = int(n)
        if isinstance(n, int) and 1 <= n <= len(candidates) and n not in used:
            used.add(n)
            results.append({"item": candidates[n - 1], "reason": str(p.get("reason", ""))})
    return results, cond


# ── 진단용 실행 ─────────────────────────────────────────────────────
def main() -> None:
    """python -m service.features "1990년대에 출간된 미국 과학 소설" """
    import sys

    from data_prep.novels import load_items

    if len(sys.argv) < 2:
        sys.exit('사용법: python -m service.features "조건"')
    items = {it["id"]: it for it in load_items()}
    debug: dict = {}
    results, cond = find_novels(sys.argv[1], items, _debug=debug)
    print("① 해석한 조건 :", cond)
    print("              ", condition_label(cond))
    print(f"② 코드 필터 통과 : {debug.get('pool', 0)}편")
    print("③ LLM에 보낸 후보 :", debug.get("candidates", []))
    print("④ LLM 원본 출력 :\n", debug.get("raw", "(호출 안 함)"))
    print(f"⑤ 최종 결과 {len(results)}편")
    for r in results:
        print(f"   - {r['item']['title']} : {r['reason']}")


if __name__ == "__main__":
    main()
