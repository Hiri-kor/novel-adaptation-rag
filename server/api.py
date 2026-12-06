"""HTML·CSS·JavaScript 화면용 API 서버.  F2013

화면(web/)과 서버를 나누고, 요청·응답 형식은 아래 pydantic 모델로 정의한다.
RAG 파이프라인은 Streamlit 앱(app.py)과 같은 모듈(collect · rag · service)을 그대로 쓴다.

실행 (novel-lab 폴더에서):
    python -m uvicorn server.api:app --port 8000
    → http://localhost:8000

API
    GET  /api/status                 실행 전 점검 (소설 목록 · API 키 · 메타 색인)
    GET  /api/novels                 소설 목록
    POST /api/novels/{id}/open       소설 선택: 소설·영화 문서 기본 수집 후 상세 정보
    GET  /api/novels/{id}/documents  수집된 문서와 출처 유형
    POST /api/novels/{id}/pdf        PDF 자료 추가 (F2016)
    POST /api/novels/{id}/papers     관련 논문 PDF 자동 수집 — OpenAlex (F2016)
    POST /api/ask                    질의응답 (F2006 ~ F2008)
    POST /api/compare                원작 vs 영화 비교표 (F2010)
    POST /api/find                   이런 소설 찾기 (F2011)
"""

import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import config
from collect.papers import collect_papers
from collect.pdf import collect_pdf
from collect.pipeline import collect_base, collect_for_question
from data_prep.novels import condition_label, item_label, load_items
from rag.graph import answer, cited_sources, group_by_document, source_label
from service.features import comparable_films, compare_with_film, find_novels
from store.vector import MissingKeyError, count, doc_titles, get_store

load_dotenv()

WEB_DIR = Path(__file__).resolve().parent.parent / "web"

app = FastAPI(title="원작과 각색 API")


# ── 요청 · 응답 형식 ────────────────────────────────────────────────
class Status(BaseModel):
    novel_count: int
    meta_count: int
    has_key: bool
    problem: str | None = Field(None, description="실행할 수 없는 이유와 해결 방법. 없으면 null")


class DocInfo(BaseModel):
    title: str
    label: str = Field(description="출처 유형. 예) 위키백과 · 영화, 국립중앙도서관 · 한국어 출간 정보")


class NovelSummary(BaseModel):
    id: str
    label: str


class Film(BaseModel):
    title: str
    year: int | None = None
    wiki_title: str | None = None
    comparable: bool = Field(description="위키 문서가 수집돼 비교표를 만들 수 있는가")


class NovelDetail(BaseModel):
    id: str
    title: str
    label: str
    author: str | None = None
    year: int | None = None
    country: str | None = None
    genres: list[str] = []
    url: str
    films: list[Film]
    documents: list[DocInfo] = Field(description="이 소설 범위로 수집된 문서와 출처 유형")
    newly_collected: list[str] = Field(description="이번 요청에서 새로 수집한 문서 제목")
    examples: list[str] = Field(description="예시 질문")


class Source(BaseModel):
    numbers: list[int] = Field(description="답변 본문의 [근거 N] 번호들")
    title: str
    label: str = Field(description="출처 유형. 예) 소설 메타데이터, 위키백과 · 영화, PDF · 올린 자료")
    url: str | None = None


class AskRequest(BaseModel):
    item_id: str
    question: str = Field(min_length=1, max_length=500)


class AskResponse(BaseModel):
    answer: str
    sources: list[Source] = Field(description="답변이 실제로 인용한 근거만. 비어 있으면 인용 없음")
    newly_collected: list[str]
    searched_count: int = Field(description="검색된 근거 수 (인용 여부와 무관)")


class CompareRequest(BaseModel):
    item_id: str
    film_title: str


class CompareResponse(BaseModel):
    film_title: str
    content: str = Field(description="마크다운 (요약 · 비교표 · 주요 차이)")
    sources: list[Source]


class FindRequest(BaseModel):
    condition: str = Field(min_length=1, max_length=200)


class FindHit(BaseModel):
    id: str
    label: str
    reason: str


class FindResponse(BaseModel):
    parsed: str = Field(description="해석한 조건")
    results: list[FindHit]


class PdfResponse(BaseModel):
    status: str = Field(description="indexed / already / empty")
    chunks: int
    documents: list[DocInfo]


class PapersResponse(BaseModel):
    indexed: list[str] = Field(description="새로 색인한 논문 제목")
    already: list[str] = Field(description="이미 색인돼 있던 논문 제목")
    cached: bool = Field(description="이미 찾아 둔 소설이라 검색을 건너뛰었는가")
    failed: int = Field(description="골랐지만 PDF를 받지 못한 논문 수")
    documents: list[DocInfo]


# ── 오류 응답: 한국어 안내문만 보내고 추적 정보는 보내지 않는다 (NF2004) ──
@app.exception_handler(MissingKeyError)
async def _missing_key(_: Request, __: MissingKeyError):
    return JSONResponse(status_code=503,
                        content={"detail": "API 키가 설정되지 않았습니다. `.env` 파일에 GMS_KEY를 넣고 서버를 다시 실행하세요."})


@app.exception_handler(RequestValidationError)
async def _invalid(_: Request, __: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": "요청 형식이 올바르지 않습니다. 입력값을 확인해 주세요."})


@app.exception_handler(Exception)
async def _unexpected(_: Request, __: Exception):
    return JSONResponse(status_code=500, content={"detail": "요청을 처리하지 못했습니다. 잠시 후 다시 시도해 주세요."})


# ── 데이터 ──────────────────────────────────────────────────────────
@lru_cache(maxsize=1)
def items_by_id() -> dict[str, dict]:
    return {it["id"]: it for it in load_items()}


def get_item(item_id: str) -> dict:
    item = items_by_id().get(item_id)
    if not item:
        raise HTTPException(status_code=404, detail="해당 소설을 찾지 못했습니다.")
    return item


def require_ready() -> None:
    problem = status().problem
    if problem:
        raise HTTPException(status_code=503, detail=problem)


def to_sources(text: str, sources: list[dict]) -> list[Source]:
    return [Source(numbers=numbers, title=s["title"], label=s["label"], url=s.get("url"))
            for numbers, s in group_by_document(cited_sources(text, sources))]


def documents(item_id: str) -> list[DocInfo]:
    """이 소설 범위로 수집된 문서와 출처 유형 (수집 순)."""
    if not count(config.DOC_COLLECTION):
        return []
    got = get_store(config.DOC_COLLECTION).get(where={"item_id": item_id}, include=["metadatas"])
    labels: dict[str, str] = {}
    for m in got["metadatas"]:
        labels.setdefault(m["doc_title"], source_label(m))
    return [DocInfo(title=t, label=label) for t, label in labels.items()]


def example_questions(item: dict) -> list[str]:
    questions = []
    films = [f for f in item.get("films", []) if f.get("wiki_title")]
    if films:
        film = max(films, key=lambda f: f.get("year") or 0)
        year = f"{film['year']}년 " if film.get("year") else ""
        questions.append(f"원작과 {year}영화의 결말은 어떻게 다른가?")
        questions.append("영화에서 바뀐 등장인물 설정이 있나?")
    questions.append("이 소설의 줄거리를 간단히 알려줘")
    if item.get("author"):
        questions.append(f"작가 {item['author']}의 다른 대표작은?")
    return questions[:4]


# ── 엔드포인트 ──────────────────────────────────────────────────────
@app.get("/api/status", response_model=Status)
def status() -> Status:
    novel_count = len(items_by_id())
    has_key = bool(os.environ.get("GMS_KEY"))
    meta_count = count(config.META_COLLECTION)
    problem = None
    if not novel_count:
        problem = "소설 목록이 없습니다. 터미널에서 `python -m data_prep.build_novels`를 먼저 실행하세요."
    elif not has_key:
        problem = "API 키가 설정되지 않았습니다. `.env` 파일에 GMS_KEY를 넣고 서버를 다시 실행하세요."
    elif not meta_count:
        problem = "소설 메타데이터 색인이 없습니다. 터미널에서 `python -m store.index_meta`를 실행하세요."
    return Status(novel_count=novel_count, meta_count=meta_count, has_key=has_key, problem=problem)


@app.get("/api/novels", response_model=list[NovelSummary])
def novels() -> list[NovelSummary]:
    ordered = sorted(items_by_id().values(), key=lambda it: it["title"])
    return [NovelSummary(id=it["id"], label=item_label(it)) for it in ordered]


@app.post("/api/novels/{item_id}/open", response_model=NovelDetail)
def open_novel(item_id: str) -> NovelDetail:
    require_ready()
    item = get_item(item_id)
    base = collect_base(item)
    collected = set(doc_titles(item_id))
    films = [Film(title=f.get("title") or "", year=f.get("year"), wiki_title=f.get("wiki_title"),
                  comparable=f.get("wiki_title") in collected)
             for f in sorted(item.get("films", []), key=lambda f: f.get("year") or 9999)]
    return NovelDetail(
        id=item["id"], title=item["title"], label=item_label(item), author=item.get("author"),
        year=item.get("year"), country=item.get("country"), genres=item.get("genres", []),
        url=item["url"], films=films, documents=documents(item_id),
        newly_collected=base.indexed, examples=example_questions(item),
    )


@app.get("/api/novels/{item_id}/documents", response_model=list[DocInfo])
def novel_documents(item_id: str) -> list[DocInfo]:
    get_item(item_id)
    return documents(item_id)


@app.post("/api/novels/{item_id}/pdf", response_model=PdfResponse)
async def upload_pdf(item_id: str, file: UploadFile = File(...)) -> PdfResponse:
    require_ready()
    item = get_item(item_id)
    if not (file.filename or "").lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="PDF 파일만 올릴 수 있습니다.")
    data = await file.read()
    try:
        state, chunks = collect_pdf(item, data, file.filename)
    except MissingKeyError:
        raise
    except Exception:
        raise HTTPException(status_code=400, detail="PDF를 읽지 못했습니다. 다른 파일로 시도해 주세요.")
    return PdfResponse(status=state, chunks=chunks, documents=documents(item_id))


@app.post("/api/novels/{item_id}/papers", response_model=PapersResponse)
def find_papers(item_id: str) -> PapersResponse:
    require_ready()
    item = get_item(item_id)
    r = collect_papers(item)
    return PapersResponse(indexed=r.indexed, already=r.already, cached=r.cached,
                          failed=len(r.failed), documents=documents(item_id))


@app.post("/api/ask", response_model=AskResponse)
def ask(req: AskRequest) -> AskResponse:
    require_ready()
    item = get_item(req.item_id)
    collected = collect_for_question(item, req.question)
    state = answer(item, req.question, collected.focus_doc_ids)
    return AskResponse(answer=state["answer"], sources=to_sources(state["answer"], state["sources"]),
                       newly_collected=collected.indexed, searched_count=len(state["sources"]))


@app.post("/api/compare", response_model=CompareResponse)
def compare(req: CompareRequest) -> CompareResponse:
    require_ready()
    item = get_item(req.item_id)
    film = next((f for f in comparable_films(item) if f["wiki_title"] == req.film_title), None)
    if not film:
        raise HTTPException(status_code=400, detail="위키백과 문서가 수집된 영화만 비교할 수 있습니다.")
    text, sources = compare_with_film(item, film)
    return CompareResponse(film_title=film["wiki_title"], content=text, sources=to_sources(text, sources))


@app.post("/api/find", response_model=FindResponse)
def find(req: FindRequest) -> FindResponse:
    require_ready()
    results, cond = find_novels(req.condition, items_by_id())
    return FindResponse(parsed=condition_label(cond),
                        results=[FindHit(id=r["item"]["id"], label=item_label(r["item"]), reason=r["reason"])
                                 for r in results])


# 화면 파일. API 경로를 먼저 등록한 뒤 마지막에 붙인다.
app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
