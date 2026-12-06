"""미리 받아 둔 PDF 묶음 (F2004 · F2016 · NF2007)

외부 API를 부르기 어려운 환경에서 미리 받은 문서로 수집 단계를 대신한다 (F2004).
chroma_db/는 저장소에 포함되지 않으므로, PDF와 목록(manifest.json)을 data/papers/에 남겨 두고 이 스크립트로 다시 색인한다.

data/papers/
    manifest.json             PDF 목록: 어느 소설의 근거인지, 출처, 라이선스
    novels.txt                collect.papers --batch로 미리 수집할 소설 목록
    <소설 id>/<문서 id>.pdf   collect.papers가 받은 논문
    (직접 받은 PDF)           아무 이름으로 두고 manifest.json에 한 줄 추가

manifest.json 항목
    {"item_title": "쥬라기 공원 (소설)", "title": "논문 제목", "file": "manual/xxx.pdf",
     "url": "원문 페이지", "license": "cc-by", "source": "manual"}
    item_id · doc_id · pdf_url · added_at은 collect.papers가 채운다. 직접 추가할 때는 생략해도 된다.

실행:
    python -m collect.bundle                          # 목록의 PDF를 모두 색인 (이미 있는 것은 건너뜀)
    python -m collect.bundle "쥬라기 공원 (소설)"     # 이 소설의 PDF만
"""

import json
import sys
from datetime import date

import config

BUNDLE_DIR = config.DATA_DIR / "papers"
MANIFEST = BUNDLE_DIR / "manifest.json"
NOTE = ("소설별 근거 PDF 목록. collect.papers가 자동으로 채우고, 직접 받은 PDF는 항목을 추가한다. "
        "license는 이용 조건(NF2007): CC 계열 또는 public-domain만 넣는다.")


def load_manifest() -> list[dict]:
    if not MANIFEST.exists():
        return []
    return json.loads(MANIFEST.read_text(encoding="utf-8"))["papers"]


def save_manifest(papers: list[dict]) -> None:
    BUNDLE_DIR.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(json.dumps({"note": NOTE, "papers": papers}, ensure_ascii=False, indent=2),
                        encoding="utf-8")


def bundled_doc_ids(item_id: str) -> set[str]:
    return {p.get("doc_id") for p in load_manifest() if p.get("item_id") == item_id}


def save_paper(item: dict, data: bytes, *, title: str, url: str, pdf_url: str, license: str) -> None:
    """collect.papers가 받은 PDF를 묶음에 저장하고 목록에 남긴다. 같은 소설·같은 파일이면 한 번만."""
    from collect.pdf import pdf_doc_id

    doc_id = pdf_doc_id(data)
    path = BUNDLE_DIR / item["id"] / f"{doc_id}.pdf"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)

    papers = [p for p in load_manifest() if not (p.get("item_id") == item["id"] and p.get("doc_id") == doc_id)]
    papers.append({
        "item_id": item["id"], "item_title": item["title"], "title": title,
        "file": path.relative_to(BUNDLE_DIR).as_posix(), "doc_id": doc_id,
        "url": url, "pdf_url": pdf_url, "license": license,
        "source": "openalex", "added_at": date.today().isoformat(),
    })
    save_manifest(papers)


def _license_ok(license: str | None) -> bool:
    return bool(license) and license.lower().startswith(config.PAPER_LICENSE_PREFIXES)


def index_bundle(items_by_title: dict[str, dict], only: str | None = None, progress=print) -> dict:
    """목록의 PDF를 색인한다. 파일이 없으면 pdf_url에서 다시 받는다(받은 쪽이 PDF를 빼고 전달받은 경우)."""
    from collect.papers import download_pdf
    from collect.pdf import collect_pdf

    stats = {"indexed": 0, "already": 0, "chunks": 0, "skipped": []}
    papers = load_manifest()
    for p in papers:
        if only and p.get("item_title") != only:
            continue
        name = f"「{p.get('item_title')}」 {p.get('title', p.get('file'))[:40]}"
        item = items_by_title.get(p.get("item_title"))
        if not item:
            stats["skipped"].append(f"{name}: novels.json에 없는 소설")
            continue
        if not _license_ok(p.get("license")):
            stats["skipped"].append(f"{name}: 이용 조건(license)이 없거나 허용되지 않음")
            continue
        path = BUNDLE_DIR / p["file"]
        if not path.exists():
            data = download_pdf(p["pdf_url"]) if p.get("pdf_url") else None
            if not data:
                stats["skipped"].append(f"{name}: 파일이 없고 다시 받지도 못함")
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        state, chunks = collect_pdf(item, path.read_bytes(), p.get("title") or path.stem, doc_role="paper",
                                    url=p.get("url"), license=p["license"], max_pages=config.PAPER_MAX_PAGES)
        if state == "empty":
            stats["skipped"].append(f"{name}: 텍스트를 꺼낼 수 없는 PDF")
            continue
        stats[state] += 1
        stats["chunks"] += chunks
        progress(f"  {'[색인]' if state == 'indexed' else '[기존]'} {name} ({chunks}청크)")
    return stats


def main() -> None:
    from data_prep.novels import load_items

    only = sys.argv[1] if len(sys.argv) > 1 else None
    items = {it["title"]: it for it in load_items()}
    if only and only not in items:
        sys.exit(f"'{only}'을(를) novels.json에서 찾지 못했습니다.")
    print(f"[묶음] {MANIFEST} · PDF {len(load_manifest())}건")
    stats = index_bundle(items, only)
    print(f"\n새로 색인 {stats['indexed']}건 ({stats['chunks']}청크) · 이미 있음 {stats['already']}건")
    for s in stats["skipped"]:
        print("  [제외]", s)


if __name__ == "__main__":
    main()
