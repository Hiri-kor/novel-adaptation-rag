"""한국어 위키백과 API 호출. step8_wiki_api.py의 request_wikipedia를 모듈로 옮긴 것.

NF2006: User-Agent에 연락처를 넣고, 429면 Retry-After만큼 기다렸다 재시도하며,
        요청 사이에 간격을 둔다.
"""

import os
import time

import requests
from dotenv import load_dotenv

load_dotenv()

API_URL = "https://ko.wikipedia.org/w/api.php"
CONTACT = os.getenv("WIKI_CONTACT", "").strip()
USER_AGENT = (
    f"NovelLab/0.1 ({CONTACT}) python-requests" if CONTACT
    else "NovelLab/0.1 python-requests"
)
MIN_INTERVAL = 0.5  # 초. 요청 사이 최소 간격

_last_call = 0.0


def check_user_agent() -> None:
    if not CONTACT:
        print("[안내] WIKI_CONTACT가 없어 분당 요청 수가 크게 제한됩니다. .env에 연락처를 넣으세요.")
    try:
        USER_AGENT.encode("latin-1")
    except UnicodeEncodeError:
        raise SystemExit("WIKI_CONTACT에 한글이 들어 있습니다. 영문 이메일이나 URL로 바꿔 주세요.")


def request_wikipedia(params: dict, max_retries: int = 4) -> dict:
    global _last_call
    params = {"format": "json", "formatversion": 2, **params}
    wait = 2.0
    for attempt in range(1, max_retries + 1):
        gap = time.time() - _last_call
        if gap < MIN_INTERVAL:
            time.sleep(MIN_INTERVAL - gap)
        _last_call = time.time()

        response = requests.get(
            API_URL, params=params, headers={"User-Agent": USER_AGENT}, timeout=20
        )
        if response.status_code == 200:
            return response.json()
        if response.status_code == 429:
            retry_after = float(response.headers.get("Retry-After") or wait)
            print(f"[429] {retry_after:.0f}초 기다린 뒤 다시 요청합니다 ({attempt}/{max_retries})")
            time.sleep(retry_after)
            wait *= 2
            continue
        response.raise_for_status()
    raise RuntimeError("요청 제한이 계속되어 실패했습니다. 잠시 뒤 다시 실행해 주세요.")


SPARQL_URL = "https://query.wikidata.org/sparql"


def sparql(query: str, max_retries: int = 4) -> list[dict]:
    """Wikidata SPARQL. 쿼리가 길어 GET 대신 POST로 보낸다."""
    wait = 5.0
    for attempt in range(1, max_retries + 1):
        response = requests.post(
            SPARQL_URL,
            data={"query": query},
            headers={"User-Agent": USER_AGENT, "Accept": "application/sparql-results+json"},
            timeout=60,
        )
        if response.status_code == 200:
            return response.json()["results"]["bindings"]
        if response.status_code in (429, 503):
            retry_after = float(response.headers.get("Retry-After") or wait)
            print(f"[{response.status_code}] {retry_after:.0f}초 뒤 재시도 ({attempt}/{max_retries})")
            time.sleep(retry_after)
            wait *= 2
            continue
        response.raise_for_status()
    raise RuntimeError("Wikidata 요청이 계속 실패했습니다. 잠시 뒤 다시 실행해 주세요.")


def query_all(params: dict) -> list[dict]:
    """continue 토큰을 따라가며 query 결과를 모두 모은다."""
    results, cont = [], {}
    while True:
        data = request_wikipedia({**params, **cont})
        results.append(data.get("query", {}))
        if "continue" not in data:
            return results
        cont = data["continue"]
