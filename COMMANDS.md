# 명령 모음

모든 명령은 **프로젝트 폴더에서** 실행합니다. 폴더 경로에 한글이 있어도 동작하도록 Chroma에 상대 경로를 넘기므로, 다른 폴더에서 실행하면 색인을 찾지 못합니다.

## 1. 처음 한 번: 설치

```bash
python -m venv .venv
.venv\Scripts\Activate.ps1            # PowerShell
source .venv/Scripts/activate         # Git Bash   (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
```

필요할 때만 추가로 설치합니다.

```bash
pip install playwright     # 검증 화면 캡처 (evaluate.capture_app) — 브라우저는 설치된 Edge를 씀
pip install anthropic      # 답변 모델 비교 실험 (evaluate.compare_models) — Claude 호출
```

## 2. 처음 한 번: 키 설정

```bash
copy .env.example .env     # PowerShell (Git Bash: cp .env.example .env)
```

`.env`를 열어 값을 채웁니다.

| 이름 | 필수 | 쓰임 |
|---|---|---|
| `GMS_KEY` | 필수 | GMS 키 (GPT·임베딩·Claude) |
| `WIKI_CONTACT` | 권장 | 위키백과 API 연락처 (영문 이메일) |
| `NL_KEY` | 선택 | 국립중앙도서관 인증키 — 한국어판 출판사·번역자 |
| `LANGSMITH_*` | 선택 | LangSmith 실행 기록 추적 |

## 3. 처음 한 번: 데이터 준비와 색인

```bash
python -m data_prep.build_novels     # (생략 가능) 소설 목록 새로 수집 → data/novels.json. 5~6분, 키 불필요
python -m store.index_meta           # 소설 메타데이터 색인. 두 번 실행해도 675건 그대로
python -m collect.bundle             # 미리 받아 둔 논문 PDF 43편 색인 (data/papers/)
```

`data/novels.json`은 이미 들어 있으므로 첫 줄은 건너뛰어도 됩니다. 위키 문서와 국립중앙도서관 출간 정보는 미리 모으지 않고, 앱에서 소설을 고르거나 질문할 때 모읍니다.

## 4. 앱 실행

```bash
streamlit run app.py                                   # Streamlit 화면
python -m uvicorn server.api:app --port 8000           # HTML·CSS·JS 화면 → http://localhost:8000 (API 형식: /docs)
```

끌 때는 실행한 터미널에서 `Ctrl+C`.

## 5. 동작 확인·진단

```bash
# RAG 파이프라인
python -m rag.graph --show                                       # LangGraph 구조 (retrieve → generate)
python -m rag.graph "쥬라기 공원 (소설)" "공룡이 탈출한 원인은 소설과 영화에서 어떻게 다른가?"
python -m rag.graph "쥬라기 공원 (소설)" "질문" --context        # 모델에 들어간 근거 원문까지 출력
python -m rag.graph "쥬라기 공원 (소설)" "질문" --mmr            # 이번만 MMR 검색 (--hybrid도 가능)
python -m rag.graph "쥬라기 공원 (소설)" "질문" --model gpt-5.4-nano   # 이번만 답변 모델 변경

# 문서 수집
python -m collect.pipeline "쥬라기 공원 (소설)" "질문"           # 검색어·색인한 문서·버린 후보
python -m collect.pipeline "쥬라기 공원 (소설)" --reset          # 이 소설의 외부 문서·수집 기록 초기화 (논문·출간 정보도 지워짐)
python -m collect.nlk "앵무새 죽이기"                            # 국립중앙도서관에서 걸러진 한국어판 판본 (색인하지 않음)
python -m collect.papers "쥬라기 공원 (소설)"                    # 관련 논문 PDF 찾아 색인 (한 번 찾은 소설은 건너뜀)
python -m collect.papers "쥬라기 공원 (소설)" --again            # 기존 논문을 지우고 다시 찾기
python -m collect.papers --batch data/papers/novels.txt          # 목록의 소설 논문을 한꺼번에 수집 (끊겨도 이어서)
python -m collect.pdf "쥬라기 공원 (소설)" 해설.pdf               # 가진 PDF 올리기
python -m collect.bundle "채식주의자 (소설)"                     # 이 소설의 PDF 묶음만 색인

# 검색·기능
python -m store.inspect_rank "일본 침몰" "질문" "고베시 출신"     # 키워드가 든 청크의 검색 순위
python -m service.features "1990년대에 출간된 미국 과학 소설"     # 조건 탐색: 해석·필터·판정 단계별 출력
```

## 6. 평가·검증 (결과는 docs/에 저장)

```bash
python -m evaluate.compare_rag                       # RAG 전후 답변 비교 → docs/rag_comparison_*.md
python -m evaluate.run_tests --dry-run              # 검증 테스트(T01~T19 중 답변 모델을 거치는 18개) 목록만
python -m evaluate.run_tests                         # 위 18개 × 2회 → docs/test_runs/*.json (GMS 크레딧 약 300)
python -m evaluate.check_answer_model                # 답변 모델 교체 전 점검 → docs/answer_model_check/
python -m evaluate.measure_latency                   # 응답 시간(NF2001): 대표 질문 4개 × 5회, 단계별 → docs/test_runs/latency_*.json (약 100)
python -m evaluate.compare_models --dry-run          # 답변 모델 비교: 질문·근거만 확인 (호출 없음)
python -m evaluate.compare_models --set claude       # 답변 모델 비교: Claude 5개 설정 (GMS 크레딧 약 3,700)
python -m evaluate.compare_models --set gpt          # 답변 모델 비교: GMS GPT 후보 (약 1,450)
python -m evaluate.capture_steps --auto              # 검증 캡처: 터미널 단계 18개 → docs/images/
python -m evaluate.capture_steps --auto --from 1 --to 4   # 메타 색인 캡처만 (6~9단계는 쥬라기 공원 외부 문서를 초기화함)
python -m evaluate.capture_steps --dry-run           # 단계 목록만 보기
python -m evaluate.capture_app                       # 검증 캡처: 앱·웹 화면 13장
python -m evaluate.capture_app web                   # 장면 골라서 (status author separate finder compare papers pdf nokey web)
```

## 7. 코드 점검

```bash
python -m pip install pyflakes && python -m pyflakes app.py config.py collect data_prep evaluate rag server service store
```
