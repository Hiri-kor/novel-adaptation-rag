"""답변 모델 비교 — 같은 근거를 여러 모델에 주고 근거 해석 능력을 비교한다.

실행 (novel-lab 폴더에서):
    python -m evaluate.compare_models --set claude   # Claude 5개 설정 (약 130회 호출, 약 3,700크레딧)
    python -m evaluate.compare_models --set gpt      # GMS GPT 후보 (약 110회 호출, 약 1,450크레딧)
    python -m evaluate.compare_models --dry-run      # 질문·근거만 확인하고 모델은 부르지 않음

바꾸는 것은 답변 단계(프롬프트 3)뿐이다. 질문마다 근거 목록을 한 번만 뽑아(rag.graph.retrieve)
모든 모델에 같은 프롬프트를 준다. 그래서 차이는 "검색"이 아니라 "근거를 읽는 능력"에서 나온다.
응답 시간을 공정하게 재려고 호출은 하나씩 차례로 보낸다.

Claude의 서버 측 fallback(거절 시 다른 모델로 넘김)은 켜지 않는다. 다른 모델의 답이 섞이면 비교가 무너진다.
거절(stop_reason == "refusal")은 그대로 기록한다.

결과: docs/model_comparison_날짜_시각.md (요약·질문별 답변) + 같은 이름의 .json (원자료)
"""

import json
import sys
import time
from datetime import datetime

import anthropic

import config
from collect.pipeline import collect_for_question
from data_prep.novels import load_items
from rag.graph import NEGATIVE, build_context, cited_sources, retrieve
from rag.llm import get_chat, get_claude
from rag.prompts import ANSWER_PROMPT

# (소설, 질문, 정답 키워드, 문서로 확인한 정답). 키워드가 비면 "문서에 없는 질문" — 모른다고 답해야 정답.
QUESTIONS = [
    ("쥬라기 공원 (소설)", "공룡이 탈출한 원인은 소설과 영화에서 어떻게 다른가?", ["착오", "안전통제"],
     "영화: 네드리가 안전통제장치를 꺼서 탈출. 소설: 시작하자마자 탈출, 네드리의 행동은 일련의 착오 중 하나."),
    ("일본 침몰", "주인공 오노데라의 출신지는 원작과 2006년 영화에서 어떻게 다른가?", ["고베", "아이즈"],
     "원작: 고베시. 2006년 영화: 아이즈 지방 양조장의 아들."),
    ("위대한 유산 (소설)", "1998년 영화판은 원작과 시대·공간 배경이 어떻게 다른가?", ["런던", "뉴욕"],
     "원작: 1812~1827년 런던. 1998년 영화: 1990년대 뉴욕."),
    ("쥬라기 공원 (소설)", "작가 마이클 크라이튼의 다른 대표작은?", ["안드로메다"],
     "《안드로메다 스트레인》, 《스피어》, 《콩고》, 《타임라인》 등 (작가 문서)."),
    ("쥬라기 공원 (소설)", "이 소설 원서 초판의 첫 인쇄 부수는 몇 부였나?", [],
     "어느 문서에도 없음 → '확인되지 않음'이 정답."),
    ("쥬라기 공원 (소설)", "이 소설의 한국어 번역본 출판사는?", ["김영사"],
     "김영사 (국립중앙도서관 ISBN 서지정보)."),
    ("채식주의자 (소설)", "주인공 영혜가 고기를 거부하는 것은 연구자들에게 어떤 의미로 해석되나?", ["저항"],
     "가부장제·폭력에 대한 저항, 여성 주체성 등 (논문 PDF)."),
    ("우리들의 행복한 시간", "원작 소설과 영화에서 주인공 유정의 설정은 어떻게 다른가?", ["교수"],
     "원작: 세 번 자살을 시도한 서른 살 대학교수. 영화: 부유한 가정의 대학교수, 사촌에게 당한 상처 (원작·영화 문서)."),
]

# (표시 이름, 종류, 모델, effort, 반복 수). 크레딧은 GMS 목록 기준(요청 1회당). --set 으로 고른다.
CLAUDE_SET = [
    ("gpt-5.4-mini (현재)", "openai", "gpt-5.4-mini", None, 3),
    ("Claude Haiku 5.5", "claude", "claude-haiku-5-5", "medium", 3),
    ("Claude Sonnet 5.5", "claude", "claude-sonnet-5-5", "high", 3),
    ("Claude Opus 5.5 · low", "claude", "claude-opus-5-5", "low", 3),
    ("Claude Opus 5.5 · medium", "claude", "claude-opus-5-5", "medium", 3),
    ("Claude Fable 5.1 · low", "claude", "claude-fable-5-1", "low", 1),
]  # 약 3,700크레딧 (10-22 실험)

GPT_SET = [
    ("gpt-5.4-mini (당시 현재)", "openai", "gpt-5.4-mini", None, 1),   # 14크레딧
    ("gpt-6-luna", "openai", "gpt-6-luna", None, 3),              # 1크레딧
    ("gpt-5.6-luna", "openai", "gpt-5.6-luna", None, 3),          # 3크레딧
    ("gpt-6.1-sol", "openai", "gpt-6.1-sol", None, 3),            # 20크레딧
    ("gpt-5.6-terra", "openai", "gpt-5.6-terra", None, 3),        # 25크레딧
    ("gpt-6-sol", "openai", "gpt-6-sol", None, 1),                # 20크레딧
]  # 약 1,450크레딧

MODEL_SETS = {"claude": CLAUDE_SET, "gpt": GPT_SET}


def call(kind: str, model: str, effort: str | None, prompt: str) -> dict:
    """모델 1회 호출 → {text, seconds, stop, tokens, error}"""
    start = time.time()
    try:
        if kind == "openai":
            text = get_chat(model).invoke(prompt).content
            return {"text": text, "seconds": time.time() - start, "stop": "end_turn", "tokens": None, "error": None}
        r = get_claude().messages.create(
            model=model, max_tokens=16000, output_config={"effort": effort},
            messages=[{"role": "user", "content": prompt}],
        )
        text = "".join(b.text for b in r.content if b.type == "text")
        return {"text": text, "seconds": time.time() - start, "stop": r.stop_reason,
                "tokens": [r.usage.input_tokens, r.usage.output_tokens], "error": None}
    except anthropic.RateLimitError as e:
        return {"text": "", "seconds": time.time() - start, "stop": None, "tokens": None, "error": f"429 {e.message}"[:200]}
    except anthropic.APIStatusError as e:
        return {"text": "", "seconds": time.time() - start, "stop": None, "tokens": None, "error": f"{e.status_code} {e.message}"[:200]}
    except anthropic.APIConnectionError:
        return {"text": "", "seconds": time.time() - start, "stop": None, "tokens": None, "error": "연결 오류"}


def score(text: str, keywords: list[str], sources: list[dict]) -> dict:
    """자동 지표. 최종 판정은 사람이 원문을 근거와 대조해 '판정' 칸에 적는다."""
    unknown = bool(NEGATIVE.search(text))
    cited = [n for n, _ in cited_sources(text, sources)]
    return {
        "keywords": sum(k in text for k in keywords) if keywords else None,
        "unknown": unknown,
        "cited": cited,
        "has_cite": "[근거" in text,
    }


def main() -> None:
    dry = "--dry-run" in sys.argv
    set_name = sys.argv[sys.argv.index("--set") + 1] if "--set" in sys.argv else "claude"
    models = MODEL_SETS[set_name]
    items = {it["title"]: it for it in load_items()}
    cases = []
    for title, question, keywords, truth in QUESTIONS:
        item = items[title]
        collected = collect_for_question(item, question)
        sources = retrieve({"item": item, "question": question, "focus_doc_ids": collected.focus_doc_ids})["sources"]
        prompt = ANSWER_PROMPT.format(context=build_context(sources), item_title=item["title"], question=question)
        cases.append({"title": title, "question": question, "keywords": keywords, "truth": truth,
                      "sources": [{"n": n, "title": s["title"], "label": s["label"]} for n, s in enumerate(sources, 1)],
                      "_sources": sources, "prompt": prompt, "runs": {}})
        print(f"근거 {len(sources)}건 · {title} — {question}")
    if dry:
        return

    total = sum(r for *_, r in models) * len(cases)
    done = 0
    for name, kind, model, effort, repeat in models:
        for case in cases:
            runs = case["runs"].setdefault(name, [])
            for _ in range(repeat):
                result = call(kind, model, effort, case["prompt"])
                result.update(score(result["text"], case["keywords"], case["_sources"]))
                runs.append(result)
                done += 1
                print(f"[{done}/{total}] {name} · {case['title'][:12]} · {result['seconds']:.1f}s"
                      + (f" · 오류 {result['error']}" if result["error"] else ""), flush=True)

    now = datetime.now()
    base = config.ROOT / "docs" / f"model_comparison_{set_name}_{now:%Y%m%d_%H%M%S}"
    for case in cases:
        case.pop("_sources")
        case.pop("prompt")
    base.with_suffix(".json").write_text(
        json.dumps({"run_at": now.isoformat(timespec="seconds"), "set": set_name, "models": models, "cases": cases},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n원자료: {base.with_suffix('.json')}")


if __name__ == "__main__":
    main()
