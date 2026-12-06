"""외부 문서 수집·색인 (RAG 2).  F2003 · F2004 · F2005 · NF2002

LangGraph 밖에서 돈다. 그래프(retrieve → generate)는 이미 색인된 문서만 검색한다.

두 단계
    collect_base(item)                  항목을 고른 직후. LLM 없이 소설 문서 + 영화 문서 수집.
                                        소설 자체 문서는 어떤 제외 규칙보다 우선해 항상 색인(F2004).
    collect_for_question(item, q)       질문마다. 프롬프트 1로 검색어 추출 →
                                        처음 보는 검색어만 위키 검색 → 프롬프트 2로 선별 → 색인.

실행 (검증 4.2용):
    python -m collect.pipeline "쥬라기 공원 (소설)" "공룡이 탈출한 원인은 소설과 영화에서 어떻게 다른가?"
    python -m collect.pipeline "쥬라기 공원 (소설)" --reset      # 이 소설의 외부 문서·수집 기록 초기화
"""

import json
import re
import sys
from dataclasses import dataclass, field
from datetime import date
from typing import Callable

import config
from collect import wikipedia as source
from data_prep.novels import load_items, rule_queries, to_index_text
from rag.llm import get_chat, parse_json_array
from rag.prompts import PROMPT_VERSION, QUERY_PROMPT, SELECT_PROMPT
from store.vector import delete_item_docs, doc_titles, has_doc, index_doc, search_docs

Progress = Callable[[str], None]


@dataclass
class CollectResult:
    queries: list[str] = field(default_factory=list)          # 프롬프트 1이 뽑은 검색어
    cached_queries: list[str] = field(default_factory=list)   # 이미 수집해서 건너뛴 검색어
    indexed: list[str] = field(default_factory=list)          # 새로 색인한 문서 제목
    rejected: list[str] = field(default_factory=list)         # 프롬프트 2가 버린 후보 제목
    already: list[str] = field(default_factory=list)          # 이미 색인돼 있던 문서 제목
    chunks: int = 0
    focus_doc_ids: list[str] = field(default_factory=list)    # 이 질문의 검색어로 수집한(또는 캐시된) 문서 id


# ── 캐시 (NF2002) ───────────────────────────────────────────────────
def _load_cache() -> dict:
    if config.COLLECT_CACHE.exists():
        return json.loads(config.COLLECT_CACHE.read_text(encoding="utf-8"))
    return {}


def _save_cache(cache: dict) -> None:
    config.COLLECT_CACHE.parent.mkdir(exist_ok=True)
    config.COLLECT_CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")


def _entry(cache: dict, item_id: str) -> dict:
    entry = cache.setdefault(item_id, {"base_done": False, "queries": {}})
    entry.setdefault("questions", {})  # 질문 → 그때 뽑은 검색어. 같은 질문은 프롬프트 1을 다시 부르지 않는다.
    return entry


def _question_key(question: str) -> str:
    return f"v{PROMPT_VERSION}:" + " ".join(question.split())


def _query_key(query: str) -> str:
    return f"v{PROMPT_VERSION}:{query}"


def _noop(_: str) -> None:
    pass


def _index_page(item: dict, page: dict, role: str, query: str, result: CollectResult,
                *, truncate: bool, source_kind: str = source.SOURCE_KIND) -> None:
    if has_doc(item["id"], page["page_id"]):
        result.already.append(page["title"])
        return
    if truncate:
        page = {**page, "text": page["text"][:config.MAX_DOC_CHARS]}
    result.chunks += index_doc(
        item, page, doc_role=role, query=query,
        source_kind=source_kind, collected_at=date.today().isoformat(),
    )
    result.indexed.append(page["title"])


# ── 기본 수집: 소설 문서 + 영화 문서 ────────────────────────────────
def base_collected(item: dict) -> bool:
    """소설·영화 문서 기본 수집이 끝났는가. 캐시에 완료로 적혀 있어도 소설 자체 문서가
    실제 컬렉션에 없으면 끝나지 않은 것으로 본다. (논문 PDF만 있는 소설도 여기서 False)"""
    entry = _load_cache().get(item["id"], {})
    novel_page_id = entry.get("novel_page_id")
    return bool(entry.get("base_done") and novel_page_id and has_doc(item["id"], novel_page_id))


def collect_base(item: dict, progress: Progress = _noop) -> CollectResult:
    result = CollectResult()
    if base_collected(item):
        return result
    cache = _load_cache()
    entry = _entry(cache, item["id"])

    progress(f"「{item['title']}」 문서를 가져오는 중")
    page = source.fetch_page(item["title"])
    if page:
        _index_page(item, page, "novel", item["title"], result, truncate=False)  # 길이 제한 없음
        entry["novel_page_id"] = page["page_id"]

    for film in item.get("films", []):
        if not film.get("wiki_title"):
            continue
        progress(f"영화 「{film['wiki_title']}」 문서를 가져오는 중")
        page = source.fetch_page(film["wiki_title"])
        if page:
            _index_page(item, page, "film", film["wiki_title"], result, truncate=True)

    entry["base_done"] = True
    _save_cache(cache)
    return result


# ── 한국어 출간 정보: 국립중앙도서관 ISBN 서지정보 (F2016) ─────────
def collect_bib(item: dict, result: CollectResult, progress: Progress = _noop) -> None:
    """소설마다 한 번만. NL_KEY가 없거나 국립중앙도서관이 응답하지 않으면 건너뛴다(답변은 계속)."""
    from collect import nlk

    if not nlk.has_key():
        return
    cache = _load_cache()
    entry = _entry(cache, item["id"])
    checked = entry.get("bib")  # 색인한 문서 id, 또는 판본을 못 찾았으면 "none"
    if checked == "none" or (checked and has_doc(item["id"], checked)):
        return
    progress("국립중앙도서관에서 한국어 출간 정보를 찾는 중")
    try:
        page = nlk.bib_page(item)
    except Exception:  # 응답 없음·형식 오류. 다음 질문 때 다시 시도한다.
        progress("국립중앙도서관이 응답하지 않아 출간 정보는 건너뜁니다")
        return
    if page:
        _index_page(item, page, "bib", "한국어 출간 정보", result, truncate=False,
                    source_kind=nlk.SOURCE_KIND)
    entry["bib"] = page["page_id"] if page else "none"
    _save_cache(cache)


# ── 질문별 수집 ─────────────────────────────────────────────────────
def extract_queries(item: dict, question: str) -> list[str]:
    """프롬프트 1. 소설·영화 제목처럼 기본 수집에 이미 들어간 것은 뺀다."""
    collected = doc_titles(item["id"])
    prompt = QUERY_PROMPT.format(
        max_queries=config.MAX_QUERIES, item_text=to_index_text(item), question=question,
        collected_titles="\n".join(f"- {t}" for t in collected) or "(없음)",
    )
    raw = rule_queries(item, question) + parse_json_array(get_chat().invoke(prompt).content)
    known = ({item["title"]} | set(collected)
             | {f["wiki_title"] for f in item.get("films", []) if f.get("wiki_title")})
    queries = []
    for q in raw:
        q = str(q).strip()
        if q and not _is_known(q, known) and q not in queries:
            queries.append(q)
    return queries[:config.MAX_QUERIES]


def _base(title: str) -> str:
    """'쥬라기 공원 (영화)' → '쥬라기 공원'"""
    return re.sub(r"\s*\([^)]*\)", "", title).strip()


def _is_known(query: str, known: set[str]) -> bool:
    """이미 수집된 문서를 다시 찾는 검색어인가.

    모델이 '쥬라기 공원 (소설) 해설'처럼 수집된 제목에 말만 붙여 내는 경우가 있어
    지시만으로는 막을 수 없으므로 코드로 거른다. '쥬라기 공원 2' 같은 속편은 통과한다.
    """
    return any(query.startswith(k) or _base(query) == _base(k) for k in known)


def select_candidates(item: dict, question: str, query: str, candidates: list[dict]) -> list[dict]:
    """프롬프트 2. 제목과 요약만 보여 주고 고르게 한다(본문은 받기 전)."""
    listing = "\n".join(f"{i}. {c['title']} — {c['snippet']}" for i, c in enumerate(candidates, 1))
    prompt = SELECT_PROMPT.format(
        query=query, item_title=item["title"], question=question,
        max_select=config.MAX_SELECT, candidates=listing,
    )
    picked = parse_json_array(get_chat().invoke(prompt).content)
    chosen = []
    for n in picked:
        if isinstance(n, int) and 1 <= n <= len(candidates) and candidates[n - 1] not in chosen:
            chosen.append(candidates[n - 1])
    return chosen[:config.MAX_SELECT]


def collect_for_question(item: dict, question: str, progress: Progress = _noop) -> CollectResult:
    result = collect_base(item, progress)
    collect_bib(item, result, progress)

    cache = _load_cache()
    entry = _entry(cache, item["id"])
    key = _question_key(question)

    if key in entry["questions"]:
        result.queries = entry["questions"][key]          # 같은 질문: 프롬프트 1 생략
    else:
        progress("검색어를 뽑는 중")
        result.queries = extract_queries(item, question)
        entry["questions"][key] = result.queries
        _save_cache(cache)

    rules = set(rule_queries(item, question))
    for query in result.queries:
        recorded = entry["queries"].get(_query_key(query))
        if recorded is not None and all(has_doc(item["id"], pid) for pid in recorded):
            result.cached_queries.append(query)
            result.focus_doc_ids += [p for p in recorded if p not in result.focus_doc_ids]
            continue

        progress(f"'{query}' 검색 중")
        candidates = source.search(query, config.SEARCH_LIMIT)
        new = [c for c in candidates if not has_doc(item["id"], c["page_id"])]
        result.already += [c["title"] for c in candidates if c not in new]

        # 규칙으로 정한 검색어(작가 이름 등)는 제목이 정확히 같은 문서를 선별 없이 포함한다.
        exact = [c for c in new if query in rules and c["title"] == query]
        rest = [c for c in new if c not in exact]
        chosen = exact + (select_candidates(item, question, query, rest) if rest else [])
        result.rejected += [c["title"] for c in new if c not in chosen]

        page_ids = []
        for cand in chosen:
            progress(f"「{cand['title']}」 문서를 가져오는 중")
            page = source.fetch_page(cand["title"])
            if page:
                _index_page(item, page, "related", query, result, truncate=True)
                page_ids.append(page["page_id"])

        entry["queries"][_query_key(query)] = page_ids
        result.focus_doc_ids += [p for p in page_ids if p not in result.focus_doc_ids]
        _save_cache(cache)

    return result


# ── 검증용 실행 ─────────────────────────────────────────────────────
def reset_item(item_id: str) -> int:
    """이 소설의 외부 문서 청크와 수집 기록을 지운다."""
    removed = delete_item_docs(item_id)
    cache = _load_cache()
    cache.pop(item_id, None)
    _save_cache(cache)
    return removed


def main() -> None:
    args = [a for a in sys.argv[1:] if a != "--reset"]
    if not args:
        sys.exit('사용법: python -m collect.pipeline "소설 제목" "질문"  [--reset]')
    title = args[0]
    item = next((it for it in load_items() if it["title"] == title), None)
    if not item:
        sys.exit(f"'{title}'을(를) novels.json에서 찾지 못했습니다.")

    if "--reset" in sys.argv:
        print(f"초기화: 「{title}」 외부 문서 {reset_item(item['id'])}청크와 수집 기록 삭제")
        if len(args) < 2:
            return
    if len(args) < 2:
        sys.exit("질문을 함께 입력하세요.")
    question = args[1]

    result = collect_for_question(item, question, progress=lambda m: print(f"  … {m}"))
    print("\n[프롬프트 1] 검색어      :", result.queries)
    print("[캐시] 건너뛴 검색어     :", result.cached_queries)
    print("[색인] 새로 넣은 문서    :", result.indexed, f"({result.chunks}청크)")
    print("[프롬프트 2] 버린 후보   :", result.rejected)
    print("[기존] 이미 있던 문서    :", result.already)

    print("\n[검색] 질문과 가까운 청크")
    for doc in search_docs(item["id"], question):
        m = doc.metadata
        print(f"  - {m['doc_title']} #{m['chunk_no']} ({m['doc_role']})")


if __name__ == "__main__":
    main()
