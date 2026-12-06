"""검증 캡처용 앱 화면 자동 실행 (docs/검증결과.md 캡처 목록 중 화면 캡처)

터미널 단계는 evaluate/capture_steps.py, 앱 화면은 이 스크립트가 맡는다.
Streamlit 앱과 웹 화면(F2013)을 띄우고, Playwright로 설치된 Edge를 조작해 docs/images/에 저장한다.

준비 (검증용 도구라 requirements.txt에는 넣지 않았다):
    pip install playwright           # 브라우저는 받지 않는다. 설치된 Microsoft Edge를 쓴다.

실행 (novel-lab 폴더):
    python -m evaluate.capture_app              # 전부
    python -m evaluate.capture_app status web   # 이름으로 골라서

장면
    status     4-4_status.png         처음 고르는 소설의 문서 수집 진행 상태
    author     4-2_queries_author.png 처음 묻는 작가 질문 — 진행 상태를 펼친 화면
    separate   4-4_chat_separate.png  소설 A → B → A로 돌아왔을 때 A의 대화만 남아 있는 화면
    finder     4-4_finder_1~3.png     이런 소설 찾기 3종
    compare    4-4_compare.png        일본 침몰 2006 비교표와 근거
    papers     4-5_papers.png         논문 PDF가 인용된 답변 (F2016)
    pdf        4-5_pdf.png            PDF를 올리고 질문한 답변 (F2016)
    nokey      4-4_no_key.png         API 키 없이 실행한 안내
    web        4-5_web_chat.png, 4-5_web_compare.png  HTML·CSS·JS 화면 (F2013)

캡처를 위해 던진 질문이 새로 수집한 문서(pdf 장면의 시험용 PDF 포함)는 끝난 뒤 지운다.
"""

import json
import os
import re
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import requests
from playwright.sync_api import Page, sync_playwright

import config

ROOT = Path(__file__).resolve().parent.parent
IMAGES = ROOT / "docs" / "images"
PY = sys.executable

JURASSIC, JAPAN = "쥬라기 공원 (소설)", "일본 침몰"
Q_ESCAPE = "공룡이 탈출한 원인은 소설과 영화에서 어떻게 다른가?"
Q_JAPAN = "주인공 오노데라의 출신지는 원작과 2006년 영화에서 어떻게 다른가?"


# ── 서버 ────────────────────────────────────────────────────────────
@contextmanager
def server(args: list[str], port: int, env: dict | None = None):
    proc = subprocess.Popen([PY, "-m", *args], cwd=ROOT, env={**os.environ, **(env or {})},
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(60):
            try:
                requests.get(f"http://localhost:{port}", timeout=2)
                break
            except requests.RequestException:
                time.sleep(1)
        yield f"http://localhost:{port}"
    finally:
        proc.terminate()
        proc.wait(timeout=30)


def streamlit(port: int, env: dict | None = None):
    return server(["streamlit", "run", "app.py", "--server.port", str(port), "--server.headless", "true"],
                  port, env)


# ── Streamlit 조작 ──────────────────────────────────────────────────
def wait_idle(page: Page, timeout: float = 300) -> None:
    """스크립트 실행이 끝나 잠시 그대로일 때까지 기다린다 (답변 후 st.rerun까지 포함)."""
    deadline = time.time() + timeout
    quiet = 0
    page.wait_for_timeout(800)
    while time.time() < deadline:
        state = page.get_attribute('[data-testid="stApp"]', "data-test-script-state")
        quiet = quiet + 1 if state == "notRunning" else 0
        if quiet >= 3:
            return
        page.wait_for_timeout(700)
    raise TimeoutError("앱이 응답하지 않습니다")


def pick_novel(page: Page, title: str) -> None:
    page.locator('[data-testid="stSidebar"] [data-testid="stSelectbox"]').first.click()
    page.keyboard.type(title)
    page.wait_for_timeout(600)
    page.keyboard.press("Enter")
    wait_idle(page)


def view(page: Page, name: str) -> None:
    page.locator('[data-testid="stButtonGroup"] button', has_text=name).first.click()
    wait_idle(page)


def ask(page: Page, question: str) -> None:
    box = page.locator('[data-testid="stChatInputTextArea"]')
    box.fill(question)
    box.press("Enter")
    wait_idle(page)


def open_last(page: Page, text: str) -> None:
    target = page.get_by_text(re.compile(text)).last
    target.scroll_into_view_if_needed()
    target.click()
    page.wait_for_timeout(600)


def shot(page: Page, name: str) -> None:
    page.wait_for_timeout(500)
    page.screenshot(path=str(IMAGES / name))
    print(f"  저장 {name}")


# ── 캡처가 남긴 수집 결과 되돌리기 ──────────────────────────────────
@contextmanager
def restore_collection(item_title: str):
    """이 장면에서 새로 생긴 이 소설의 외부 문서와 질문 기록을 끝난 뒤 지운다."""
    from data_prep.novels import load_items
    from store.vector import delete_doc, get_store

    item = next(it for it in load_items() if it["title"] == item_title)
    store = get_store(config.DOC_COLLECTION)

    def doc_ids() -> set[str]:
        return {m["doc_id"] for m in store.get(where={"item_id": item["id"]}, include=["metadatas"])["metadatas"]}

    before_docs = doc_ids()
    before_cache = json.loads(config.COLLECT_CACHE.read_text(encoding="utf-8")).get(item["id"])
    try:
        yield
    finally:
        for doc_id in doc_ids() - before_docs:
            delete_doc(item["id"], doc_id)
        cache = json.loads(config.COLLECT_CACHE.read_text(encoding="utf-8"))
        if before_cache is None:
            cache.pop(item["id"], None)
        else:
            cache[item["id"]] = before_cache
        config.COLLECT_CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")


# ── 장면 ────────────────────────────────────────────────────────────
def scene_status(page: Page) -> None:
    pick_novel(page, "노르웨이의 숲 (소설)")
    open_last(page, "새로 수집했습니다")
    shot(page, "4-4_status.png")


def scene_author(page: Page) -> None:
    """처음 묻는 작가 질문. 답변 후에는 진행 상태가 사라지므로 처리 중에 펼쳐서 찍는다."""
    pick_novel(page, "노르웨이의 숲 (소설)")
    box = page.locator('[data-testid="stChatInputTextArea"]')
    box.fill("작가 무라카미 하루키의 다른 대표작은?")
    box.press("Enter")
    page.get_by_text("관련 문서를 찾는 중").last.click(timeout=60000)
    page.get_by_text(re.compile("검색 중|가져오는 중")).last.wait_for(timeout=120000)
    page.wait_for_timeout(1500)
    shot(page, "4-2_queries_author.png")
    wait_idle(page)


def scene_separate(page: Page) -> None:
    pick_novel(page, JURASSIC)
    ask(page, Q_ESCAPE)
    pick_novel(page, JAPAN)
    ask(page, Q_JAPAN)
    pick_novel(page, JURASSIC)
    open_last(page, "답변에 사용한 근거")
    shot(page, "4-4_chat_separate.png")


def scene_finder(page: Page) -> None:
    view(page, "이런 소설 찾기")
    for n, condition in enumerate(["1990년대에 출간된 미국 과학 소설", "1990년대 미국 소설",
                                   "2000년 이후 영화화된 일본 소설"], 1):
        page.locator('[data-testid="stTextInput"] input').fill(condition)
        page.locator('[data-testid="stFormSubmitButton"] button').click()
        wait_idle(page)
        shot(page, f"4-4_finder_{n}.png")


def scene_compare(page: Page) -> None:
    pick_novel(page, JAPAN)
    view(page, "원작 vs 영화")
    page.get_by_role("button", name="비교표 만들기").click()
    wait_idle(page)
    open_last(page, "답변에 사용한 근거")
    shot(page, "4-4_compare.png")


def scene_papers(page: Page) -> None:
    pick_novel(page, "채식주의자 (소설)")
    ask(page, "주인공 영혜가 고기를 거부하는 것은 연구자들에게 어떤 의미로 해석되나?")
    open_last(page, "답변에 사용한 근거")
    shot(page, "4-5_papers.png")


def scene_pdf(page: Page) -> None:
    """시험용 PDF(2쪽에만 고유한 문장)를 올리고 그 내용을 묻는다."""
    pdf = make_test_pdf(page)
    pick_novel(page, JURASSIC)
    page.locator('[data-testid="stSidebar"] input[type="file"]').set_input_files(str(pdf))
    wait_idle(page)
    page.get_by_text(re.compile("청크를 색인했습니다|이미 색인된")).first.wait_for(timeout=60000)
    ask(page, "올린 해설 자료에서는 소설 속 공룡 DNA의 빠진 서열을 무엇으로 채운다고 하나?")
    open_last(page, "답변에 사용한 근거")
    shot(page, "4-5_pdf.png")


def scene_nokey(page: Page) -> None:
    shot(page, "4-4_no_key.png")


def scene_web(page: Page) -> None:
    """웹 화면: 검색창 자동완성으로 소설을 고르고, 질문하고, 인용 번호를 눌러 근거를 펼친다. 이어서 비교표."""
    page.locator(".spine").first.wait_for(timeout=60000)
    page.fill("#novel-search", JAPAN)
    page.locator("#novel-options li[data-id]").first.wait_for()
    page.keyboard.press("Enter")
    page.locator("#suggest .chip").first.wait_for(timeout=120000)
    page.fill("#question", Q_JAPAN)
    page.keyboard.press("Enter")
    page.locator(".a .sources, .a .no-cite").last.wait_for(timeout=240000)
    cite = page.locator(".a .cite").last
    if cite.count():
        cite.click()
        page.wait_for_timeout(800)
    shot(page, "4-5_web_chat.png")
    page.click("#tab-compare")
    page.click("#compare-go")
    page.locator(".compare .sources, .compare .no-cite").first.wait_for(timeout=240000)
    page.locator(".compare .sources summary").first.click()
    page.wait_for_timeout(400)
    page.screenshot(path=str(IMAGES / "4-5_web_compare.png"), full_page=True)
    print("  저장 4-5_web_compare.png")


def make_test_pdf(page: Page) -> Path:
    """2쪽짜리 시험용 PDF. 내용은 소설의 실제 설정(호박 속 모기 → 공룡 DNA, 개구리 DNA로 보완).
    지금 열린 브라우저로 만든다."""
    out = ROOT / "chroma_capture_test.pdf"
    html = ("<html><head><meta charset='utf-8'><style>body{font-family:'Malgun Gothic';font-size:14pt}"
            ".p{page-break-after:always}</style></head><body>"
            "<div class='p'><h1>쥬라기 공원 해설 (기능 시험용)</h1><p>PDF 출처 결합 기능을 시험하는 문서이다. "
            "1쪽에는 개요만 있다.</p></div><div><p>소설의 핵심 설정은 호박 속에 갇힌 모기의 피에서 공룡 DNA를 얻고, "
            "빠진 유전자 서열을 개구리 DNA로 채워 공룡을 복원한다는 것이다.</p></div></body></html>")
    context = page.context.browser.new_context()
    maker = context.new_page()
    maker.set_content(html)
    maker.pdf(path=str(out))
    context.close()
    return out


STREAMLIT_SCENES = {
    "status": (scene_status, "노르웨이의 숲 (소설)"),
    "author": (scene_author, "노르웨이의 숲 (소설)"),
    "separate": (scene_separate, None),
    "finder": (scene_finder, None),
    "compare": (scene_compare, None),
    "papers": (scene_papers, "채식주의자 (소설)"),
    "pdf": (scene_pdf, JURASSIC),
}


def main() -> None:
    wanted = sys.argv[1:] or [*STREAMLIT_SCENES, "nokey", "web"]
    IMAGES.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")

        def new_page(url: str, height: int = 1100) -> Page:
            page = browser.new_page(viewport={"width": 1280, "height": height})
            page.goto(url)
            page.wait_for_timeout(1500)
            return page

        streamlit_wanted = [s for s in wanted if s in STREAMLIT_SCENES]
        if streamlit_wanted:
            with streamlit(8611) as url:
                for name in streamlit_wanted:
                    fn, restore = STREAMLIT_SCENES[name]
                    print(f"[{name}]")
                    page = new_page(url, 1400 if name in ("compare", "separate") else 1100)
                    wait_idle(page)
                    if restore:
                        with restore_collection(restore):
                            fn(page)
                    else:
                        fn(page)
                    page.close()
        if "nokey" in wanted:
            print("[nokey]")
            with streamlit(8612, env={"GMS_KEY": ""}) as url:
                page = new_page(url)
                wait_idle(page)
                scene_nokey(page)
        if "web" in wanted:
            print("[web]")
            with server(["uvicorn", "server.api:app", "--port", "8613"], 8613) as url:
                scene_web(new_page(url, 1300))
        browser.close()
    (ROOT / "chroma_capture_test.pdf").unlink(missing_ok=True)


if __name__ == "__main__":
    main()
