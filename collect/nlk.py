"""외부 문서 출처 3: 국립중앙도서관 ISBN 서지정보 (공공데이터).  F2016 · NF2006 · NF2007

소설의 한국어판 판본(제목·저작자·출판사·발행일·ISBN)을 찾아 "한국어 출간 정보" 문서 1건으로 만든다.
위키백과에는 번역본 정보가 거의 없어 "번역본 출판사는?" 같은 질문에 답하지 못했다.

이용 조건 (NF2007)
    판본의 사실 정보(제목·저작자·출판사·발행일·ISBN)만 쓴다. 출판사가 작성한 책 소개·요약 필드는
    저작물일 수 있어 쓰지 않는다. 근거에는 "국립중앙도서관 ISBN 서지정보"를 출처로 표시한다.

인증키: .env의 NL_KEY (국립중앙도서관 Open API 인증키). 없으면 이 출처는 건너뛴다.

실행:
    python -m collect.nlk "쥬라기 공원 (소설)"     # 걸러진 판본과 만들어질 문서 출력 (색인하지 않음)
"""

import html
import os
import re
import sys

from dotenv import load_dotenv

load_dotenv()

SOURCE_KIND = "국립중앙도서관"
API_URL = "https://seoji.nl.go.kr/landingPage/SearchApi.do"
SITE_URL = "https://seoji.nl.go.kr"
MAX_EDITIONS = 20
LITERATURE = "8"  # 한국십진분류(KDC) 8 = 문학


def has_key() -> bool:
    return bool(os.environ.get("NL_KEY"))


def search(title: str, page_size: int = 50) -> list[dict]:
    """본표제로 검색. 요청 간격·재시도는 collect.papers와 같은 규칙을 쓴다 (NF2006)."""
    from collect.papers import _get

    response = _get(API_URL, {"cert_key": os.environ["NL_KEY"], "result_style": "json",
                              "page_no": 1, "page_size": page_size, "title": title})
    response.raise_for_status()
    return response.json().get("docs", [])


def _norm(text: str) -> str:
    """공백을 뺀다. '쥬라기공원'과 '쥬라기 공원'을 같게 본다."""
    return re.sub(r"\s", "", text or "")


def base_title(item: dict) -> str:
    """'쥬라기 공원 (소설)' → '쥬라기 공원'"""
    return re.sub(r"\s*\([^)]*\)$", "", item["title"]).strip()


def is_edition(item: dict, doc: dict) -> bool:
    """이 소설의 한국어판인가.

    제목: 소설 제목으로 시작하고, 뒤에는 권 번호(1, 2, 상, 하)나 부제(:)만 올 수 있다.
          '쥬라기 공원의 과학', '쥬라기공원 무비 도감' 같은 관련 도서를 거른다.
    저작자: 작가를 알면 저작자에 작가 이름이 있어야 한다. 모르면 문학(KDC 8) 분류만 인정한다.
    """
    base = _norm(base_title(item))
    title = _norm(doc.get("TITLE", ""))
    if not title.startswith(base):
        return False
    rest = title[len(base):]
    if rest and not re.fullmatch(r"\d+권?|[상중하]|[(\[].*|:.*", rest):
        return False
    author = item.get("author")
    if author:
        credit = _norm(doc.get("AUTHOR", ""))
        # "하퍼 리 원작; 프레드 포드햄 지음"은 그래픽노블 같은 각색본이다. 소설의 판본이 아니다.
        return _norm(author) in credit and _norm(author) + "원작" not in credit
    return str(doc.get("KDC") or doc.get("SUBJECT") or "").startswith(LITERATURE)


def _clean(text: str | None) -> str:
    """'D&amp;C 미디어' → 'D&C 미디어'"""
    return html.unescape(text or "").strip()


def _date(doc: dict) -> str:
    raw = doc.get("REAL_PUBLISH_DATE") or doc.get("PUBLISH_PREDATE") or ""
    return f"{raw[:4]}-{raw[4:6]}-{raw[6:8]}" if re.fullmatch(r"\d{8}", raw) else "발행일 미상"


def editions(item: dict) -> list[dict]:
    seen, out = set(), []
    for doc in search(base_title(item)):
        isbn = doc.get("EA_ISBN") or doc.get("SET_ISBN")
        if not isbn or isbn in seen or not is_edition(item, doc):
            continue
        seen.add(isbn)
        out.append({"title": _clean(doc.get("TITLE")), "author": _clean(doc.get("AUTHOR")),
                    "publisher": _clean(doc.get("PUBLISHER")), "date": _date(doc), "isbn": isbn})
    out.sort(key=lambda e: e["date"])
    return out[:MAX_EDITIONS]


def bib_page(item: dict) -> dict | None:
    """한국어판 목록 → collect.pipeline이 색인할 문서 {page_id, title, url, text}. 판본이 없으면 None.

    판본을 못 찾았다고 "한국어판이 없다"는 문서를 만들지 않는다. 검색 누락을 사실처럼 근거로 쓰게 되기 때문이다.
    """
    found = editions(item)
    if not found:
        return None
    base = base_title(item)
    # 원작국 필드가 비어 있는 소설이 많아, 판본 저작자에 번역 표기가 있는지로 번역본인지 판단한다.
    translated = any(re.search(r"옮김|옮긴이|역자|번역|편역|\s역\b", e["author"]) for e in found)
    lines = [f"「{base}」의 한국어 출간 정보 (출처: 국립중앙도서관 ISBN 서지정보)",
             f"국립중앙도서관 ISBN 서지정보에서 「{base}」의 한국어판 {len(found)}종이 확인된다."
             + (" 번역본이며, 저작자 항목의 '옮김', '역', '역자', '번역' 뒤 이름이 번역자다." if translated else ""),
             ""]
    for e in found:
        lines.append(f"- 『{e['title']}』 · 저작자: {e['author']} · 출판사: {e['publisher']} · "
                     f"발행일: {e['date']} · ISBN {e['isbn']}")
    return {"page_id": f"nlk-{item['id']}", "title": f"{base} 한국어 출간 정보",
            "url": SITE_URL, "text": "\n".join(lines)}


def main() -> None:
    from data_prep.novels import load_items

    if not has_key():
        sys.exit(".env에 NL_KEY(국립중앙도서관 인증키)가 없습니다.")
    if len(sys.argv) < 2:
        sys.exit('사용법: python -m collect.nlk "소설 제목"')
    item = next((it for it in load_items() if it["title"] == sys.argv[1]), None)
    if not item:
        sys.exit(f"'{sys.argv[1]}'을(를) novels.json에서 찾지 못했습니다.")
    page = bib_page(item)
    print(page["text"] if page else "한국어판을 찾지 못했습니다. (문서를 만들지 않음)")


if __name__ == "__main__":
    main()
