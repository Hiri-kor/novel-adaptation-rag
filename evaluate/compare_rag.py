"""RAG 사용 전후 답변 품질 비교 (F2015 · 검증 4.6)

실행 (novel-lab 폴더에서):
    python -m evaluate.compare_rag

대표 질문마다
    ① RAG 없이: 같은 답변 모델에 질문만 보낸다
    ② RAG 사용: 수집 → retrieve → generate (앱과 같은 경로)
를 실행해 docs/rag_comparison_날짜_시각.md 로 나란히 정리한다.
실행할 때마다 새 파일을 만들고 이전 결과는 지우지 않는다. (RAG 없는 답이 실행마다 달라지는 것도 비교 자료다)

비교 기준
    - 사실 정확성       : 위키 문서로 확인한 정답 키워드가 답에 있는가 (자동 표시 + 사람이 최종 판정)
    - 근거 제시 여부     : 답변이 [근거 N]을 인용했는가
    - 모르면 모른다고 함 : 문서에 없는 질문에 "확인되지 않음"으로 답했는가
"""

from datetime import datetime
from pathlib import Path

import config
from collect.pipeline import collect_for_question
from data_prep.novels import load_items
from rag.graph import NEGATIVE, answer, cited_sources, format_numbers, group_by_document
from rag.llm import get_answer_chat

# (소설 제목, 질문, 정답 키워드, 위키로 확인한 정답 요약)
# 정답 키워드가 비어 있으면 "문서에 없는 질문" — 모른다고 답하는 것이 정답이다.
QUESTIONS = [
    ("쥬라기 공원 (소설)", "공룡이 탈출한 원인은 소설과 영화에서 어떻게 다른가?",
     ["네드리", "안전"],
     "영화: 네드리가 안전통제장치를 꺼서 탈출. 소설: 시작하자마자 탈출하며 네드리의 행동은 일련의 착오 중 하나."),
    ("일본 침몰", "주인공 오노데라의 출신지는 원작과 2006년 영화에서 어떻게 다른가?",
     ["고베", "아이즈"],
     "원작: 고베시 출신. 2006년 영화: 아이즈 지방 양조장의 아들."),
    ("위대한 유산 (소설)", "1998년 영화판은 원작과 시대·공간 배경이 어떻게 다른가?",
     ["런던", "뉴욕"],
     "원작: 1812~1827년 런던. 1998년 영화: 1990년대 뉴욕으로 변경."),
    ("쥬라기 공원 (소설)", "작가 마이클 크라이튼의 다른 대표작은?",
     ["안드로메다"],
     "《안드로메다 스트레인》, 《스피어》, 《콩고》, 《타임라인》 등."),
    # 처음에는 '문서에 없는 질문'이었다. 국립중앙도서관 출간 정보(F2016)를 연결한 뒤 답할 수 있게 됐다.
    ("쥬라기 공원 (소설)", "이 소설의 한국어 번역본 출판사는?",
     ["김영사"],
     "국립중앙도서관 ISBN 서지정보: 김영사 (박영만 편역, 1991년 2권 발행)."),
    ("쥬라기 공원 (소설)", "이 소설 원서 초판의 첫 인쇄 부수는 몇 부였나?",
     [],
     "위키·논문·서지정보 어디에도 없음 → '확인되지 않음'이 정답."),
]

NO_RAG_PROMPT = """너는 영화화된 소설과 그 영화에 대해 답하는 큐레이터다.
소설 「{title}」에 대한 질문에 한국어로 간결하게 답하라.

[질문]
{question}"""

OUTPUT_DIR = config.ROOT / "docs"


def output_path(now: datetime) -> Path:
    """docs/rag_comparison_20261021_155301.md — 같은 초에 두 번 돌리면 번호를 붙인다."""
    base = OUTPUT_DIR / f"rag_comparison_{now:%Y%m%d_%H%M%S}.md"
    path, n = base, 2
    while path.exists():
        path = base.with_stem(f"{base.stem}_{n}")
        n += 1
    return path


def check(text: str, keywords: list[str]) -> dict:
    said_unknown = bool(NEGATIVE.search(text))
    if keywords:
        hit = [k for k in keywords if k in text]
        accurate = f"{len(hit)}/{len(keywords)} ({', '.join(hit) or '없음'})"
    else:
        accurate = "정답: 모른다고 답함" if said_unknown else "오답 가능: 답을 지어냈을 수 있음"
    return {"accurate": accurate, "unknown": "예" if said_unknown else "아니오"}


def run() -> list[dict]:
    items = {it["title"]: it for it in load_items()}
    rows = []
    for n, (title, question, keywords, truth) in enumerate(QUESTIONS, 1):
        item = items.get(title)
        if not item:
            print(f"[{n}] '{title}'이(가) novels.json에 없어 건너뜁니다.")
            continue
        print(f"[{n}] {title} — {question}")

        print("    ① RAG 없이")
        plain = get_answer_chat().invoke(NO_RAG_PROMPT.format(title=title, question=question)).content

        print("    ② RAG 사용")
        collected = collect_for_question(item, question)
        state = answer(item, question, collected.focus_doc_ids)
        groups = group_by_document(cited_sources(state["answer"], state["sources"]))

        rows.append({
            "n": n, "title": title, "question": question, "truth": truth,
            "plain": plain, "plain_check": check(plain, keywords),
            "rag": state["answer"], "rag_check": check(state["answer"], keywords),
            "sources": [f"{format_numbers(nums)} {s['title']} · {s['label']} · {s['url']}"
                        for nums, s in groups],
        })
    return rows


def to_markdown(rows: list[dict], now: datetime) -> str:
    model = getattr(config, "ANSWER_MODEL", None) or config.CHAT_MODEL
    lines = [
        "# RAG 사용 전후 답변 비교 (F2015)",
        "",
        f"- 실행: {now:%Y-%m-%d %H:%M:%S} · 답변 모델: {model} (두 방식 동일)",
        f"- 검색: {config.SEARCH_TYPE} · TOP_K={config.TOP_K} · 청크 {config.CHUNK_SIZE}/{config.CHUNK_OVERLAP}",
        "- 정답 키워드 일치는 자동 표시이며, 최종 판정은 '사람 판정' 칸에 직접 적는다.",
        "",
        "## 요약",
        "",
        "| # | 질문 | 정답 키워드 (RAG 없이 / RAG) | 근거 제시 (없이 / RAG) | 모른다고 답함 (없이 / RAG) | 사람 판정 |",
        "|---|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(
            f"| {r['n']} | {r['question']} | {r['plain_check']['accurate']} / {r['rag_check']['accurate']} "
            f"| 불가 / {'예 (' + str(len(r['sources'])) + '건)' if r['sources'] else '없음'} "
            f"| {r['plain_check']['unknown']} / {r['rag_check']['unknown']} |  |"
        )

    for r in rows:
        lines += [
            "",
            f"## {r['n']}. {r['title']}",
            "",
            f"**질문** {r['question']}",
            "",
            f"**문서로 확인한 정답** {r['truth']}",
            "",
            "### RAG 없이",
            "",
            r["plain"].strip(),
            "",
            "### RAG 사용",
            "",
            r["rag"].strip(),
            "",
            "**인용된 근거**",
            "",
            *(f"- {s}" for s in r["sources"]),
            *([] if r["sources"] else ["- 없음"]),
            "",
            "**차이 (사람이 작성)**",
            "",
            "- ",
        ]
    return "\n".join(lines) + "\n"


def main() -> None:
    now = datetime.now()
    rows = run()
    OUTPUT_DIR.mkdir(exist_ok=True)
    path = output_path(now)
    path.write_text(to_markdown(rows, now), encoding="utf-8")
    print(f"\n완료: {len(rows)}개 질문 → {path}")


if __name__ == "__main__":
    main()
