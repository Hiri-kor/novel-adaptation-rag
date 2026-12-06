"""항목 메타데이터 수집 → data/novels.json  (F2001 준비 단계)

실행 (novel-lab 폴더에서):
    python -m data_prep.build_novels

흐름
    ① config.SOURCE_CATEGORIES 분류의 문서, Wikidata에서 영화의 원작인 소설,
       「○○의 소설을 바탕으로 한 영화」 분류 영화 문서의 {{원작}} 틀이 가리키는 소설을 합집합으로 모은다
    ② 문서 크기가 MIN_DOC_BYTES 미만이면 제외한다(한국어 영화 문서가 있으면 MIN_DOC_BYTES_WITH_FILM부터 인정).
       분류 밖에서 찾은 문서는 분류에 '소설'(영화 분류 제외)이 있어야 한다
       원작국이 빈 소설은 Wikidata 원산지(P495)로 채운다
    ③ 분류·도입부를 받아 작가·연도·국가·장르를 정리한다
    ④ 분류에서 작가를 못 찾은 문서만 정보상자(wikitext 0절)를 따로 읽는다
    ⑤ Wikidata에서 각 소설을 원작으로 한 영화(제목·개봉연도·위키 문서)를 붙인다
"""

import json
import re
from datetime import date

import config
from data_prep.wiki_client import check_user_agent, query_all, request_wikipedia, sparql

COUNTRY_BY_CATEGORY = {
    "영화화된 미국 소설": "미국",
    "영화화된 영국 소설": "영국",
    "영화화된 일본 소설": "일본",
    "영화화된 스웨덴 소설": "스웨덴",
    "영화화된 캐나다 소설": "캐나다",
}
# "X의 소설" 분류에서 X가 작가가 아니라 나라·시대인 경우
NOT_AUTHOR = re.compile(
    r"(미국|영국|일본|대한민국|한국|중국|프랑스|독일|러시아|이탈리아|스페인|캐나다|스웨덴|"
    r"오스트레일리아|아일랜드|체코|오스트리아|소련|조선|나라|왕조|시대|세기)$"
)
YEAR_CATEGORY = re.compile(r"^(\d{4})년 (소설|책)$")
AUTHOR_CATEGORY = re.compile(r"^(.+?)의 (장편 |단편 )?소설$")
INFOBOX_AUTHOR = re.compile(r"^\s*\|\s*(저자|작가|지은이)\s*=\s*(.+)$", re.MULTILINE)
INFOBOX_YEAR = re.compile(r"^\s*\|\s*(발행일|출판일|출간일|발표일)\s*=.*?(\d{4})", re.MULTILINE)


def chunks(items: list, size: int):
    for i in range(0, len(items), size):
        yield items[i:i + size]


def strip_wikilinks(text: str) -> str:
    text = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]+)\]\]", r"\1", text)  # [[a|b]] → b
    text = re.sub(r"<[^>]+>|\{\{[^}]*\}\}", "", text)               # 태그·틀 제거
    return text.strip(" ,")


# ── ① 분류 + Wikidata → 후보 문서 ──────────────────────────────────
WIKIDATA_NOVELS = """
SELECT DISTINCT ?title WHERE {
  VALUES ?form { %s }
  { ?work wdt:P7937 ?form } UNION { ?work wdt:P31 ?form }
  ?film wdt:P144 ?work ; wdt:P31/wdt:P279* wd:Q11424 .
  ?ko schema:about ?work ; schema:isPartOf <https://ko.wikipedia.org/> ; schema:name ?title .
}
"""


def collect_candidates() -> dict[str, set[str]]:
    """제목 → 이 문서를 찾은 출처(분류 이름 또는 WIKIDATA_SOURCE) 집합"""
    found: dict[str, set[str]] = {}
    for category in config.SOURCE_CATEGORIES:
        pages = query_all({
            "action": "query", "list": "categorymembers",
            "cmtitle": f"분류:{category}", "cmnamespace": 0, "cmlimit": 500,
        })
        titles = [m["title"] for q in pages for m in q.get("categorymembers", [])]
        print(f"  분류:{category} — {len(titles)}건")
        for title in titles:
            found.setdefault(title, set()).add(category)

    forms = " ".join(f"wd:{q}" for q in config.WIKIDATA_NOVEL_FORMS)
    titles = {row["title"]["value"] for row in sparql(WIKIDATA_NOVELS % forms)}
    print(f"  {config.WIKIDATA_SOURCE} — {len(titles)}건 (분류에 없던 것 {len(titles - set(found))}건)")
    for title in titles:
        found.setdefault(title, set()).add(config.WIKIDATA_SOURCE)

    reverse = reverse_from_films()
    print(f"  {config.REVERSE_SOURCE} — {len(reverse)}건 (앞의 두 출처에 없던 것 {len(set(reverse) - set(found))}건)")
    for title in reverse:
        found.setdefault(title, set()).add(config.REVERSE_SOURCE)
    return found


ORIGINAL_TEMPLATE = re.compile(r"\{\{\s*원작\s*\|([^{}]*)\}\}")
REVERSE_FILMS: dict[str, set[str]] = {}  # 역추적한 소설 제목 → 그 소설을 원작으로 한 영화 문서 제목
REVERSE_COUNTRY: dict[str, str] = {}     # 역추적한 소설 제목 → 영화 분류 이름의 나라 (「대한민국의 소설을 …」)


def reverse_from_films() -> dict[str, set[str]]:
    """「○○의 소설을 바탕으로 한 영화」 분류의 영화 문서 → {{원작|작가|소설|[[제목]]}} 틀의 소설 링크.

    정보상자 '원작' 칸은 작가 문서로 연결된 경우가 많아 쓰지 않고, 형식이 '소설'인 {{원작}} 틀의
    제목 링크만 쓴다. 결과는 REVERSE_FILMS에도 남겨 소설의 영화 목록을 보충한다(⑤).
    """
    search = request_wikipedia({"action": "query", "list": "search", "srsearch": "intitle:소설을 바탕으로 한 영화",
                                "srnamespace": 14, "srlimit": 100})
    categories = [h["title"].removeprefix("분류:") for h in search["query"]["search"]
                  if re.fullmatch(config.FILM_CATEGORY_PATTERN, h["title"].removeprefix("분류:"))]
    films: set[str] = set()
    film_country: dict[str, str] = {}
    for category in categories:
        country = category.split("의 ")[0]
        for q in query_all({"action": "query", "list": "categorymembers", "cmtitle": f"분류:{category}",
                            "cmnamespace": 0, "cmlimit": 500}):
            for m in q.get("categorymembers", []):
                films.add(m["title"])
                film_country.setdefault(m["title"], COUNTRY_NAMES.get(country, country))
    print(f"  영화 분류 {len(categories)}개 · 영화 문서 {len(films)}건에서 {{{{원작}}}} 틀 읽는 중")
    for batch in chunks(sorted(films), 50):
        for q in query_all({"action": "query", "titles": "|".join(batch), "prop": "revisions",
                            "rvprop": "content", "rvslots": "main"}):
            for page in q.get("pages", []):
                text = page.get("revisions", [{}])[0].get("slots", {}).get("main", {}).get("content", "")
                for m in ORIGINAL_TEMPLATE.finditer(text):
                    args = [a.strip() for a in m.group(1).split("|")]
                    link = re.search(r"\[\[([^\]|#]+)", "|".join(args[2:])) if len(args) >= 3 else None
                    if link and "소설" in args[1]:
                        novel = link.group(1).strip()
                        REVERSE_FILMS.setdefault(novel, set()).add(page["title"])
                        REVERSE_COUNTRY.setdefault(novel, film_country[page["title"]])
    return REVERSE_FILMS


def is_novel_page(d: dict, sources: set[str]) -> bool:
    """Wikidata나 영화 역추적으로만 찾은 문서는 위키 분류에 소설임을 보이는 분류가 있어야 한다.

    Wikidata의 형식(P7937) 표기만 믿으면 「길가메시 서사시」 같은 서사시·설화집이 섞였다.
    '소설을 바탕으로 한 영화'처럼 영화 문서에 붙는 분류는 소설의 근거로 치지 않는다.
    영화화된 소설 분류로 찾은 문서는 분류 자체가 소설임을 보장한다.
    """
    if sources - {config.WIKIDATA_SOURCE, config.REVERSE_SOURCE}:
        return True
    return any("소설" in c and "영화" not in c for c in d["categories"])


# ── ② ③ 문서 정보 ──────────────────────────────────────────────────
def fetch_details(titles: list[str]) -> dict[str, dict]:
    details: dict[str, dict] = {}
    for batch in chunks(titles, 20):  # extracts는 한 번에 최대 20건
        for q in query_all({
            "action": "query", "titles": "|".join(batch),
            "prop": "info|categories|extracts", "inprop": "url",
            "cllimit": "max", "clshow": "!hidden",
            "exintro": 1, "explaintext": 1, "exlimit": 20,
        }):
            for page in q.get("pages", []):
                if page.get("missing"):
                    continue
                d = details.setdefault(page["title"], {"categories": []})
                d.setdefault("page_id", page["pageid"])
                d.setdefault("url", page.get("fullurl"))
                d.setdefault("length", page.get("length", 0))
                if page.get("extract"):
                    d["intro"] = page["extract"]
                d["categories"] += [c["title"].removeprefix("분류:") for c in page.get("categories", [])]
    return details


def infobox(title: str) -> tuple[str | None, int | None]:
    data = request_wikipedia({"action": "parse", "page": title, "prop": "wikitext", "section": 0})
    wikitext = data.get("parse", {}).get("wikitext", "")
    author = INFOBOX_AUTHOR.search(wikitext)
    year = INFOBOX_YEAR.search(wikitext)
    return (
        strip_wikilinks(author.group(2)) or None if author else None,
        int(year.group(2)) if year else None,
    )


def to_record(title: str, d: dict, source_categories: set[str]) -> dict:
    cats = d["categories"]

    years = [int(m.group(1)) for c in cats if (m := YEAR_CATEGORY.match(c))]
    authors = [
        m.group(1) for c in cats
        if (m := AUTHOR_CATEGORY.match(c)) and not NOT_AUTHOR.search(m.group(1))
        and not c.endswith("주의 소설")  # 실존주의·사실주의 소설 등은 작가가 아니라 사조
    ]
    # 분류가 둘 이상이면(예: 영화화된 미국 소설 + 캐나다 소설) config 순서로 정한다. 집합 순서는 실행마다 달라진다.
    country = next((COUNTRY_BY_CATEGORY[c] for c in config.SOURCE_CATEGORIES
                    if c in source_categories and c in COUNTRY_BY_CATEGORY), None)
    genres = [
        c for c in cats
        if ("소설" in c or "소재로 한" in c)
        and not YEAR_CATEGORY.match(c)
        and not c.startswith("영화화된")
        and not (AUTHOR_CATEGORY.match(c) and c.split("의 ")[0] in authors)
    ]
    return {
        "id": str(d["page_id"]),
        "title": title,
        "author": authors[0] if authors else None,
        "year": min(years) if years else None,
        "country": country,
        "genres": genres,
        "summary": d.get("intro", ""),
        "url": d["url"],
        "doc_bytes": d["length"],
        "found_by": sorted(source_categories),  # 이 소설을 찾은 출처 (NF2007 수집 기준 기록)
    }


# ── 원작국 보강 (Wikidata P495 원산지) ──────────────────────────────
COUNTRY_QUERY = """
SELECT ?title ?countryLabel WHERE {
  VALUES ?title { %s }
  ?ko schema:name ?title ; schema:isPartOf <https://ko.wikipedia.org/> ; schema:about ?work .
  ?work wdt:P495 ?country .
  SERVICE wikibase:label { bd:serviceParam wikibase:language "ko". }
}
"""
# Wikidata의 옛 국가명 → 조건 탐색(F2011)에서 사용자가 쓰는 이름
COUNTRY_NAMES = {
    "미합중국": "미국", "그레이트브리튼 아일랜드 연합왕국": "영국", "그레이트브리튼 왕국": "영국",
    "잉글랜드": "영국", "스코틀랜드": "영국", "잉글랜드 왕국": "영국", "러시아 제국": "러시아",
    "일본 제국": "일본", "독일 제국": "독일", "서독": "독일", "바이마르 공화국": "독일",
    "프랑스 제3공화국": "프랑스", "프랑스 제2제국": "프랑스", "프랑스 왕국": "프랑스",
    "한국": "대한민국", "일제강점기": "대한민국", "조선": "대한민국",  # 김동인·현진건 등 한국 근대 소설
    "중화인민공화국": "중국", "중화민국": "중국",
}


def fetch_countries(titles: list[str]) -> dict[str, str]:
    """소설 제목 → 원작국. 분류로 원작국을 못 정한 소설에만 쓴다. 나라가 여럿이면 첫 번째."""
    countries: dict[str, str] = {}
    for batch in chunks(titles, 100):
        values = " ".join('"{}"@ko'.format(t.replace("\\", "\\\\").replace('"', '\\"')) for t in batch)
        for row in sparql(COUNTRY_QUERY % values):
            name = row.get("countryLabel", {}).get("value", "")
            if name and not re.fullmatch(r"Q\d+", name):  # 한국어 이름이 없으면 Q번호가 온다
                countries.setdefault(row["title"]["value"], COUNTRY_NAMES.get(name, name))
    return countries


# ── ⑤ 영화화 작품 (Wikidata: 영화 --P144 원작--> 소설) ───────────────
FILM_QUERY = """
SELECT ?novelTitle ?film ?filmLabel ?filmTitle (MIN(YEAR(?d)) AS ?year) WHERE {
  VALUES ?novelTitle { %s }
  ?na schema:name ?novelTitle ; schema:isPartOf <https://ko.wikipedia.org/> ; schema:about ?novel .
  ?film wdt:P144 ?novel ; wdt:P31/wdt:P279* wd:Q11424 .
  OPTIONAL { ?film wdt:P577 ?d }
  OPTIONAL { ?fa schema:about ?film ; schema:isPartOf <https://ko.wikipedia.org/> ; schema:name ?filmTitle . }
  SERVICE wikibase:label { bd:serviceParam wikibase:language "ko,en". }
} GROUP BY ?novelTitle ?film ?filmLabel ?filmTitle
"""


def fetch_films(titles: list[str]) -> dict[str, list[dict]]:
    """소설 제목 → [{title, year, wiki_title, wikidata}]. wiki_title이 있으면 RAG 2 수집 대상."""
    films: dict[str, dict[str, dict]] = {}
    for batch in chunks(titles, 100):
        values = " ".join('"{}"@ko'.format(t.replace("\\", "\\\\").replace('"', '\\"')) for t in batch)
        for row in sparql(FILM_QUERY % values):
            novel = row["novelTitle"]["value"]
            qid = row["film"]["value"].rsplit("/", 1)[-1]
            film = films.setdefault(novel, {}).setdefault(qid, {
                "title": row.get("filmTitle", row.get("filmLabel", {})).get("value", qid),
                "year": None,
                "wiki_title": row.get("filmTitle", {}).get("value"),
                "wikidata": qid,
            })
            if "year" in row:
                year = int(row["year"]["value"])
                film["year"] = min(film["year"] or year, year)
    return {
        novel: sorted(by_qid.values(), key=lambda f: f["year"] or 9999)
        for novel, by_qid in films.items()
    }


def main() -> None:
    check_user_agent()

    print("① 분류에서 후보 수집")
    candidates = collect_candidates()
    print(f"   합집합 {len(candidates)}건")

    print("② ③ 문서 정보 수집")
    details = fetch_details(sorted(candidates))
    kept = {t: d for t, d in details.items() if d["length"] >= config.MIN_DOC_BYTES}
    # 1000~1500바이트는 한국어 위키 영화 문서가 있을 때만 인정한다. 영화 문서가 근거를 보탠다.
    short = [t for t, d in details.items() if config.MIN_DOC_BYTES_WITH_FILM <= d["length"] < config.MIN_DOC_BYTES]
    short_films = fetch_films(short)
    with_film = [t for t in short
                 if t in REVERSE_FILMS or any(f["wiki_title"] for f in short_films.get(t, []))]
    kept |= {t: details[t] for t in with_film}
    print(f"   {config.MIN_DOC_BYTES}바이트 이상 {len(kept) - len(with_film)}건 + "
          f"{config.MIN_DOC_BYTES_WITH_FILM}~{config.MIN_DOC_BYTES}바이트 중 영화 문서가 있는 {len(with_film)}건 "
          f"(제외 {len(details) - len(kept)}건)")
    not_novel = [t for t, d in kept.items() if not is_novel_page(d, candidates[t])]
    kept = {t: d for t, d in kept.items() if t not in not_novel}
    print(f"   분류 밖에서 찾았고 소설 분류가 없는 {len(not_novel)}건 제외 (예: {', '.join(not_novel[:5])})")

    records = [to_record(t, d, candidates[t]) for t, d in kept.items()]

    print("   원작국이 빈 소설은 영화 분류 이름(「대한민국의 소설을 바탕으로 한 영화」) → Wikidata 원산지(P495) 순으로 보강")
    countries = fetch_countries([r["title"] for r in records if not r["country"]])
    for r in records:
        r["country"] = r["country"] or REVERSE_COUNTRY.get(r["title"]) or countries.get(r["title"])
    # 그래도 비면 '대한민국 소설', '일본의 추리 소설'처럼 나라가 소설을 수식하는 분류에서 읽는다.
    # 나라 이름은 이미 정해진 원작국 값만 인정한다('공포 소설'의 '공포'를 나라로 읽지 않도록).
    known = {r["country"] for r in records if r["country"]}
    for r in records:
        if not r["country"]:
            r["country"] = next((m.group(1) for g in r["genres"]
                                 if (m := re.match(r"^(\S+?)(?:의)? (?:.+ )?소설$", g)) and m.group(1) in known
                                 and "배경" not in g), None)

    missing = [r for r in records if not r["author"] or not r["year"]]
    print(f"④ 작가·연도가 빈 {len(missing)}건은 정보상자에서 보충")
    for r in missing:
        author, year = infobox(r["title"])
        r["author"] = r["author"] or author
        r["year"] = r["year"] or year

    print("⑤ Wikidata에서 영화화 작품 조회")
    films = fetch_films([r["title"] for r in records])
    for r in records:
        r["films"] = films.get(r["title"], [])
        # Wikidata에 원작 관계가 없지만 {{원작}} 틀로 이 소설을 가리키는 영화 문서를 보충한다.
        known = {f["wiki_title"] for f in r["films"]}
        for film in sorted(REVERSE_FILMS.get(r["title"], set()) - known):
            year = re.search(r"(\d{4})년", film)
            r["films"].append({"title": film, "year": int(year.group(1)) if year else None,
                               "wiki_title": film, "wikidata": None})
        r["films"].sort(key=lambda f: f["year"] or 9999)
        years = [f["year"] for f in r["films"] if f["year"]]
        r["first_film_year"] = min(years) if years else None
    print(f"   영화 정보 있음 {sum(1 for r in records if r['films'])}건 · "
          f"영화 위키 문서 있음 {sum(1 for r in records if any(f['wiki_title'] for f in r['films']))}건")

    records.sort(key=lambda r: r["title"])
    payload = {
        "source": "한국어 위키백과 (https://ko.wikipedia.org), Wikidata (https://www.wikidata.org)",
        "license": "위키백과 CC BY-SA 4.0 (출처 표기·동일조건변경허락), Wikidata CC0",
        "collected_at": date.today().isoformat(),
        "criteria": {
            "categories": config.SOURCE_CATEGORIES,
            "wikidata": f"{config.WIKIDATA_SOURCE}: 영화(Q11424)의 원작이고 형식이 "
                        f"{', '.join(config.WIKIDATA_NOVEL_FORMS)}이며 한국어 위키 문서가 있는 작품. "
                        "Wikidata로만 찾은 문서는 위키 분류에 '소설'이 있어야 함",
            "reverse": f"{config.REVERSE_SOURCE}: 「○○의 소설을 바탕으로 한 영화」 분류 영화 문서의 "
                       "{{원작|작가|소설|[[제목]]}} 틀 링크. 영화 문서에 붙는 분류는 소설 판정에 쓰지 않음",
            "min_doc_bytes": config.MIN_DOC_BYTES,
            "min_doc_bytes_with_film": f"{config.MIN_DOC_BYTES_WITH_FILM} (한국어 위키 영화 문서가 있을 때)",
            "country": "영화화된 ○○ 소설 분류 → 없으면 Wikidata 원산지(P495)",
        },
        "count": len(records),
        "items": records,
    }
    config.DATA_DIR.mkdir(exist_ok=True)
    config.NOVELS_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    no_author = sum(1 for r in records if not r["author"])
    no_year = sum(1 for r in records if not r["year"])
    print(f"\n완료: {len(records)}건 → {config.NOVELS_JSON}")
    print(f"   작가 없음 {no_author}건 · 연도 없음 {no_year}건 (도입부에 정보가 있으면 검색에는 걸립니다)")


if __name__ == "__main__":
    main()
