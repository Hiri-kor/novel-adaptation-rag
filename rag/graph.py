"""RAG 파이프라인 — LangGraph retrieve → generate.  F2006 · F2007 · F2008

그래프는 이미 색인된 두 컬렉션만 검색한다. 외부 문서 수집은 그래프 밖(collect.pipeline)에서 한다.

실행 (검증 4.3용):
    python -m rag.graph "쥬라기 공원 (소설)" "공룡이 탈출한 원인은 소설과 영화에서 어떻게 다른가?"
    python -m rag.graph "쥬라기 공원 (소설)" "질문" --mmr      # 이번 실행만 MMR 검색
    python -m rag.graph "쥬라기 공원 (소설)" "질문" --hybrid   # 이번 실행만 하이브리드 검색
    python -m rag.graph "소설" "질문" --context --model gpt-5.4-nano   # 진단: 근거 원문 출력, 답변 모델 변경
    python -m rag.graph --show                # 그래프 구조만 출력
"""

import re
import sys
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

import config
from rag.llm import get_answer_chat, get_chat
from rag.prompts import ANSWER_PROMPT, TRANSLATE_PROMPT
from store.vector import get_meta, has_kind, search_docs, search_focus_docs, search_kind

NOT_FOUND = "제공된 문서에서 확인되지 않습니다."

ROLE_LABEL = {"novel": "원작 소설", "film": "영화", "related": "관련 문서", "upload": "올린 자료",
              "paper": "논문", "bib": "한국어 출간 정보"}


class RagState(TypedDict, total=False):
    item: dict             # 선택한 소설 (novels.json 항목)
    question: str
    focus_doc_ids: list[str]  # 이 질문을 위해 수집한 문서. 각 문서의 최근접 청크를 근거에 반드시 넣는다.
    sources: list[dict]    # 근거 목록. 번호 = 리스트 순서 + 1
    answer: str


def source_label(meta: dict) -> str:
    """근거의 출처 유형 표시 (F2007). 예) '소설 메타데이터', '위키백과 · 영화'"""
    if meta.get("source_type") == "meta":
        return "소설 메타데이터"
    role = ROLE_LABEL.get(meta.get("doc_role"), "외부 문서")
    return f"{meta.get('source_kind', '외부 문서')} · {role}"


def source_title(meta: dict) -> str:
    """근거 문서 제목. PDF는 URL이 없으므로 쪽 번호까지 붙여 원문 위치를 댄다. (F2016)"""
    if meta.get("page"):
        return f"{meta.get('doc_title')} {meta['page']}쪽"
    return meta.get("doc_title")


@lru_cache(maxsize=256)
def english_question(item_title: str, question: str) -> str:
    """영어 논문 청크 검색용 번역. 같은 질문은 다시 번역하지 않는다."""
    return get_chat().invoke(TRANSLATE_PROMPT.format(item_title=item_title, question=question)).content.strip()


# ── 노드 1: retrieve ────────────────────────────────────────────────
def retrieve(state: RagState) -> RagState:
    item, question = state["item"], state["question"]
    sources, seen = [], set()

    # ① 선택한 소설의 메타 청크는 검색 없이 항상 넣는다.
    meta = get_meta(item["id"])
    if meta:
        sources.append({
            "key": f"meta:{item['id']}",
            "title": meta.metadata.get("label", item["title"]),
            "url": meta.metadata.get("url"),
            "label": source_label(meta.metadata),
            "text": meta.page_content,
        })
        seen.add(sources[-1]["key"])

    # PDF 출처(논문·올린 자료)가 있으면 영어 논문용 질문 번역을 먼저 시작해 두고, 번역을 기다리는 동안
    # 위키 문서를 검색한다. 차례로 하면 번역 시간(1~2초)이 그대로 더해졌다. (NF2001, 설계문서 9.16)
    has_pdf = bool(config.PDF_SLOTS) and has_kind(item["id"], "PDF")
    with ThreadPoolExecutor(max_workers=1) as pool:
        translated = pool.submit(english_question, item["title"], question) if has_pdf else None

        # ② 외부 문서는 이 소설로 범위를 좁혀 의미 유사도로 Top-k.
        #    + 이 질문을 위해 수집한 문서(작가 문서 등)의 최근접 청크. 소설 문서 청크에 밀려 빠지는 것을 막는다.
        docs = search_docs(item["id"], question, k=config.TOP_K)
        docs += search_focus_docs(item["id"], state.get("focus_doc_ids", []), question)
        #    + PDF 출처는 따로 검색해 자리를 보장한다. 영어 논문은 번역한 질문으로도 찾는다. (F2016)
        if translated:
            docs += search_kind(item["id"], [question, translated.result()], "PDF", k=config.PDF_SLOTS)
    for doc in docs:
        m = doc.metadata
        key = f"{m.get('item_id')}:{m.get('doc_id')}:{m.get('chunk_no')}"
        # ③ 병합 + 중복 제거: 같은 청크 id, 또는 본문이 완전히 같은 청크는 하나만.
        if key in seen or any(s["text"] == doc.page_content for s in sources):
            continue
        seen.add(key)
        sources.append({
            "key": key,
            "title": source_title(m),
            "url": m.get("url"),
            "label": source_label(m),
            "text": doc.page_content,
        })

    return {"sources": sources}


# ── 노드 2: generate ────────────────────────────────────────────────
def build_context(sources: list[dict]) -> str:
    return "\n\n".join(
        f"[근거 {n}] ({s['label']}) {s['title']}\n{s['text']}"
        for n, s in enumerate(sources, 1)
    )


def generate(state: RagState) -> RagState:
    sources = state.get("sources", [])
    if not sources:
        return {"answer": NOT_FOUND}
    prompt = ANSWER_PROMPT.format(
        context=build_context(sources),
        item_title=state["item"]["title"],
        question=state["question"],
    )
    return {"answer": get_answer_chat().invoke(prompt).content}


def build_graph():
    graph = StateGraph(RagState)
    graph.add_node("retrieve", retrieve)
    graph.add_node("generate", generate)
    graph.add_edge(START, "retrieve")
    graph.add_edge("retrieve", "generate")
    graph.add_edge("generate", END)
    return graph.compile()


_graph = None


def answer(item: dict, question: str, focus_doc_ids: list[str] | None = None) -> RagState:
    global _graph
    if _graph is None:
        _graph = build_graph()
    return _graph.invoke({"item": item, "question": question, "focus_doc_ids": focus_doc_ids or []})


# ── 근거 표시 (F2008) ───────────────────────────────────────────────
CITE_PATTERN = re.compile(r"\[근거\s*([\d,\s]+)\]")


# "근거가 없다"고 말하는 문장. 모델이 여기에 번호를 붙여도 인용으로 세지 않는다.
NEGATIVE = re.compile(r"확인되지 않|확인할 수 없|정보가 없|나와 있지 않|언급되지 않|찾을 수 없")
# 문장 끝 뒤에 붙은 [근거 N]은 그 문장에 남기고, 근거 번호 뒤에서 문장을 끊는다.
# 번호 뒤에서 끊지 않으면 "…입니다. [근거 2] 다음 문장 … 확인되지 않습니다."가 한 문장으로 묶여
# 마지막 부정 문장 때문에 앞의 인용까지 모두 버려졌다 (gpt-6-luna 답변에서 발견, 설계문서 9.14).
SENTENCE_END = re.compile(r"(?<=[.!?。])\s+(?!\[근거)|(?<=\])\s+|\n+")


def cited_sources(answer_text: str, sources: list[dict]) -> list[tuple[int, dict]]:
    """답변이 실제로 인용한 근거만 (번호, 근거)로. 인용이 없으면 빈 목록."""
    numbers = set()
    for sentence in SENTENCE_END.split(answer_text):
        if NEGATIVE.search(sentence):
            continue
        for group in CITE_PATTERN.findall(sentence):
            numbers |= {int(n) for n in group.split(",") if n.strip().isdigit()}
    return [(n, s) for n, s in enumerate(sources, 1) if n in numbers]


def group_by_document(used: list[tuple[int, dict]]) -> list[tuple[list[int], dict]]:
    """같은 문서의 여러 청크를 한 줄로 묶는다. → ([2, 4], 근거)"""
    groups: dict[tuple, tuple[list[int], dict]] = {}
    for n, s in used:
        key = (s["title"], s["url"], s["label"])
        groups.setdefault(key, ([], s))[0].append(n)
    return list(groups.values())


def format_numbers(numbers: list[int]) -> str:
    return "[근거 " + ", ".join(map(str, numbers)) + "]"


# ── 검증용 실행 ─────────────────────────────────────────────────────
def main() -> None:
    if "--show" in sys.argv:
        print(build_graph().get_graph().draw_mermaid())
        return
    for flag in ("--mmr", "--hybrid"):
        if flag in sys.argv:
            config.SEARCH_TYPE = flag[2:]
            sys.argv.remove(flag)
    show_context = "--context" in sys.argv          # 진단: 모델에 들어간 근거 원문 출력 (터미널 전용)
    if show_context:
        sys.argv.remove("--context")
    if "--model" in sys.argv:                        # 진단: 이번 실행만 답변 모델 변경
        i = sys.argv.index("--model")
        config.ANSWER_MODEL = sys.argv[i + 1]
        del sys.argv[i:i + 2]
    if len(sys.argv) < 3:
        sys.exit('사용법: python -m rag.graph "소설 제목" "질문" [--mmr | --hybrid]   |   python -m rag.graph --show')
    print(f"검색 방식: {config.SEARCH_TYPE} · TOP_K={config.TOP_K} · "
          f"답변 모델: {getattr(config, 'ANSWER_MODEL', None) or config.CHAT_MODEL}")

    from collect.pipeline import collect_for_question
    from data_prep.novels import load_items

    title, question = sys.argv[1], sys.argv[2]
    item = next((it for it in load_items() if it["title"] == title), None)
    if not item:
        sys.exit(f"'{title}'을(를) novels.json에서 찾지 못했습니다.")

    collected = collect_for_question(item, question, progress=lambda m: print(f"  … {m}"))
    state = answer(item, question, collected.focus_doc_ids)

    print(f"\n[검색된 근거 {len(state['sources'])}건]")
    for n, s in enumerate(state["sources"], 1):
        print(f"  [근거 {n}] {s['label']} · {s['title']}  ({s['key']})")
    if show_context:
        print("\n[모델에 들어간 근거 원문]\n" + build_context(state["sources"]))
    print("\n[답변]\n" + state["answer"])

    groups = group_by_document(cited_sources(state["answer"], state["sources"]))
    print(f"\n[답변에 사용한 근거 문서 {len(groups)}건]")
    if not groups:
        print("  답변에 인용된 근거가 없습니다.")
    for numbers, s in groups:
        print(f"  {format_numbers(numbers)} {s['title']} · {s['label']} · {s['url'] or '(파일)'}")


if __name__ == "__main__":
    main()
