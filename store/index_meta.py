"""메타데이터 색인 (RAG 1).  F2001 · F2002

실행 (novel-lab 폴더에서):
    python -m store.index_meta

검증 4.1에 필요한 세 가지를 출력한다.
    - 로드한 항목 수와 색인된 청크 수가 같은가
    - 두 번 실행해도 청크 수가 늘지 않는가   → 한 번 더 실행해서 '색인 전' 값을 보면 된다
    - 항목 1건의 색인 텍스트에 의도한 속성이 다 들어갔는가
"""

import sys

import config
from data_prep.novels import load_items, to_index_text
from store.vector import MissingKeyError, count, index_meta


def main() -> None:
    items = load_items()
    if not items:
        sys.exit("data/novels.json이 없습니다. 먼저 python -m data_prep.build_novels 를 실행하세요.")

    before = count(config.META_COLLECTION)
    print(f"항목 {len(items)}건 로드 · 색인 전 청크 {before}건 ({config.META_COLLECTION})")

    sample = next((it for it in items if it.get("films")), items[0])
    print("\n[색인 텍스트 예시]")
    print(to_index_text(sample))
    print()

    try:
        after = index_meta(items)
    except MissingKeyError as e:
        sys.exit(str(e))

    print(f"\n색인 후 청크 {after}건")
    print("일치" if after == len(items) else f"불일치 — 항목 {len(items)}건 vs 청크 {after}건")
    if before == after:
        print("재실행: 청크 수가 늘지 않았습니다 (덮어쓰기 정상)")


if __name__ == "__main__":
    main()
