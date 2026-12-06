"""도메인(소설)에 묶인 부분. 항목 로드와 색인 텍스트 구성.  (F2001, NF2005)

다른 모듈은 이 파일의 load_items() / to_index_text() / item_label()만 쓴다.
도메인을 바꾸면 이 파일만 바꾼다.
"""

import json
import re

import config

# 메타데이터에 넣을 소개 길이(자). 길면 RAG 2 본문과 중복이 커진다.
SUMMARY_CHARS = 300


def load_items() -> list[dict]:
    if not config.NOVELS_JSON.exists():
        return []
    data = json.loads(config.NOVELS_JSON.read_text(encoding="utf-8"))
    return data["items"]


def item_label(item: dict) -> str:
    """선택 목록에 보일 이름. 예) 앵무새 죽이기 (1960)"""
    return f"{item['title']} ({item['year']})" if item.get("year") else item["title"]


def to_index_text(item: dict) -> str:
    """항목 1건 → 검색용 텍스트 1개.

    사용자가 무엇으로 소설을 찾을지 기준으로 속성을 고른다.
    제목·작가로 직접 찾고, 국가·연도·장르·줄거리로 조건 검색(F2011)이 걸리게 한다.
    """
    films = item.get("films", [])
    film_text = ", ".join(
        f"{f['title']}({f['year']})" if f.get("year") else f["title"] for f in films
    ) or "정보 없음"
    lines = [
        f"제목: {item['title']}",
        f"작가: {item.get('author') or '미상'}",
        f"출간연도: {item.get('year') or '미상'}",
        f"원작국: {item.get('country') or '미상'}",
        f"분류: {', '.join(item.get('genres', [])) or '없음'}",
        f"영화화 작품: {film_text}",
        f"첫 영화 개봉연도: {item.get('first_film_year') or '미상'}",
        # 도입부 전체는 RAG 2(외부 문서) 첫 청크와 겹치므로 짧게만 넣는다.
        f"소개: {short_summary(item.get('summary', ''))}",
    ]
    return "\n".join(lines)


def short_summary(text: str, limit: int = SUMMARY_CHARS) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


def rule_queries(item: dict, question: str) -> list[str]:
    """프롬프트 1과 별개로 코드로 정하는 검색어 (도메인 규칙).

    작가를 묻는 질문인데 모델이 []를 내는 경우가 있어, 작가 이름은 규칙으로 보장한다.
    """
    author = item.get("author")
    if author and (author in question or "작가" in question or "저자" in question):
        return [author]
    return []


COUNTRY_ALIASES = {"한국": "대한민국", "영국": "영국", "미국": "미국"}


def matches_conditions(item: dict, cond: dict) -> bool:
    """구조화된 조건(연도·국가·첫 영화 개봉연도)을 코드로 정확히 검사한다. (F2011)

    값이 없는 소설은 그 조건이 걸려 있으면 통과시키지 않는다. 확인되지 않는 것은 맞다고 하지 않는다.
    """
    def in_range(value, lo, hi) -> bool:
        if lo is None and hi is None:
            return True
        if value is None:
            return False
        return (lo is None or value >= lo) and (hi is None or value <= hi)

    if not in_range(item.get("year"), cond.get("year_min"), cond.get("year_max")):
        return False
    if not in_range(item.get("first_film_year"), cond.get("film_year_min"), cond.get("film_year_max")):
        return False

    country = cond.get("country")
    if country and not _country_matches(item, COUNTRY_ALIASES.get(country, country)):
        return False
    return True


def _country_matches(item: dict, country: str) -> bool:
    """원작국 필드가 있으면 그것만 본다. 없을 때만 '국가가 소설을 수식하는' 분류를 찾는다.

    '일본을 배경으로 한 소설'(게이샤의 추억, 미국 소설)이나 도입부의 '미국 영어:' 표기
    (해리 포터, 영국 소설)처럼 국가 이름이 나오기만 하는 경우는 인정하지 않는다.
    """
    if item.get("country"):
        return item["country"] == country
    pattern = re.compile(rf"^{re.escape(country)}(의)? (.+ )?소설$")
    return any(pattern.match(g) and "배경" not in g for g in item.get("genres", []))


def condition_label(cond: dict) -> str:
    """화면에 보여 줄 해석 결과. 예) 1990~1999년 출간 · 미국 · 과학 소설"""
    parts = []
    lo, hi = cond.get("year_min"), cond.get("year_max")
    if lo or hi:
        parts.append(f"{lo or ''}~{hi or ''}년 출간")
    if cond.get("country"):
        parts.append(cond["country"])
    flo, fhi = cond.get("film_year_min"), cond.get("film_year_max")
    if flo or fhi:
        parts.append(f"첫 영화 {flo or ''}~{fhi or ''}년")
    if cond.get("keywords"):
        parts.append(str(cond["keywords"]))
    return " · ".join(parts) or "조건 없음"
