"""검증 캡처용 터미널 단계 자동 실행 (docs/검증결과.md 캡처 목록 A 단계)

실행 (novel-lab 폴더, 가상환경 활성화 상태):
    python -m evaluate.capture_steps            # 처음부터
    python -m evaluate.capture_steps --from 10  # 10번 단계부터
    python -m evaluate.capture_steps --auto --from 1 --to 4   # 1~4번 단계만 (메타 색인)
    python -m evaluate.capture_steps --dry-run  # 실행하지 않고 순서만 출력
    python -m evaluate.capture_steps --auto     # 멈추지 않고, 각 단계 출력을 터미널 모양 PNG로 docs/images/에 저장

각 단계 명령을 실행한 뒤 캡처할 파일명을 보여 주고 Enter를 기다린다.
config.py 변경과 chroma_db 이름 바꾸기는 스크립트가 하고,
끝나거나 오류·Ctrl+C로 멈춰도 원래 config.py와 chroma_db를 되돌린다.
"""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config.py"
CHROMA = ROOT / "chroma_db"
CHROMA_BAK = ROOT / "chroma_db_bak"

JURASSIC = "쥬라기 공원 (소설)"
JAPAN = "일본 침몰"
Q_JAPAN = "주인공 오노데라의 출신지는 원작과 2006년 영화에서 어떻게 다른가?"
Q_AUTHOR = "작가 마이클 크라이튼의 다른 대표작은?"
Q_ESCAPE = "공룡이 탈출한 원인은 소설과 영화에서 어떻게 다른가?"
Q_UNKNOWN = "이 소설 원서 초판의 첫 인쇄 부수는 몇 부였나?"  # 위키·논문·서지정보 어디에도 없는 질문

DRY_RUN = "--dry-run" in sys.argv
AUTO = "--auto" in sys.argv
IMAGES = ROOT / "docs" / "images"
LOG = IMAGES / "capture_log.txt"
_buffer: list[str] = []   # --auto: 현재 단계의 터미널 출력


def say(text: str = "") -> None:
    print(text)
    if AUTO:
        _buffer.append(text)


# ── 설정 변경 ───────────────────────────────────────────────────────
def set_config(**values) -> None:
    """config.py의 `이름 = 값` 줄을 바꾼다. 주석은 유지한다."""
    text = CONFIG.read_text(encoding="utf-8")
    for name, value in values.items():
        pattern = re.compile(rf"^({name}\s*=\s*)([^#\n]*?)(\s*(#.*)?)$", re.MULTILINE)
        if not pattern.search(text):
            raise SystemExit(f"config.py에서 {name} 줄을 찾지 못했습니다.")
        text = pattern.sub(lambda m: f"{m.group(1)}{value!r}{m.group(3)}", text, count=1)
    if DRY_RUN:
        print(f"   (설정) {values}")
        return
    CONFIG.write_text(text, encoding="utf-8")


def run(*args: str) -> None:
    command = [sys.executable, "-m", *args]
    shown = "python -m " + " ".join(f'"{a}"' if " " in a else a for a in args)
    say(f"$ {shown}")
    if DRY_RUN:
        return
    if not AUTO:
        print()
        subprocess.run(command, cwd=ROOT, check=False)
        return
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    done = subprocess.run(command, cwd=ROOT, check=False, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", env=env)
    out = (done.stdout + done.stderr).rstrip()
    print(out)
    _buffer.extend(out.splitlines())
    say("")


def clear() -> None:
    if not DRY_RUN:
        os.system("cls" if os.name == "nt" else "clear")


def save_png(filename: str) -> None:
    """--auto: 지금까지의 단계 출력을 터미널 모양 이미지로 저장한다."""
    from PIL import Image, ImageDraw, ImageFont

    lines = [ln.replace("\t", "    ") for ln in _buffer] or [""]
    font = None
    for name in ("D2Coding.ttf", "malgun.ttf", "gulim.ttc"):
        try:
            font = ImageFont.truetype(str(Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / name), 15)
            break
        except OSError:
            continue
    font = font or ImageFont.load_default()
    line_h, pad = 22, 18
    width = max(int(ImageDraw.Draw(Image.new("RGB", (1, 1))).textlength(ln, font=font)) for ln in lines)
    img = Image.new("RGB", (min(max(width + pad * 2, 700), 2400), line_h * len(lines) + pad * 2), "#1e1e1e")
    draw = ImageDraw.Draw(img)
    for i, ln in enumerate(lines):
        color = "#7ec699" if ln.startswith("$ ") else "#d4d4d4"
        draw.text((pad, pad + i * line_h), ln, fill=color, font=font)
    for name in filename.split(" / "):
        img.save(IMAGES / name)
        with LOG.open("a", encoding="utf-8") as f:
            f.write(f"saved {name}\n")


def pause(filename: str) -> None:
    if AUTO:
        save_png(filename)
        return
    print("\n" + "─" * 60)
    print(f"  ▶ 지금 캡처: docs/images/{filename}")
    print("    (Win+Shift+S로 찍어 저장한 뒤 Enter)")
    print("─" * 60)
    if not DRY_RUN:
        input()


# ── 단계 정의 ───────────────────────────────────────────────────────
def hide_chroma() -> None:
    say("   chroma_db → chroma_db_bak (메타 색인 0건 상태 만들기)")
    if not DRY_RUN:
        if CHROMA_BAK.exists():
            raise SystemExit("chroma_db_bak이 이미 있습니다. 이전 실행이 남긴 것인지 확인하세요.")
        CHROMA.rename(CHROMA_BAK)


def restore_chroma() -> None:
    if DRY_RUN or not CHROMA_BAK.exists():
        return
    print("   임시 chroma_db 삭제 → chroma_db_bak을 chroma_db로 복구")
    if CHROMA.exists():
        shutil.rmtree(CHROMA)
    CHROMA_BAK.rename(CHROMA)


STEPS = [
    # (번호, 설명, 실행 함수, 캡처 파일명 또는 None)
    (1, "메타 색인 0건 상태 만들기", hide_chroma, None),
    (2, "메타 색인 1차", lambda: run("store.index_meta"), "4-1_index_first.png"),
    (3, "메타 색인 2차 (청크 수 불변)", lambda: run("store.index_meta"), "4-1_index_second.png"),
    (4, "원래 색인 복구", restore_chroma, None),
    (5, "그래프 구조", lambda: run("rag.graph", "--show"), "4-3_graph.png"),
    (6, "쥬라기 공원 외부 문서 초기화", lambda: run("collect.pipeline", JURASSIC, "--reset"), None),
    (7, "청크 1000/200 색인", lambda: run("collect.pipeline", JURASSIC, "줄거리는?"), "4-2_chunk_1000.png"),
    (8, "청크 500/100 색인", lambda: (
        set_config(CHUNK_SIZE=500, CHUNK_OVERLAP=100),
        run("collect.pipeline", JURASSIC, "--reset"),
        run("collect.pipeline", JURASSIC, "줄거리는?"),
    ), "4-2_chunk_500.png"),
    (9, "청크 1000/200 복구 후 초기화", lambda: (
        set_config(CHUNK_SIZE=1000, CHUNK_OVERLAP=200),
        run("collect.pipeline", JURASSIC, "--reset"),
    ), None),
    (10, "작가 질문 수집 1차", lambda: run("collect.pipeline", JURASSIC, Q_AUTHOR), "4-2_collect_first.png"),
    (11, "작가 질문 수집 2차 (캐시)", lambda: run("collect.pipeline", JURASSIC, Q_AUTHOR), "4-2_collect_second.png"),
    (12, "유사도 검색 k=5", lambda: run("rag.graph", JAPAN, Q_JAPAN),
     "4-3_topk5.png / 4-5_similarity.png"),
    (13, "MMR 검색 k=5", lambda: run("rag.graph", JAPAN, Q_JAPAN, "--mmr"), "4-5_mmr.png"),
    (14, "하이브리드 검색 k=5", lambda: run("rag.graph", JAPAN, Q_JAPAN, "--hybrid"), "4-5_hybrid.png"),
    (15, "유사도 검색 k=10", lambda: (
        set_config(TOP_K=10),
        run("rag.graph", JAPAN, Q_JAPAN),
    ), "4-3_topk10.png"),
    (16, "설정 원래대로 복구 (hybrid · k=5)", None, None),
    (17, "근거 번호와 근거 목록", lambda: run("rag.graph", JURASSIC, Q_ESCAPE), "4-3_cite_match.png"),
    (18, "문서에 없는 질문", lambda: run("rag.graph", JURASSIC, Q_UNKNOWN), "4-3_not_found.png"),
]


def main() -> None:
    start, end = 1, len(STEPS)
    if "--from" in sys.argv:
        start = int(sys.argv[sys.argv.index("--from") + 1])
    if "--to" in sys.argv:  # 예) --from 1 --to 4: 메타 색인 캡처만. 6~9단계는 쥬라기 공원 외부 문서를 초기화한다.
        end = int(sys.argv[sys.argv.index("--to") + 1])

    original = CONFIG.read_text(encoding="utf-8")
    if AUTO:
        IMAGES.mkdir(parents=True, exist_ok=True)
        LOG.write_text("start\n", encoding="utf-8")

    def restore_config() -> None:
        if not DRY_RUN and CONFIG.read_text(encoding="utf-8") != original:
            CONFIG.write_text(original, encoding="utf-8")
            print("   config.py 원래대로 복구")

    try:
        # 1~15단계는 유사도 검색·청크 1000/200·k=5에서 시작한다. (12~15의 비교 기준)
        if start <= 15:
            set_config(SEARCH_TYPE="similarity", TOP_K=5, CHUNK_SIZE=1000, CHUNK_OVERLAP=200)
        for number, title, action, filename in STEPS:
            if number < start or number > end:
                continue
            clear()
            _buffer.clear()
            print(f"[{number}/{len(STEPS)}] {title}")
            if AUTO:
                with LOG.open("a", encoding="utf-8") as f:
                    f.write(f"step {number} {title}\n")
            if number == 16:
                restore_config()
            elif action:
                action()
            if filename:
                pause(filename)
        print("\n완료. config.py와 chroma_db는 원래 상태입니다.")
        if AUTO:
            with LOG.open("a", encoding="utf-8") as f:
                f.write("done\n")
    except KeyboardInterrupt:
        print("\n중단했습니다.")
    except Exception as e:  # --auto 진행 기록에 남긴다
        if AUTO:
            with LOG.open("a", encoding="utf-8") as f:
                f.write(f"error {type(e).__name__}: {e}\n")
        raise
    finally:
        restore_config()
        restore_chroma()


if __name__ == "__main__":
    main()
