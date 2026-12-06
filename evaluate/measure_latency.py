"""NF2001 응답 시간 측정 — 대표 질문 4개 × 5회를 수집 확인·검색·답변 단계별로 잰다.

실행 (novel-lab 폴더에서):
    python -m evaluate.measure_latency     # 약 20회 질문 (GMS 크레딧 약 100)

느린 요청이 어느 단계에서 느렸는지, GMS가 오류를 돌려줘 SDK가 다시 보낸 횟수는 몇 번인지 함께 기록한다 (설계문서 9.16).
결과: docs/test_runs/latency_날짜_시각.json
"""

import json
import logging
import statistics
import time
from datetime import datetime

import config
from collect.pipeline import collect_for_question
from data_prep.novels import load_items
from rag.graph import english_question, generate, retrieve

QUESTIONS = [
    ("일본 침몰", "주인공 오노데라의 출신지는 원작과 2006년 영화에서 어떻게 다른가?"),
    ("쥬라기 공원 (소설)", "공룡이 탈출한 원인은 소설과 영화에서 어떻게 다른가?"),   # 논문 PDF 있음 → 질문 번역 포함
    ("위대한 유산 (소설)", "1998년 영화판은 원작과 시대·공간 배경이 어떻게 다른가?"),
    ("채식주의자 (소설)", "주인공 영혜가 고기를 거부하는 것은 연구자들에게 어떤 의미로 해석되나?"),
]
ROUNDS = 5


class RetryCounter(logging.Handler):
    """openai SDK가 남기는 "Retrying request ..." 기록을 센다."""
    count = 0

    def emit(self, record: logging.LogRecord) -> None:
        if "Retrying" in record.getMessage():
            RetryCounter.count += 1


def main() -> None:
    logger = logging.getLogger("openai._base_client")
    logger.setLevel(logging.INFO)
    logger.addHandler(RetryCounter())

    items = {it["title"]: it for it in load_items()}
    rows = []
    for n in range(1, ROUNDS + 1):
        for title, question in QUESTIONS:
            item = items[title]
            english_question.cache_clear()   # 앱에서 처음 묻는 질문처럼 번역부터 잰다
            retries = RetryCounter.count
            t0 = time.time()
            collected = collect_for_question(item, question)
            t1 = time.time()
            state = retrieve({"item": item, "question": question, "focus_doc_ids": collected.focus_doc_ids})
            t2 = time.time()
            generate({"item": item, "question": question, **state})
            t3 = time.time()
            row = {"title": title, "round": n, "collect": round(t1 - t0, 1), "retrieve": round(t2 - t1, 1),
                   "answer": round(t3 - t2, 1), "total": round(t3 - t0, 1), "retries": RetryCounter.count - retries}
            rows.append(row)
            print(row, flush=True)

    totals = [r["total"] for r in rows]
    summary = {"n": len(totals), "median": statistics.median(totals), "mean": round(statistics.mean(totals), 1),
               "max": max(totals), "within_7s": sum(t <= 7 for t in totals),
               "retries": sum(r["retries"] for r in rows)}
    print(summary)
    out = config.ROOT / "docs" / "test_runs" / f"latency_{datetime.now():%Y%m%d_%H%M%S}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"answer_model": config.ANSWER_MODEL, "chat_timeout": config.CHAT_TIMEOUT,
                               "summary": summary, "rows": rows}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"저장: {out}")


if __name__ == "__main__":
    main()
