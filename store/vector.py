"""Vector Store 영역 — 컬렉션 생성·조회, 색인, 검색.  (F2002, F2005, F2006)

컬렉션 두 개
    META_COLLECTION  소설 1편 = 청크 1개.  id = 소설 id         → 다시 색인해도 덮어쓰기
    DOC_COLLECTION   외부 문서 청크.       id = 소설id:문서id:순번 → 다른 소설과 안 겹침
"""

import os
from functools import lru_cache

from dotenv import load_dotenv
from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_openai import OpenAIEmbeddings

import config
from data_prep.novels import item_label, to_index_text

load_dotenv()


class MissingKeyError(RuntimeError):
    """GMS_KEY가 없을 때. UI에서 안내 문구로 바꿔 보여 준다. (F2012)"""


@lru_cache(maxsize=1)
def get_embeddings() -> OpenAIEmbeddings:
    key = os.environ.get("GMS_KEY")
    if not key:
        raise MissingKeyError("GMS_KEY가 없습니다. .env를 확인하세요.")
    return OpenAIEmbeddings(
        model=config.EMBED_MODEL,
        api_key=key,
        base_url=config.GMS_BASE_URL,
        # 기본값(True)은 문장을 토큰 배열로 바꿔 보내는데, 프록시가 이를 거부하는 경우가 있어
        # 문자열 그대로 보낸다.
        check_embedding_ctx_length=False,
    )


def chroma_path() -> str:
    """Chroma에 넘길 경로. 실행 폴더 기준 상대 경로를 쓴다.

    Chroma 1.5.9는 절대 경로에 한글이 있으면(예: "novel-lab - 복사본") 디스크의 벡터 색인을 읽지 못하고
    "Error creating hnsw segment reader"로 실패했다. 상대 경로 "chroma_db"는 ASCII라 문제가 없다. (설계문서 9.10)
    """
    try:
        return os.path.relpath(config.CHROMA_DIR)
    except ValueError:  # 실행 폴더가 다른 드라이브
        return str(config.CHROMA_DIR)


@lru_cache(maxsize=4)
def get_store(collection_name: str) -> Chroma:
    return Chroma(
        collection_name=collection_name,
        embedding_function=get_embeddings(),
        persist_directory=chroma_path(),
    )


def count(collection_name: str) -> int:
    """저장된 청크 수. 키 없이도 셀 수 있게 임베딩 없이 연다."""
    if not config.CHROMA_DIR.exists():
        return 0
    store = Chroma(collection_name=collection_name, persist_directory=chroma_path())
    return store._collection.count()


def _clean(metadata: dict) -> dict:
    """Chroma 메타데이터는 None·리스트를 못 받는다."""
    return {k: v for k, v in metadata.items() if v is not None and not isinstance(v, (list, dict))}


# ── RAG 1: 메타데이터 ───────────────────────────────────────────────
def meta_document(item: dict) -> Document:
    return Document(
        page_content=to_index_text(item),
        metadata=_clean({
            "item_id": item["id"],
            "title": item["title"],
            "label": item_label(item),
            "author": item.get("author"),
            "year": item.get("year"),
            "url": item["url"],
            "source_type": "meta",
        }),
    )


def index_meta(items: list[dict], batch_size: int = 100) -> int:
    """항목 전체를 META_COLLECTION에 색인한다. id가 같으면 덮어쓴다(upsert).

    novels.json에서 빠진 항목(예: 소설이 아니라 영화 문서로 판명된 것)의 청크는 지운다.
    덮어쓰기만 하면 빠진 항목이 남아 조건 탐색 결과에 계속 나온다.
    """
    store = get_store(config.META_COLLECTION)
    for i in range(0, len(items), batch_size):
        batch = items[i:i + batch_size]
        store.add_documents([meta_document(it) for it in batch], ids=[it["id"] for it in batch])
        print(f"   {min(i + batch_size, len(items))}/{len(items)}")
    stale = set(store.get(include=[])["ids"]) - {it["id"] for it in items}
    if stale:
        store.delete(ids=sorted(stale))
        print(f"   목록에서 빠진 항목 {len(stale)}건의 청크 삭제")
    return count(config.META_COLLECTION)


def get_meta(item_id: str) -> Document | None:
    """선택한 소설의 메타 청크. 검색 없이 id로 바로 꺼낸다. (F2006: 항상 근거에 포함)"""
    got = get_store(config.META_COLLECTION).get(ids=[item_id])
    if not got["ids"]:
        return None
    return Document(page_content=got["documents"][0], metadata=got["metadatas"][0])


def search_meta(query: str, k: int = 20) -> list[Document]:
    """조건 기반 탐색(F2011)의 후보 검색."""
    return get_store(config.META_COLLECTION).similarity_search(query, k=k)


# ── RAG 2: 외부 문서 ────────────────────────────────────────────────
def _splitter():
    from langchain_text_splitters import RecursiveCharacterTextSplitter

    return RecursiveCharacterTextSplitter(
        chunk_size=config.CHUNK_SIZE,
        chunk_overlap=config.CHUNK_OVERLAP,
        separators=["\n\n", "\n", ". ", " ", ""],
    )


def has_doc(item_id: str, doc_id: str) -> bool:
    """이 소설 범위로 이 문서가 실제로 색인돼 있는가. 캐시 기록만 믿지 않고 컬렉션을 확인한다."""
    if count(config.DOC_COLLECTION) == 0:
        return False
    got = get_store(config.DOC_COLLECTION).get(
        where={"$and": [{"item_id": item_id}, {"doc_id": doc_id}]}, limit=1
    )
    return bool(got["ids"])


def index_doc(item: dict, page: dict, *, doc_role: str, query: str, source_kind: str,
              collected_at: str) -> int:
    """문서 1건을 청킹해 DOC_COLLECTION에 넣는다. 청크 id = 소설id:문서id:순번.

    같은 위키 문서를 여러 소설이 수집해도 소설 id가 앞에 붙어 서로 덮어쓰지 않는다.
    """
    chunks = _splitter().split_text(page["text"])
    if not chunks:
        return 0
    docs = [
        Document(
            page_content=f"[{page['title']}]\n{chunk}",
            metadata=_clean({
                "item_id": item["id"],
                "item_title": item["title"],
                "doc_id": page["page_id"],
                "doc_title": page["title"],
                "url": page["url"],
                "doc_role": doc_role,          # novel / film / related
                "query": query,
                "source_kind": source_kind,    # 위키백과 / PDF (F2016)
                "source_type": "doc",
                "chunk_no": n,
                "collected_at": collected_at,
            }),
        )
        for n, chunk in enumerate(chunks)
    ]
    ids = [f"{item['id']}:{page['page_id']}:{n}" for n in range(len(chunks))]
    get_store(config.DOC_COLLECTION).add_documents(docs, ids=ids)
    return len(chunks)


def index_pdf(item: dict, doc: dict, *, source_kind: str, collected_at: str,
              doc_role: str = "upload", url: str | None = None, license: str | None = None) -> int:
    """PDF 1건을 쪽마다 따로 청킹해 DOC_COLLECTION에 넣는다. (F2016)

    청크가 쪽 경계를 넘지 않아야 원문 출처를 "파일명 N쪽"으로 정확히 댈 수 있다.
    청크 id = 소설id:문서id:순번 (순번은 쪽을 넘어 이어진다).
    """
    splitter = _splitter()
    docs = []
    for page_no, text in doc["pages"]:
        for chunk in splitter.split_text(text):
            docs.append(Document(
                page_content=f"[{doc['title']} {page_no}쪽]\n{chunk}",
                metadata=_clean({
                    "item_id": item["id"],
                    "item_title": item["title"],
                    "doc_id": doc["doc_id"],
                    "doc_title": doc["title"],
                    "page": page_no,
                    "url": url,                  # 논문 PDF는 원문 주소, 올린 파일은 없음
                    "license": license,          # 논문 PDF의 이용 조건 (NF2007)
                    "doc_role": doc_role,        # upload / paper
                    "query": doc["title"],
                    "source_kind": source_kind,  # PDF
                    "source_type": "doc",
                    "chunk_no": len(docs),
                    "collected_at": collected_at,
                }),
            ))
    if not docs:
        return 0
    ids = [f"{item['id']}:{doc['doc_id']}:{n}" for n in range(len(docs))]
    get_store(config.DOC_COLLECTION).add_documents(docs, ids=ids)
    return len(docs)


def doc_titles(item_id: str) -> list[str]:
    """이 소설 범위로 색인된 문서 제목들 (중복 제거, 수집 순)."""
    if count(config.DOC_COLLECTION) == 0:
        return []
    got = get_store(config.DOC_COLLECTION).get(where={"item_id": item_id}, include=["metadatas"])
    return list(dict.fromkeys(m["doc_title"] for m in got["metadatas"]))


def delete_item_docs(item_id: str) -> int:
    """이 소설 범위의 외부 문서 청크를 모두 지운다. 메타데이터 컬렉션은 건드리지 않는다."""
    if count(config.DOC_COLLECTION) == 0:
        return 0
    store = get_store(config.DOC_COLLECTION)
    ids = store.get(where={"item_id": item_id}, include=[])["ids"]
    if ids:
        store.delete(ids=ids)
    return len(ids)


def delete_doc(item_id: str, doc_id: str) -> int:
    """이 소설 범위의 문서 1건 청크를 지운다."""
    if count(config.DOC_COLLECTION) == 0:
        return 0
    store = get_store(config.DOC_COLLECTION)
    ids = store.get(where={"$and": [{"item_id": item_id}, {"doc_id": doc_id}]}, include=[])["ids"]
    if ids:
        store.delete(ids=ids)
    return len(ids)


def has_kind(item_id: str, source_kind: str) -> bool:
    """이 소설 범위에 이 출처 종류(예: PDF)의 청크가 있는가."""
    if count(config.DOC_COLLECTION) == 0:
        return False
    got = get_store(config.DOC_COLLECTION).get(
        where={"$and": [{"item_id": item_id}, {"source_kind": source_kind}]}, limit=1, include=[])
    return bool(got["ids"])


def search_kind(item_id: str, queries: list[str], source_kind: str, k: int) -> list[Document]:
    """출처 종류 하나 안에서만 검색해 k개. 질문을 여러 표현(원문·영어 번역)으로 던져 번갈아 섞는다. (F2016)"""
    store = get_store(config.DOC_COLLECTION)
    where = {"$and": [{"item_id": item_id}, {"source_kind": source_kind}]}
    results = [store.similarity_search(q, k=k, filter=where) for q in queries]
    picked, seen = [], set()
    for rank in range(k):
        for docs in results:
            if rank < len(docs):
                key = (docs[rank].metadata["doc_id"], docs[rank].metadata["chunk_no"])
                if key not in seen and len(picked) < k:
                    seen.add(key)
                    picked.append(docs[rank])
    return picked


def search_in_doc(item_id: str, doc_title: str, query: str, k: int = 3) -> list[Document]:
    """한 문서 안에서만 검색. 원작-영화 비교(F2010)에서 양쪽 근거를 고르게 가져오려고 쓴다."""
    if count(config.DOC_COLLECTION) == 0:
        return []
    store = get_store(config.DOC_COLLECTION)
    where = {"$and": [{"item_id": item_id}, {"doc_title": doc_title}]}
    picked = store.similarity_search(query, k=k, filter=where)
    if getattr(config, "SEARCH_TYPE", "similarity") != "hybrid":
        return picked

    # 하이브리드: 이 문서에서 키워드 점수 1위 청크가 빠졌으면 하나 더 붙인다.
    from store import keyword

    seen = {d.metadata["chunk_no"] for d in picked}
    got = store.get(where=where, include=["documents", "metadatas"])
    for i, _score in keyword.rank(query, got["documents"]):
        if got["metadatas"][i]["chunk_no"] not in seen:
            picked.append(Document(page_content=got["documents"][i], metadata=got["metadatas"][i]))
        break
    return picked


def search_focus_docs(item_id: str, doc_ids: list[str], query: str, per_doc: int = 1) -> list[Document]:
    """질문을 위해 수집한 문서 각각에서 질문과 가장 가까운 청크를 per_doc개씩."""
    if not doc_ids or count(config.DOC_COLLECTION) == 0:
        return []
    store = get_store(config.DOC_COLLECTION)
    picked = []
    for doc_id in doc_ids:
        picked += store.similarity_search(
            query, k=per_doc, filter={"$and": [{"item_id": item_id}, {"doc_id": doc_id}]}
        )
    return picked


def search_docs(item_id: str, query: str, k: int | None = None) -> list[Document]:
    """질문과 의미가 가까운 외부 문서 청크. 선택한 소설로 범위를 좁힌다."""
    if count(config.DOC_COLLECTION) == 0:
        return []
    store = get_store(config.DOC_COLLECTION)
    k = k or config.TOP_K
    search_type = getattr(config, "SEARCH_TYPE", "similarity")
    if search_type == "hybrid":
        return _hybrid_search(store, item_id, query, k)
    if search_type == "mmr":
        # 후보를 넉넉히 가져온 뒤, 이미 고른 근거와 비슷한 청크는 건너뛰고 다양하게 고른다.
        return store.max_marginal_relevance_search(
            query, k=k, fetch_k=config.MMR_FETCH_K, lambda_mult=config.MMR_LAMBDA,
            filter={"item_id": item_id},
        )
    return store.similarity_search(query, k=k, filter={"item_id": item_id})


def _hybrid_search(store: Chroma, item_id: str, query: str, k: int) -> list[Document]:
    """의미 검색 Top-k는 그대로 두고, 키워드 점수 상위 청크 중 빠진 것을 최대 SLOTS개 더 붙인다.

    Top-k 자리를 키워드에 내주면 의미 검색 하위 순위의 정답이 밀려나므로(쥬라기 공원 비교 질문에서 확인),
    덧붙이는 방식으로 유사도 검색 결과의 상위 집합을 보장한다.
    """
    from store import keyword

    slots = getattr(config, "HYBRID_KEYWORD_SLOTS", 2)
    if getattr(config, "HYBRID_BASE", "similarity") == "mmr":
        # 의미 검색 부분도 MMR로: 내용이 겹치는 청크가 Top-k에 몰리지 않게 한다. (F2014)
        picked = store.max_marginal_relevance_search(
            query, k=k, fetch_k=config.MMR_FETCH_K, lambda_mult=config.MMR_LAMBDA, filter={"item_id": item_id},
        )
    else:
        picked = store.similarity_search(query, k=k, filter={"item_id": item_id})
    seen = {(d.metadata["doc_id"], d.metadata["chunk_no"]) for d in picked}

    got = store.get(where={"item_id": item_id}, include=["documents", "metadatas"])
    added = 0
    for i, _score in keyword.rank(query, got["documents"]):
        if added >= slots:
            break
        m = got["metadatas"][i]
        if (m["doc_id"], m["chunk_no"]) in seen:
            continue
        seen.add((m["doc_id"], m["chunk_no"]))
        picked.append(Document(page_content=got["documents"][i], metadata=m))
        added += 1
    return picked
