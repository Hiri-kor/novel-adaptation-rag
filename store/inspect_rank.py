"""진단용: 질문에 대해 특정 문장이 든 청크가 몇 위로 검색되는지 확인한다.

실행 (novel-lab 폴더에서):
    python -m store.inspect_rank "일본 침몰" "주인공 오노데라의 출신지는 원작과 2006년 영화에서 어떻게 다른가?" "고베시 출신"

출력: 이 소설 범위의 청크 전체를 질문과의 거리순으로 정렬해, 키워드가 든 청크의 순위·거리를 보여 준다.
"""

import sys

import config
from data_prep.novels import load_items
from store.vector import get_store


def main() -> None:
    if len(sys.argv) < 4:
        sys.exit('사용법: python -m store.inspect_rank "소설 제목" "질문" "찾을 키워드"')
    title, question, keyword = sys.argv[1:4]
    item = next((it for it in load_items() if it["title"] == title), None)
    if not item:
        sys.exit(f"'{title}'을(를) 찾지 못했습니다.")

    store = get_store(config.DOC_COLLECTION)
    total = len(store.get(where={"item_id": item["id"]}, include=[])["ids"])
    ranked = store.similarity_search_with_score(question, k=total, filter={"item_id": item["id"]})

    print(f"이 소설 범위 청크 {total}개 (CHUNK_SIZE={config.CHUNK_SIZE}, TOP_K={config.TOP_K})\n")
    hits = 0
    for rank, (doc, distance) in enumerate(ranked, 1):
        m = doc.metadata
        mark = "◀ 키워드 포함" if keyword in doc.page_content else ""
        if mark or rank <= config.TOP_K:
            print(f"{rank:>3}위  거리 {distance:.4f}  {m['doc_title']} #{m['chunk_no']}  {mark}")
        if mark:
            hits += 1
            body = doc.page_content
            i = body.index(keyword)
            print(f"       …{body[max(0, i - 60):i + 60]}…".replace("\n", " "))
            print(f"       청크 길이 {len(body)}자")
    if not hits:
        print(f"\n'{keyword}'가 든 청크가 없습니다. 수집 단계에서 문서가 빠졌는지 확인하세요.")


if __name__ == "__main__":
    main()
