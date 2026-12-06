"""외부 문서 출처 2: PDF 파일.  F2016

위키백과(collect/wikipedia.py)와 종류가 다른 출처. 사용자가 고른 소설에 대한 해설·논문 PDF를 올리면
쪽마다 텍스트를 꺼내 같은 외부 문서 컬렉션에 색인한다.

위키백과와 수집·청킹 방식을 달리한 이유
    - 검색·선별 없음: 사용자가 이 소설의 자료라고 직접 고른 파일이므로 프롬프트 1·2를 거치지 않는다.
    - 쪽 단위로 먼저 나눈 뒤 청킹: 원문 출처를 "파일명 N쪽"으로 표시하려면 청크가 쪽 경계를 넘지 않아야 한다.
      (위키 문서는 URL 하나가 출처라 문서 전체를 이어서 청킹한다)

실행:
    python -m collect.pdf "쥬라기 공원 (소설)" 해설.pdf
"""

import hashlib
import io
import logging
import re
import sys
from datetime import date
from pathlib import Path

from pypdf import PdfReader

SOURCE_KIND = "PDF"

# 논문 PDF는 글꼴 정보가 특이한 경우가 많아 pypdf가 경고를 대량으로 찍는다. 텍스트 추출에는 지장이 없다.
logging.getLogger("pypdf").setLevel(logging.ERROR)


def pdf_doc_id(data: bytes) -> str:
    return "pdf-" + hashlib.sha1(data).hexdigest()[:12]


# 이 제목이 줄 하나로 나오면 그 뒤는 참고문헌이다. 근거로 뽑혀도 답에 쓸 내용이 없어 색인하지 않는다.
REFERENCES_HEADING = re.compile(r"^\s*(References|Bibliography|Works Cited|Literature Cited|참고\s*문헌)\s*$",
                                re.IGNORECASE | re.MULTILINE)


def read_pdf(data: bytes, file_name: str, max_pages: int | None = None,
             cut_references: bool = False) -> dict:
    """PDF 바이트 → {doc_id, title, pages: [(쪽 번호, 텍스트)]}. 텍스트가 없는 쪽(스캔 이미지 등)은 뺀다.

    doc_id는 파일 내용의 해시라서 같은 파일을 다시 올려도 같은 id가 된다(중복 색인 방지).
    cut_references: 논문이면 참고문헌 제목이 나온 곳에서 멈춘다.
    """
    reader = PdfReader(io.BytesIO(data))
    pages = []
    for n, page in enumerate(reader.pages[:max_pages], 1):
        text = re.sub(r"[ \t]+", " ", page.extract_text() or "").strip()
        heading = REFERENCES_HEADING.search(text) if cut_references else None
        if heading:
            text = text[:heading.start()].strip()
        if text:
            pages.append((n, text))
        if heading:
            break
    return {
        "doc_id": pdf_doc_id(data),
        "title": file_name,
        "pages": pages,
    }


def collect_pdf(item: dict, data: bytes, file_name: str, *, doc_role: str = "upload",
                url: str | None = None, license: str | None = None,
                max_pages: int | None = None) -> tuple[str, int]:
    """PDF 1건을 이 소설 범위로 색인한다. 반환: (상태, 청크 수). 상태 = indexed / already / empty

    doc_role: upload(사용자가 올린 파일) / paper(collect.papers가 찾은 논문)
    """
    from store.vector import has_doc, index_pdf

    doc = read_pdf(data, file_name, max_pages, cut_references=doc_role == "paper")
    if not doc["pages"]:
        return "empty", 0
    if has_doc(item["id"], doc["doc_id"]):
        return "already", 0
    chunks = index_pdf(item, doc, source_kind=SOURCE_KIND, collected_at=date.today().isoformat(),
                       doc_role=doc_role, url=url, license=license)
    return "indexed", chunks


def main() -> None:
    from data_prep.novels import load_items

    if len(sys.argv) < 3:
        sys.exit('사용법: python -m collect.pdf "소설 제목" 파일.pdf')
    title, path = sys.argv[1], Path(sys.argv[2])
    item = next((it for it in load_items() if it["title"] == title), None)
    if not item:
        sys.exit(f"'{title}'을(를) novels.json에서 찾지 못했습니다.")
    doc = read_pdf(path.read_bytes(), path.name)
    print(f"[PDF] {path.name}: 텍스트가 있는 쪽 {len(doc['pages'])}개, doc_id={doc['doc_id']}")
    status, chunks = collect_pdf(item, path.read_bytes(), path.name)
    print({"indexed": f"[색인] {chunks}청크", "already": "[기존] 이미 색인된 파일",
           "empty": "[제외] 텍스트를 꺼낼 수 없는 PDF"}[status])


if __name__ == "__main__":
    main()
