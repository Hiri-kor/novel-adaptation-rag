"""논문 PDF 자동 수집 — OpenAlex 오픈 액세스 논문.  F2016 · NF2002 · NF2006 · NF2007

흐름 (소설 하나)
    ① 한국어 위키 언어 간 링크로 소설·작가의 영문 이름을 얻는다
    ② OpenAlex에서 "영문 제목 + 작가", "영문 제목 + film adaptation", "한국어 제목 + 작가"로 검색
       — 오픈 액세스이고 PDF 주소가 있고, 라이선스가 CC/퍼블릭 도메인인 것만 후보로 남긴다 (NF2007)
    ③ 제목·초록만 보여 주고 선별 프롬프트로 고른다 (본문은 받기 전, 프롬프트 2와 같은 이유)
    ④ 고른 논문의 PDF를 내려받아 쪽 단위로 색인한다 (collect.pdf와 같은 방식, 근거 = "PDF · 논문")
    ⑤ 결과를 수집 캐시에 기록해, 같은 소설은 다시 검색하지 않는다 (NF2002)

실행:
    python -m collect.papers "쥬라기 공원 (소설)"            # 검색·선별·색인 결과 출력
    python -m collect.papers "쥬라기 공원 (소설)" --again    # 기록을 무시하고 다시 찾기
    python -m collect.papers --batch data/papers/novels.txt   # 목록의 소설을 미리 수집 (이어서 실행 가능)

받은 PDF는 data/papers/에 저장되고 manifest.json에 출처·라이선스가 남는다 (collect.bundle).
"""

import re
import sys
import time
from dataclasses import dataclass, field
from typing import Callable

import requests

import config
from collect.bundle import bundled_doc_ids, save_paper
from collect.pdf import collect_pdf, pdf_doc_id
from collect.pipeline import _entry, _load_cache, _save_cache
from data_prep.wiki_client import CONTACT, USER_AGENT, request_wikipedia
from rag.llm import get_answer_chat, parse_json_array
from rag.prompts import PAPER_SELECT_PROMPT
from store.vector import delete_doc, has_doc

Progress = Callable[[str], None]
MIN_INTERVAL = 0.5  # 초. OpenAlex·PDF 서버 요청 사이 최소 간격 (NF2006)

_last_call = 0.0


@dataclass
class PaperResult:
    queries: list[str] = field(default_factory=list)
    candidates: int = 0                                     # 라이선스·작품 언급 조건을 통과해 선별에 넘긴 수
    skipped_license: int = 0                                # 라이선스가 없거나 허용되지 않아 뺀 수
    indexed: list[str] = field(default_factory=list)        # 새로 색인한 논문 제목
    already: list[str] = field(default_factory=list)        # 이미 색인돼 있던 논문 제목
    rejected: list[str] = field(default_factory=list)       # 선별 프롬프트가 버린 논문 제목
    failed: list[str] = field(default_factory=list)         # PDF를 받지 못했거나 텍스트가 없는 논문
    chunks: int = 0
    cached: bool = False                                    # 기록이 있어 검색을 건너뛰었는가


def _noop(_: str) -> None:
    pass


# ── 외부 호출 (NF2006) ──────────────────────────────────────────────
def _get(url: str, params: dict | None = None, *, max_retries: int = 3, **kwargs) -> requests.Response:
    """요청 간격을 지키고, 429·503이면 Retry-After만큼 기다렸다 재시도한다."""
    global _last_call
    wait = 2.0
    for attempt in range(1, max_retries + 1):
        gap = time.time() - _last_call
        if gap < MIN_INTERVAL:
            time.sleep(MIN_INTERVAL - gap)
        _last_call = time.time()
        # 연결은 10초까지만 기다린다. 응답 없는 저장소 서버에서 오래 멈추지 않도록.
        response = requests.get(url, params=params, headers={"User-Agent": USER_AGENT},
                                timeout=(10, 60), **kwargs)
        if response.status_code in (429, 503) and attempt < max_retries:
            time.sleep(float(response.headers.get("Retry-After") or wait))
            wait *= 2
            continue
        return response
    return response


def english_title(ko_title: str) -> str | None:
    """한국어 위키 문서 → 영어 위키 문서 제목 (괄호 설명 제거). 없으면 None."""
    data = request_wikipedia({"action": "query", "titles": ko_title, "prop": "langlinks", "lllang": "en"})
    pages = data.get("query", {}).get("pages", [])
    links = pages[0].get("langlinks") if pages else None
    return re.sub(r"\s*\([^)]*\)$", "", links[0]["title"]).strip() if links else None


def _abstract(work: dict) -> str:
    """OpenAlex의 역색인 초록을 문장으로 되돌린다."""
    index = work.get("abstract_inverted_index") or {}
    words = sorted((pos, word) for word, positions in index.items() for pos in positions)
    return " ".join(word for _, word in words)


def _license_ok(license: str | None) -> bool:
    return bool(license) and license.lower().startswith(config.PAPER_LICENSE_PREFIXES)


def search_papers(query: str) -> list[dict]:
    """OpenAlex 검색 → 후보 [{work_id, title, year, abstract, sources, license}].

    sources = 허용 라이선스가 붙은 PDF 사본 [{pdf_url, url, license}]. 출판사 사본이 자동 다운로드를 막는
    경우가 많아(403), 리포지터리·프리프린트 사본까지 모두 담아 두고 차례로 시도한다.
    허용 라이선스 사본이 없는 논문은 sources가 비고 license가 None이다.
    """
    params = {"search": query, "filter": "open_access.is_oa:true", "per_page": config.PAPER_SEARCH_LIMIT}
    if CONTACT:
        params["mailto"] = CONTACT  # OpenAlex 권장: 연락처를 밝히면 안정적인 처리 대상이 된다
    response = _get(config.OPENALEX_URL, params)
    response.raise_for_status()
    papers = []
    for work in response.json().get("results", []):
        best = work.get("best_oa_location") or {}
        locations = [best] + [loc for loc in work.get("locations") or [] if loc != best]
        sources = []
        for loc in locations:
            if loc.get("pdf_url") and _license_ok(loc.get("license")) \
                    and loc["pdf_url"] not in {s["pdf_url"] for s in sources}:
                sources.append({"pdf_url": loc["pdf_url"], "license": loc["license"],
                                "url": loc.get("landing_page_url") or work.get("doi") or loc["pdf_url"]})
        if not any(loc.get("pdf_url") for loc in locations):
            continue
        papers.append({
            "work_id": work["id"].rsplit("/", 1)[-1],
            "title": work.get("display_name") or "(제목 없음)",
            "year": work.get("publication_year"),
            "abstract": _abstract(work),
            "sources": sources,
            "license": sources[0]["license"] if sources else None,
        })
    return papers


def download_first(paper: dict) -> tuple[bytes, dict] | None:
    """논문의 PDF 사본을 차례로 시도해 처음 받은 것을 (내용, 사본)으로 돌려준다."""
    for source in paper["sources"]:
        data = download_pdf(source["pdf_url"])
        if data:
            return data, source
    return None


def download_pdf(url: str) -> bytes | None:
    """PDF를 내려받는다. PDF가 아니거나(로그인 페이지 등) 너무 크면 None."""
    try:
        response = _get(url, stream=True)
        if response.status_code != 200:
            return None
        data = b""
        for part in response.iter_content(64 * 1024):
            data += part
            if len(data) > config.PAPER_MAX_BYTES:
                return None
        return data if data.startswith(b"%PDF") else None
    except requests.RequestException:
        return None


def select_papers(item: dict, en_title: str, en_author: str, candidates: list[dict]) -> list[dict]:
    """선별 프롬프트. 제목과 초록(앞 600자)만 보여 준다."""
    listing = "\n\n".join(
        f"{n}. {c['title']} ({c['year']})\n{c['abstract'][:600] or '(초록 없음)'}"
        for n, c in enumerate(candidates, 1)
    )
    prompt = PAPER_SELECT_PROMPT.format(
        item_title=item["title"], en_title=en_title or "알 수 없음", author=en_author or item.get("author") or "미상",
        max_select=config.PAPER_PICK, candidates=listing,
    )
    # 소설 하나에 한 번만 부르므로 답변 모델(mini)로 판단한다. nano는 각색 일반론 논문을 골랐다.
    picked = parse_json_array(get_answer_chat().invoke(prompt).content)
    chosen = []
    for n in picked:
        if isinstance(n, int) and 1 <= n <= len(candidates) and candidates[n - 1] not in chosen:
            chosen.append(candidates[n - 1])
    return chosen[:config.PAPER_PICK]


# ── 수집 ────────────────────────────────────────────────────────────
def collect_papers(item: dict, progress: Progress = _noop, *, again: bool = False) -> PaperResult:
    result = PaperResult()
    cache = _load_cache()
    entry = _entry(cache, item["id"])
    record = entry.get("papers")

    # 기록이 있고 색인했던 논문이 컬렉션과 PDF 묶음에 그대로 있으면 다시 찾지 않는다. (NF2002)
    bundled = bundled_doc_ids(item["id"])
    if record and not again and all(has_doc(item["id"], p["doc_id"]) and p["doc_id"] in bundled
                                    for p in record["indexed"]):
        result.cached = True
        result.already = [p["title"] for p in record["indexed"]]
        return result
    if record and again:
        # 다시 찾을 때는 이전에 색인한 논문을 지운다. 선별·청킹 규칙이 바뀌었을 수 있다.
        for p in record["indexed"]:
            delete_doc(item["id"], p["doc_id"])

    progress("소설과 작가의 영문 이름을 확인하는 중")
    en_title = english_title(item["title"])
    en_author = english_title(item["author"]) if item.get("author") else None
    ko_base = re.sub(r"\s*\([^)]*\)$", "", item["title"])
    if en_title:
        result.queries.append(f"{en_title} {en_author or ''}".strip())
        result.queries.append(f"{en_title} film adaptation")
    result.queries.append(f"{ko_base} {item.get('author') or ''}".strip())

    found: dict[str, dict] = {}
    for query in result.queries:
        progress(f"'{query}' 논문 검색 중")
        for paper in search_papers(query):
            found.setdefault(paper["work_id"], paper)
    licensed = [p for p in found.values() if p["sources"]]
    result.skipped_license = len(found) - len(licensed)
    # 제목·초록에 소설 제목이 실제로 나오는 논문만 선별에 넘긴다. 각색 일반론처럼 작품을 다루지 않는
    # 논문을 모델이 고르는 일이 있어 코드 규칙으로 받친다.
    names = [n.lower() for n in (en_title, ko_base) if n]
    allowed = [p for p in licensed if any(n in f"{p['title']} {p['abstract']}".lower() for n in names)]
    result.rejected = [p["title"] for p in licensed if p not in allowed]
    result.candidates = len(allowed)

    chosen = select_papers(item, en_title, en_author, allowed) if allowed else []
    result.rejected += [p["title"] for p in allowed if p not in chosen]

    indexed = []
    for paper in chosen:
        # 선별은 여분까지 받아 두고, 받는 데 성공한 논문이 정한 수가 되면 멈춘다.
        if len(indexed) >= config.PAPER_MAX_SELECT:
            break
        progress(f"「{paper['title'][:40]}」 PDF를 내려받는 중")
        got = download_first(paper)
        if not got:
            result.failed.append(paper["title"])
            continue
        data, source = got
        try:
            state, chunks = collect_pdf(item, data, paper["title"], doc_role="paper", url=source["url"],
                                        license=source["license"], max_pages=config.PAPER_MAX_PAGES)
        except Exception:  # 깨진 PDF 등. 다른 논문은 계속 수집한다.
            result.failed.append(paper["title"])
            continue
        if state == "empty":
            result.failed.append(paper["title"])
            continue
        # 받은 PDF를 묶음(data/papers/)에 남긴다. chroma_db가 없는 곳에서도 collect.bundle로 다시 색인할 수 있다.
        save_paper(item, data, title=paper["title"], url=source["url"], pdf_url=source["pdf_url"],
                   license=source["license"])
        doc_id = pdf_doc_id(data)
        (result.indexed if state == "indexed" else result.already).append(paper["title"])
        result.chunks += chunks
        indexed.append({"work_id": paper["work_id"], "doc_id": doc_id, "title": paper["title"],
                        "url": source["url"], "license": source["license"]})

    entry["papers"] = {"queries": result.queries, "indexed": indexed,
                       "checked": sorted(found), "collected_at": time.strftime("%Y-%m-%d")}
    _save_cache(cache)
    return result


def run_batch(path: str, items: dict[str, dict]) -> None:
    """목록 파일의 소설을 차례로 수집한다. 한 소설이 실패해도 다음으로 넘어가고,
    이미 찾아 둔 소설은 캐시로 건너뛰므로 중간에 끊겨도 다시 실행하면 이어서 진행된다."""
    titles = [line.strip() for line in open(path, encoding="utf-8")
              if line.strip() and not line.lstrip().startswith("#")]
    summary = []
    for n, title in enumerate(titles, 1):
        item = items.get(title)
        if not item:
            summary.append((title, "novels.json에 없음"))
            continue
        print(f"\n[{n}/{len(titles)}] {title}")
        try:
            r = collect_papers(item, progress=lambda m: print(f"  … {m}"))
        except Exception as e:  # 네트워크 오류 등. 다음 소설로 넘어간다.
            summary.append((title, f"실패 ({type(e).__name__})"))
            continue
        summary.append((title, "이미 찾아 둠" if r.cached else
                        f"논문 {len(r.indexed) + len(r.already)}편 · 받기 실패 {len(r.failed)}편"))
    print("\n[요약]")
    for title, state in summary:
        print(f"  {title}: {state}")


def main() -> None:
    from data_prep.novels import load_items

    items = {it["title"]: it for it in load_items()}
    if "--batch" in sys.argv:
        i = sys.argv.index("--batch")
        run_batch(sys.argv[i + 1] if len(sys.argv) > i + 1 else "data/papers/novels.txt", items)
        return

    args = [a for a in sys.argv[1:] if a != "--again"]
    if not args:
        sys.exit('사용법: python -m collect.papers "소설 제목" [--again]  |  python -m collect.papers --batch [목록.txt]')
    item = items.get(args[0])
    if not item:
        sys.exit(f"'{args[0]}'을(를) novels.json에서 찾지 못했습니다.")

    r = collect_papers(item, progress=lambda m: print(f"  … {m}"), again="--again" in sys.argv)
    if r.cached:
        print("[기록] 이미 찾아 둔 소설입니다. 다시 찾으려면 --again")
    print("\n[검색어]               :", r.queries)
    print(f"[후보] 라이선스·작품 언급 조건 통과 {r.candidates}편 · 라이선스 없음/불허로 제외 {r.skipped_license}편")
    print("[선별] 버린 논문        :", r.rejected)
    print("[색인] 새로 넣은 논문    :", r.indexed, f"({r.chunks}청크)")
    print("[기존] 이미 있던 논문    :", r.already)
    print("[실패] PDF를 받지 못함   :", r.failed)


if __name__ == "__main__":
    main()
