"""UI 영역 — Streamlit 화면.  F2009 · F2010 · F2011 · F2012 (step7_skeleton.py에서 출발)

실행 (novel-lab 폴더에서):
    streamlit run app.py

화면 구성
    사이드바   소설 선택
    본문 상단  소설 정보 카드 (왼쪽 책 = 원작, 오른쪽 필름 스트립 = 영화화 작품)
    본문       [질의응답] [원작 vs 영화] [이런 소설 찾기] 전환
색 규칙: 원작 소설 = 남색, 영화 = 앰버. 카드와 근거 표시에 같은 색을 쓴다.
"""

import html
import os
import re

import streamlit as st
from dotenv import load_dotenv

import config
from collect.papers import collect_papers
from collect.pdf import collect_pdf
from collect.pipeline import base_collected, collect_base, collect_for_question
from data_prep.novels import condition_label, item_label, load_items
from rag.graph import answer, cited_sources, format_numbers, group_by_document
from service.features import comparable_films, compare_with_film, find_novels
from store.vector import MissingKeyError, count, doc_titles

load_dotenv()

st.set_page_config(page_title="원작과 각색", page_icon="📚", layout="wide")

VIEWS = ["질의응답", "원작 vs 영화", "이런 소설 찾기"]

# ── 스타일 ──────────────────────────────────────────────────────────
st.markdown(
    """
<style>
@import url('https://fonts.googleapis.com/css2?family=Gowun+Batang:wght@400;700&family=IBM+Plex+Sans+KR:wght@400;500;600&display=swap');

:root {
  --ink: #22315A;        /* 원작 · 책 표지 */
  --ink-soft: #3A4A78;
  --amber: #E0A23B;      /* 영화 · 필름 */
  --amber-soft: #FBEBCB;
  --paper: #F3F5F8;
  --text: #1E2433;
  --muted: #6B7385;
  --line: #DCE1EA;
}

.stApp { background: var(--paper); }
.stApp, .stApp p, .stApp li, .stApp label, .stApp input, .stApp textarea, .stApp td, .stApp th {
  font-family: 'IBM Plex Sans KR', sans-serif;
  color: var(--text);
}
.block-container { max-width: 1040px; padding-top: 2.2rem; }

/* 사이드바 = 책 표지 */
section[data-testid="stSidebar"] { background: var(--ink); }
section[data-testid="stSidebar"] h2,
section[data-testid="stSidebar"] p,
section[data-testid="stSidebar"] label { color: #F1F3F8 !important; }
section[data-testid="stSidebar"] .nl-side-note { color: #AEB8D3 !important; font-size: .82rem; }
/* 위 규칙이 흰 버튼 안 글자까지 밝게 바꾸므로 버튼 글자는 남색으로 되돌린다 */
section[data-testid="stSidebar"] button,
section[data-testid="stSidebar"] button p { color: var(--ink) !important; }

/* 머리말 */
.nl-masthead { display: flex; align-items: baseline; gap: .9rem; margin-bottom: 1.4rem; }
.nl-masthead .nl-title {
  font-family: 'Gowun Batang', serif; font-weight: 700; font-size: 2.1rem;
  color: var(--ink); margin: 0; padding: 0; letter-spacing: -.01em;
}
.nl-masthead span { color: var(--muted); font-size: .95rem; }

/* 소설 정보 카드: 책 | 필름 스트립 */
.nl-card {
  display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.15fr);
  background: #fff; border: 1px solid var(--line); border-radius: 14px;
  overflow: hidden; margin-bottom: 1.2rem;
}
.nl-book { padding: 1.4rem 1.6rem; border-left: 8px solid var(--ink); }
.nl-book h2 {
  font-family: 'Gowun Batang', serif; font-weight: 700; font-size: 1.65rem;
  color: var(--ink); margin: 0 0 .5rem; padding: 0; line-height: 1.3;
}
.nl-facts { display: flex; flex-wrap: wrap; gap: .25rem 1.1rem; color: var(--muted); font-size: .92rem; }
.nl-facts b { color: var(--text); font-weight: 500; }
.nl-genres { margin-top: .8rem; display: flex; flex-wrap: wrap; gap: .35rem; }
.nl-genres span {
  font-size: .78rem; padding: .15rem .55rem; border-radius: 999px;
  background: #EEF1F7; color: var(--ink-soft);
}

.nl-reel {
  position: relative; background: #2A2620; padding: 22px 14px;
  display: flex; gap: 10px; overflow-x: auto; align-items: stretch;
}
.nl-reel::before, .nl-reel::after {
  content: ""; position: absolute; left: 0; right: 0; height: 10px;
  background: repeating-linear-gradient(90deg, transparent 0 8px, #F3EBDD 8px 18px, transparent 18px 26px);
  opacity: .85;
}
.nl-reel::before { top: 6px; }
.nl-reel::after { bottom: 6px; }
.nl-frame {
  flex: 0 0 132px; background: #3A342B; border: 2px solid var(--amber);
  border-radius: 4px; padding: .6rem .65rem; display: flex; flex-direction: column; justify-content: space-between;
}
.nl-frame.off { border-color: #5A5248; }
.nl-frame .y { font-family: 'Gowun Batang', serif; font-size: 1.35rem; color: var(--amber); font-weight: 700; }
.nl-frame.off .y { color: #A39888; }
.nl-frame .t { font-size: .78rem; color: #F1EADD; line-height: 1.35; margin-top: .35rem; }
.nl-frame.off .t { color: #A39888; }
.nl-reel-empty { color: #A39888; font-size: .9rem; align-self: center; padding: 0 .4rem; }

/* 주요 버튼 = 남색 바탕 흰 글씨 (본문 글자색 규칙이 버튼 안 p에도 걸리므로 따로 지정) */
.stApp button[kind="primary"], .stApp button[kind="primaryFormSubmit"] {
  background: var(--ink); border-color: var(--ink);
}
.stApp button[kind="primary"]:hover, .stApp button[kind="primaryFormSubmit"]:hover {
  background: var(--ink-soft); border-color: var(--ink-soft);
}
.stApp button[kind="primary"] p, .stApp button[kind="primaryFormSubmit"] p { color: #fff !important; }

/* 대화 아이콘: 사용자 = 남색, 답변 = 앰버 */
[data-testid="stChatMessageAvatarUser"] { background: var(--ink) !important; }
[data-testid="stChatMessageAvatarAssistant"] { background: var(--amber) !important; }
[data-testid="stChatMessageAvatarUser"] svg, [data-testid="stChatMessageAvatarAssistant"] svg { color: #fff; fill: #fff; }

/* 근거 칩: 원작 = 남색, 영화 = 앰버 */
.nl-src { margin: .25rem 0; font-size: .9rem; }
.nl-chip {
  display: inline-block; font-size: .74rem; padding: .08rem .5rem; border-radius: 4px;
  margin-right: .4rem; font-weight: 500;
}
.nl-chip.novel { background: var(--ink); color: #fff; }
.nl-chip.film { background: var(--amber-soft); color: #7A4E07; border: 1px solid var(--amber); }
.nl-chip.related { background: #EEF1F7; color: var(--ink-soft); }
.nl-chip.meta { background: #fff; color: var(--muted); border: 1px solid var(--line); }
.nl-chip.pdf { background: #E7F3EC; color: #24613E; border: 1px solid #9CCBAE; }
.nl-src a { color: var(--ink-soft); }

/* 빈 화면 안내 */
.nl-empty {
  border: 1.5px dashed var(--line); border-radius: 14px; padding: 2.2rem 1.6rem;
  text-align: center; color: var(--muted); background: #fff;
}
.nl-empty h3 { font-family: 'Gowun Batang', serif; color: var(--ink); margin: 0 0 .4rem; }

/* 탐색 결과 */
.nl-hit { background: #fff; border: 1px solid var(--line); border-left: 4px solid var(--amber);
          border-radius: 10px; padding: .8rem 1rem; margin-bottom: .2rem; }
.nl-hit b { font-family: 'Gowun Batang', serif; color: var(--ink); font-size: 1.05rem; }
.nl-hit p { color: var(--muted); font-size: .88rem; margin: .25rem 0 0; }

/* 비교표 */
.stApp table { background: #fff; }
.stApp th:first-child, .stApp td:first-child { white-space: nowrap; }  /* '항목' 열이 세로로 꺾이지 않게 */
.stApp thead th:nth-child(2) { border-bottom: 3px solid var(--ink); }
.stApp thead th:nth-child(3) { border-bottom: 3px solid var(--amber); }

@media (max-width: 760px) {
  .nl-card { grid-template-columns: 1fr; }
  .nl-masthead { flex-direction: column; gap: .2rem; }
}
</style>
""",
    unsafe_allow_html=True,
)


def esc(text) -> str:
    return html.escape(str(text or ""))


# ── 데이터 ──────────────────────────────────────────────────────────
@st.cache_data
def items_by_id() -> dict[str, dict]:
    return {it["id"]: it for it in load_items()}


def chip_class(label: str) -> str:
    if "메타데이터" in label:
        return "meta"
    if label.startswith("PDF"):
        return "pdf"
    if "원작" in label:
        return "novel"
    if "영화" in label:
        return "film"
    return "related"


def render_sources(answer_text: str, sources: list[dict]) -> None:
    """답변이 실제로 인용한 근거만 보여 준다. 없으면 그 사실을 안내한다. (F2008)"""
    groups = group_by_document(cited_sources(answer_text, sources))
    if not groups:
        st.caption("ⓘ 답변에 인용된 근거가 없습니다.")
        return
    with st.expander(f"답변에 사용한 근거 {len(groups)}건"):
        rows = []
        for numbers, s in groups:
            # 칩에 출처 종류까지 보여 준다. 예) "위키백과 · 영화", "PDF · 올린 자료" (F2016)
            link = (f' · <a href="{esc(s["url"])}" target="_blank">원문</a>' if s.get("url")
                    else "")
            rows.append(
                f'<div class="nl-src"><span class="nl-chip {chip_class(s["label"])}">{esc(s["label"])}</span>'
                f'<b>{esc(format_numbers(numbers))}</b> {esc(s["title"])}{link}</div>'
            )
        st.markdown("".join(rows), unsafe_allow_html=True)


def short_genre(genre: str) -> str:
    for suffix, tail in (("을 소재로 한 소설", " 소재"), ("를 소재로 한 소설", " 소재"),
                         ("을 배경으로 한 소설", " 배경"), ("를 배경으로 한 소설", " 배경")):
        if genre.endswith(suffix):
            return genre[: -len(suffix)] + tail
    return genre


def novel_card(item: dict) -> None:
    facts = []
    if item.get("author"):
        facts.append(f"<span><b>{esc(item['author'])}</b> 지음</span>")
    if item.get("year"):
        facts.append(f"<span>{esc(item['year'])}년 출간</span>")
    if item.get("country"):
        facts.append(f"<span>{esc(item['country'])}</span>")
    genres = "".join(f"<span>{esc(short_genre(g))}</span>" for g in item.get("genres", [])[:5])

    frames = []
    for f in sorted(item.get("films", []), key=lambda f: f.get("year") or 9999)[:8]:
        off = "" if f.get("wiki_title") else " off"
        tip = "" if f.get("wiki_title") else ' title="위키백과 문서가 없어 비교·근거로 쓸 수 없는 영화"'
        frames.append(
            f'<div class="nl-frame{off}"{tip}><div class="y">{esc(f.get("year") or "—")}</div>'
            f'<div class="t">{esc(re.sub(r"\s*\([^)]*영화\)$", "", f.get("title") or ""))}</div></div>'
        )
    reel = "".join(frames) or '<div class="nl-reel-empty">영화화 정보가 없습니다</div>'

    st.markdown(
        f"""<div class="nl-card">
  <div class="nl-book"><h2>{esc(item['title'])}</h2>
    <div class="nl-facts">{''.join(facts)}</div>
    <div class="nl-genres">{genres}</div></div>
  <div class="nl-reel">{reel}</div>
</div>""",
        unsafe_allow_html=True,
    )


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


def pick_novel(item_id: str) -> None:
    """탐색 결과나 추천에서 소설을 고르면 그 소설의 질의응답으로 이동한다."""
    st.session_state.item_id = item_id
    st.session_state.view = VIEWS[0]


def ask(question: str) -> None:
    st.session_state.pending_question = question


def titles_text(titles: list[str], limit: int = 5) -> str:
    """수집 완료 안내에 붙이는 문서 제목 목록. (F2012)"""
    shown = " · ".join(titles[:limit])
    return shown + (f" 외 {len(titles) - limit}건" if len(titles) > limit else "")


# ── 머리말 · 실행 전 점검 (F2012) ───────────────────────────────────
st.markdown(
    '<div class="nl-masthead"><div class="nl-title">원작과 각색</div>'
    "<span>영화가 된 소설을 위키백과 문서를 근거로 묻고 답합니다</span></div>",
    unsafe_allow_html=True,
)

items = items_by_id()
if not items:
    st.error("소설 목록이 없습니다. 터미널에서 `python -m data_prep.build_novels`를 먼저 실행하세요.")
    st.stop()
if not os.environ.get("GMS_KEY"):
    st.error("API 키가 설정되지 않았습니다. `.env` 파일에 `GMS_KEY`를 넣고 앱을 다시 실행하세요.")
    st.stop()
meta_count = count(config.META_COLLECTION)
if meta_count == 0:
    st.warning("소설 메타데이터 색인이 없습니다. 터미널에서 `python -m store.index_meta`를 실행하세요.")
    st.stop()


# 위젯 기본값은 세션 상태로만 정한다. (콜백이 값을 바꾸므로 default/index 인자와 섞지 않는다)
st.session_state.setdefault("item_id", None)
st.session_state.setdefault("view", VIEWS[0])

# ── 사이드바: 소설 선택 (F2009) ─────────────────────────────────────
with st.sidebar:
    st.header("소설 선택")
    item_id = st.selectbox(
        "질문할 소설",
        options=sorted(items, key=lambda i: items[i]["title"]),
        format_func=lambda i: item_label(items[i]),
        placeholder="제목을 입력해 찾기",
        key="item_id",
    )
    st.markdown(
        f'<p class="nl-side-note">한국어 위키백과와 Wikidata에서 모은 영화화 소설 {meta_count}편</p>',
        unsafe_allow_html=True,
    )

view = st.segmented_control("보기", VIEWS, key="view", label_visibility="collapsed")
view = view or VIEWS[0]


# ── 이런 소설 찾기 (F2011) — 소설을 고르지 않아도 쓸 수 있다 ─────────
if view == "이런 소설 찾기":
    with st.form("finder_form", border=False):
        col_in, col_btn = st.columns([5, 1], vertical_alignment="bottom")
        condition = col_in.text_input(
            "찾을 조건", placeholder="예) 1990년대에 출간된 미국 과학 소설, 2000년 이후 영화화된 일본 소설"
        )
        submitted = col_btn.form_submit_button("찾기", width="stretch", type="primary")
    if submitted and condition.strip():
        try:
            with st.spinner("조건에 맞는 소설을 고르는 중..."):
                results, cond = find_novels(condition, items)
            st.session_state.finder = {"condition": condition, "results": results,
                                       "parsed": condition_label(cond)}
        except Exception:
            st.error("검색하지 못했습니다. 잠시 후 다시 시도해 주세요.")
    finder = st.session_state.get("finder")
    if finder:
        st.caption(f"해석한 조건: {finder['parsed']}")
        if not finder["results"]:
            st.info(f"'{finder['condition']}'에 맞는 소설을 찾지 못했습니다. 조건을 줄여 다시 찾아보세요.")
        for r in finder["results"]:
            col_card, col_go = st.columns([5, 1], vertical_alignment="center")
            col_card.markdown(
                f'<div class="nl-hit"><b>{esc(item_label(r["item"]))}</b><p>{esc(r["reason"])}</p></div>',
                unsafe_allow_html=True,
            )
            col_go.button("질문하기", key=f"pick_{r['item']['id']}", width="stretch",
                          on_click=pick_novel, args=(r["item"]["id"],))
    else:
        st.markdown(
            '<div class="nl-empty"><h3>조건으로 소설 찾기</h3>'
            "출간 연도, 원작 국가, 영화화된 시기, 장르를 섞어 입력하세요.</div>",
            unsafe_allow_html=True,
        )
    st.stop()


# ── 소설을 고르기 전 ────────────────────────────────────────────────
if not item_id:
    st.markdown(
        '<div class="nl-empty"><h3>어떤 소설이 궁금한가요?</h3>'
        "왼쪽에서 소설을 고르거나, 아래 소설로 바로 시작하세요.</div>",
        unsafe_allow_html=True,
    )
    featured = [i for i, it in items.items()
                if it["title"] in ("쥬라기 공원 (소설)", "일본 침몰", "위대한 유산 (소설)", "앵무새 죽이기")]
    if featured:
        st.write("")
        cols = st.columns(len(featured))
        for col, fid in zip(cols, featured):
            col.button(item_label(items[fid]), key=f"feat_{fid}", width="stretch",
                       on_click=pick_novel, args=(fid,))
    st.stop()

item = items[item_id]
messages = st.session_state.setdefault("chats", {}).setdefault(item_id, [])
compares = st.session_state.setdefault("compares", {}).setdefault(item_id, [])

novel_card(item)

# 소설을 고른 직후 소설·영화 문서를 수집한다. 처음일 때만 진행 상태를 보여 준다.
try:
    if not base_collected(item):
        with st.status("이 소설과 영화의 위키백과 문서를 가져오는 중...", expanded=False) as status:
            base = collect_base(item, progress=status.write)
            status.update(label=f"문서 {len(base.indexed)}건을 새로 수집했습니다: {titles_text(base.indexed)}",
                          state="complete")
except MissingKeyError:
    st.error("API 키가 설정되지 않았습니다. `.env` 파일을 확인하세요.")
    st.stop()
except Exception:
    st.error("문서를 가져오지 못했습니다. 네트워크 연결을 확인한 뒤 다시 시도해 주세요.")
    st.stop()

# 사이드바: PDF 자료 추가(F2016)와 이 소설로 수집된 문서 목록(F2012)
with st.sidebar:
    upload = st.file_uploader("PDF 자료 추가", type=["pdf"], key=f"pdf_{item_id}",
                              help="이 소설의 해설·논문 PDF를 올리면 위키백과 문서와 함께 근거로 씁니다.")
    done = st.session_state.setdefault("pdf_done", set())
    if upload and (item_id, upload.file_id) not in done:
        try:
            with st.spinner(f"「{upload.name}」을(를) 읽어 색인하는 중..."):
                pdf_status, pdf_chunks = collect_pdf(item, upload.getvalue(), upload.name)
            done.add((item_id, upload.file_id))
            st.session_state.pdf_notice = {
                "indexed": ("success", f"PDF {pdf_chunks}청크를 색인했습니다."),
                "already": ("info", "이미 색인된 PDF입니다."),
                "empty": ("warning", "텍스트를 꺼낼 수 없는 PDF입니다. 스캔 이미지 PDF는 쓸 수 없습니다."),
            }[pdf_status]
        except MissingKeyError:
            st.session_state.pdf_notice = ("error", "API 키가 설정되지 않았습니다. `.env` 파일을 확인하세요.")
        except Exception:
            st.session_state.pdf_notice = ("error", "PDF를 읽지 못했습니다. 다른 파일로 시도해 주세요.")
    # 관련 논문 PDF 자동 수집 (OpenAlex 오픈 액세스, CC·퍼블릭 도메인만)
    if st.button("관련 논문 PDF 찾기", key=f"papers_{item_id}", width="stretch",
                 help="OpenAlex에서 이 소설을 다룬 오픈 액세스 논문을 찾아 근거로 색인합니다."):
        try:
            with st.status("관련 논문을 찾는 중...", expanded=False) as paper_status:
                found = collect_papers(item, progress=paper_status.write)
                paper_status.update(state="complete", label=(
                    f"논문 {len(found.indexed)}편을 색인했습니다: {titles_text(found.indexed, 3)}" if found.indexed
                    else "이미 찾아 둔 소설입니다" if found.cached
                    else "근거로 쓸 수 있는 논문 PDF를 찾지 못했습니다"))
        except MissingKeyError:
            st.session_state.pdf_notice = ("error", "API 키가 설정되지 않았습니다. `.env` 파일을 확인하세요.")
        except Exception:
            st.session_state.pdf_notice = ("error", "논문을 찾지 못했습니다. 네트워크 연결을 확인해 주세요.")

    notice = st.session_state.pop("pdf_notice", None)
    if notice:
        getattr(st, notice[0])(notice[1])

    collected_titles = doc_titles(item_id)
    st.markdown(
        f'<p class="nl-side-note">수집된 문서 {len(collected_titles)}건<br>'
        f'{esc(" · ".join(collected_titles))}</p>',
        unsafe_allow_html=True,
    )


# ── 원작 vs 영화 (F2010) ────────────────────────────────────────────
if view == "원작 vs 영화":
    films_ok = comparable_films(item)
    if not films_ok:
        st.info("이 소설은 위키백과 문서가 있는 영화판이 없어 원작-영화 비교표를 만들 수 없습니다. "
                "필름 스트립에서 밝게 표시된 영화만 비교할 수 있습니다.")
        st.stop()
    latest = max(range(len(films_ok)), key=lambda i: films_ok[i].get("year") or 0)
    col_film, col_btn = st.columns([3, 1], vertical_alignment="bottom")
    film = col_film.selectbox("비교할 영화", films_ok, index=latest, key=f"film_{item_id}",
                              format_func=lambda f: f["wiki_title"])
    if col_btn.button("비교표 만들기", width="stretch", type="primary"):
        try:
            with st.spinner("원작과 영화 문서를 항목별로 비교하는 중..."):
                text, srcs = compare_with_film(item, film)
            compares.insert(0, {"film": film["wiki_title"], "content": text, "sources": srcs})
        except Exception:
            st.error("비교표를 만들지 못했습니다. 잠시 후 다시 시도해 주세요.")
    if not compares:
        st.markdown(
            '<div class="nl-empty"><h3>원작과 영화를 나란히</h3>'
            "줄거리 전개, 결말, 주요 인물 설정, 시대·공간 배경을 두 문서의 근거로 비교합니다.</div>",
            unsafe_allow_html=True,
        )
    for c in compares:
        with st.container(border=True):
            st.markdown(f"**원작 vs 「{c['film']}」**")
            st.markdown(c["content"])
            render_sources(c["content"], c["sources"])
    st.stop()


# ── 질의응답 (F2009) ────────────────────────────────────────────────
if messages:
    _, col_clear = st.columns([5, 1])
    if col_clear.button("대화 지우기", width="stretch"):
        messages.clear()
        st.rerun()

for message in messages:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])
        if message["role"] == "assistant":
            render_sources(message["content"], message.get("sources", []))

if not messages:
    st.caption("이렇게 물어볼 수 있어요")
    cols = st.columns(2)
    for n, q in enumerate(example_questions(item)):
        cols[n % 2].button(q, key=f"ex_{item_id}_{n}", width="stretch", on_click=ask, args=(q,))

typed = st.chat_input("이 소설이나 영화에 대해 궁금한 점을 물어보세요")
question = typed or st.session_state.pop("pending_question", None)

if question:
    messages.append({"role": "user", "content": question})
    with st.chat_message("user"):
        st.markdown(question)

    with st.chat_message("assistant"):
        result_text, sources = "", []
        try:
            with st.status("관련 문서를 찾는 중...", expanded=False) as status:
                collected = collect_for_question(item, question, progress=status.write)
                if collected.indexed:
                    status.update(label=f"문서 {len(collected.indexed)}건을 추가로 수집했습니다: "
                                        f"{titles_text(collected.indexed)}",
                                  state="complete")
                else:
                    status.update(label=f"수집해 둔 위키 문서 {len(doc_titles(item_id))}건에서 찾았습니다",
                                  state="complete")
            with st.spinner("답변을 만드는 중..."):
                state = answer(item, question, collected.focus_doc_ids)
            result_text, sources = state["answer"], state["sources"]
        except MissingKeyError:
            st.error("API 키가 설정되지 않았습니다. `.env` 파일을 확인하세요.")
        except Exception:
            # 오류 추적 정보와 프롬프트는 화면에 내보내지 않는다. (NF2004)
            st.error("답변을 만들지 못했습니다. 잠시 후 다시 시도해 주세요.")

        if result_text:
            st.markdown(result_text)
            render_sources(result_text, sources)

    if result_text:
        messages.append({"role": "assistant", "content": result_text, "sources": sources})
        st.rerun()  # 예시 질문 버튼을 걷어 내고 대화를 다시 그린다
