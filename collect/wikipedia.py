"""외부 문서 출처: 한국어 위키백과. step8의 search() / fetch_page()를 옮긴 것.

다른 출처(PDF, 제공 문서 묶음)를 붙일 때는 같은 모양의 search()/fetch_page()를 가진
모듈을 하나 더 만들면 수집 파이프라인은 바꾸지 않아도 된다.
"""

import html
import re

from data_prep.wiki_client import request_wikipedia

SOURCE_KIND = "위키백과"


def search(query: str, limit: int = 5) -> list[dict]:
    """검색어 → 후보 [{page_id, title, snippet}]. 본문은 받지 않는다."""
    data = request_wikipedia({
        "action": "query", "list": "search", "srsearch": query,
        "srlimit": limit, "srnamespace": 0,
    })
    return [
        {
            "page_id": str(hit["pageid"]),
            "title": hit["title"],
            "snippet": html.unescape(re.sub(r"<[^>]+>", "", hit.get("snippet", ""))),
        }
        for hit in data.get("query", {}).get("search", [])
    ]


def fetch_page(title: str) -> dict | None:
    """문서 제목 → {page_id, title, url, text}. 없으면 None."""
    data = request_wikipedia({
        "action": "query", "titles": title, "prop": "extracts|info",
        "explaintext": 1, "inprop": "url", "redirects": 1,
    })
    pages = data.get("query", {}).get("pages", [])
    if not pages or pages[0].get("missing"):
        return None
    page = pages[0]
    return {
        "page_id": str(page["pageid"]),
        "title": page["title"],
        "url": page["fullurl"],
        "text": page.get("extract", ""),
    }
