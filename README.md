# 원작과 각색 — 영화화된 소설 RAG 지식 서비스

SSAFY AI 코어 프로젝트 2회차 · RAG 기반 도메인 지식 서비스

SSAFY 16기 AI 코어 프로젝트로 개인 진행한 결과물을 SSAFY GitLab에서 옮겨 왔습니다. (2026.10)

영화로 만들어진 소설 675편과 그 영화에 대해 묻고 답하는 서비스입니다.
한국어 위키백과 문서를 근거로 답하고, 답변이 실제로 인용한 문서의 제목과 원문 링크를 함께 보여 줍니다.
문서에 없는 내용은 지어내지 않고 "제공된 문서에서 확인되지 않습니다"라고 답합니다.

```
질문: 「일본 침몰」 주인공 오노데라의 출신지는 원작과 2006년 영화에서 어떻게 다른가?
답변: 원작에서는 오노데라가 고베시 출신이고, 2006년 영화에서는 아이즈 지방의 양조장 아들로 바뀌었습니다. [근거 7]
근거: [근거 7] 일본 침몰 (2006년 영화) · 위키백과 · 영화 · 원문 링크
```

같은 질문을 RAG 없이 물으면 모델은 실행할 때마다 "홋카이도 / 도쿄", "홋카이도 / 아오모리", "홋카이도 / 오키나와"처럼 다른 오답을 자신 있게 냈습니다. ([RAG 전후 비교](docs/rag_comparison_20261021_155815.md) 참고)

---

## 도메인

| 항목 | 내용 |
|---|---|
| 도메인 | 영화화된 소설과 원작-각색 정보 |
| 항목 | 소설 675편 — 한국어 위키백과 「영화화된 소설」 분류 6개 + Wikidata에서 영화의 원작인 소설 + 「○○의 소설을 바탕으로 한 영화」 분류 영화의 원작. 문서 1,500바이트 이상(한국어 영화 문서가 있으면 1,000바이트 이상) |
| 항목 메타데이터 | 제목 · 작가 · 출간연도 · 원작국 · 분류 · 영화화 작품(제목·개봉연도) · 소개 |
| 외부 문서 | 한국어 위키백과(소설 문서, 영화 문서, 질문에 따라 작가·배경 문서) + 국립중앙도서관 ISBN 서지정보(한국어판 판본) + PDF(오픈 액세스 논문, 사용자가 올린 자료) |
| 위험 도메인 여부 | 해당 없음 (건강·금융 조언이 아니므로 면책 문구 불필요) |

---

## 기능

### 필수 기능

| 번호 | 기능 | 구현 |
|---|---|---|
| F2001 | 항목 메타데이터 적재 | `data_prep/build_novels.py` 수집 → `data/novels.json`, `data_prep/novels.py` 색인 텍스트 구성 |
| F2002 | 메타데이터 색인 (RAG 1) | `store/index_meta.py` — 소설 1편 = 청크 1개, id = 소설 id (재실행 시 덮어쓰기) |
| F2003 | 검색어 추출 (프롬프트 1) | `collect/pipeline.py` `extract_queries` |
| F2004 | 외부 문서 수집 (프롬프트 2) | `collect/pipeline.py` `collect_base`, `select_candidates` |
| F2005 | 외부 문서 색인 (RAG 2) | `store/vector.py` `index_doc` — 청크 id = 소설id:문서id:순번 |
| F2006 | 근거 검색 및 병합 | `rag/graph.py` `retrieve` |
| F2007 | 근거 기반 답변 (프롬프트 3) | `rag/graph.py` `generate` — LangGraph retrieve → generate |
| F2008 | 근거 표시 | `rag/graph.py` `cited_sources` — 실제 인용한 [근거 N]만 표시 |
| F2009 | 항목 선택 및 질의응답 | `app.py` — 소설별 대화 기록 분리 |
| F2010 | 도메인 특화 기능 | **원작 vs 영화 비교표** (`service/features.py` `compare_with_film`) |
| F2011 | 조건 기반 항목 탐색 | **이런 소설 찾기** (`service/features.py` `find_novels`) |
| F2012 | 진행 상태 및 안내 | `app.py` — 수집·답변 진행 표시(완료 시 수집된 문서 제목 표시, 사이드바에 수집 문서 목록), 목록·색인·키 누락 안내 |

### 심화 기능

| 번호 | 기능 | 구현 |
|---|---|---|
| F2013 | HTML/CSS/JS 프론트엔드 | `web/` 화면 + `server/api.py` FastAPI. 원작(종이)과 영화(스크린)를 맞붙인 소설 화면, 제목 자동완성, 인용 번호를 누르면 근거가 펼쳐지는 답변. 질의응답·비교표·조건 탐색·PDF 추가를 모두 제공 (설계문서 7.1) |
| F2014 | MMR 검색 | 기본 검색이 MMR Top-k + 키워드 점수 상위 2개(`SEARCH_TYPE = "hybrid"`, `HYBRID_BASE = "mmr"`). MMR만(`"mmr"`)·유사도만(`"similarity"`)으로도 바꿔 비교할 수 있다 (설계문서 5.3) |
| F2015 | RAG 전후 품질 비교 | `evaluate/compare_rag.py` → `docs/rag_comparison_*.md` |
| F2016 | 여러 종류 문서 출처 결합 | 위키백과 + **공공데이터: 국립중앙도서관 ISBN 서지정보**(`collect/nlk.py`, 한국어판 출판사·번역자·발행일) + PDF. PDF는 **사용자가 올린 파일**(`collect/pdf.py`)과 **OpenAlex에서 자동으로 찾은 오픈 액세스 논문**(`collect/papers.py`). 쪽 단위 청킹, 근거에 "PDF · 올린 자료 / PDF · 논문"과 "제목 N쪽" 표시 (설계문서 3.4, 3.5) |

---

## 프로젝트 구조

수집 · 색인 · 검색 · 생성 · UI의 책임을 모듈로 나누고, 도메인(소설)에 묶인 코드는 `data_prep/`에 모았습니다. (NF2005)

```
novel-lab/
├── app.py                  UI (Streamlit)
├── config.py               청크 크기·Top-k·검색 방식·모델 등 모든 설정
├── data_prep/              데이터 준비 — 도메인 의존 코드는 여기에만
│   ├── build_novels.py     위키백과·Wikidata에서 소설 메타데이터 수집
│   ├── novels.py           항목 로드, 색인 텍스트 구성, 조건 판정 규칙
│   └── wiki_client.py      위키백과·Wikidata API 호출 (User-Agent, 재시도, 호출 간격)
├── collect/                외부 문서 수집
│   ├── wikipedia.py        문서 출처 1: 위키백과 검색·본문 가져오기
│   ├── pdf.py              문서 출처 2: PDF 쪽별 텍스트 추출·색인 (F2016)
│   ├── papers.py           문서 출처 2: OpenAlex 오픈 액세스 논문 검색·선별·내려받기 (F2016)
│   ├── nlk.py              문서 출처 3: 국립중앙도서관 ISBN 서지정보 — 한국어 출간 정보 (F2016)
│   ├── bundle.py           미리 받아 둔 PDF 묶음(data/papers/) 저장·색인 (F2004)
│   └── pipeline.py         기본 수집 · 질문별 수집 · 캐시
├── store/                  Vector Store
│   ├── vector.py           컬렉션, 색인, 유사도·MMR·하이브리드 검색
│   ├── keyword.py          하이브리드 검색용 키워드 점수
│   ├── index_meta.py       메타데이터 색인 실행
│   └── inspect_rank.py     진단: 특정 청크의 검색 순위 확인
├── rag/                    RAG 파이프라인
│   ├── graph.py            LangGraph retrieve → generate, 근거 표시
│   ├── prompts.py          프롬프트 전부
│   └── llm.py              LLM 클라이언트, JSON 파싱
├── service/features.py     원작-영화 비교표, 조건 기반 탐색
├── server/api.py           웹 화면용 API 서버 — 요청·응답 형식 정의 (F2013)
├── web/                    HTML · CSS · JavaScript 화면 (F2013)
├── evaluate/compare_rag.py RAG 전후 비교
├── data/novels.json        수집한 소설 메타데이터 (출처·라이선스·수집 기준 포함)
├── data/papers/            미리 받아 둔 논문 PDF와 목록 manifest.json (출처·라이선스)
└── docs/                   요구사항 정의서 · RAG 설계문서 · 검증 결과 · RAG 전후 비교
```

---

## 실행 방법

### 1. 설치

```bash
python -m venv .venv
source .venv/Scripts/activate        # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

Python 3.10 이상. 라이브러리 버전은 `requirements.txt`에 고정했습니다.

### 2. 환경 변수

`.env.example`을 `.env`로 복사하고 값을 채웁니다. `.env`는 `.gitignore`에 포함되어 저장소에 올라가지 않습니다. (NF2003)

```
GMS_KEY=발급받은_키
WIKI_CONTACT=your-email@example.com
```

`WIKI_CONTACT`는 위키백과 API 정책상 User-Agent에 넣는 연락처입니다. 없으면 요청 수가 크게 제한됩니다.

`NL_KEY`(선택)는 국립중앙도서관 Open API 인증키입니다(nl.go.kr 회원가입 → 인증키 신청). 넣으면 처음 질문할 때 그 소설의 한국어판 출판사·번역자·발행일을 가져와 근거로 씁니다. 없으면 이 출처만 건너뜁니다. `python -m collect.nlk "소설 제목"`으로 걸러진 판본을 미리 볼 수 있습니다.

(선택) `.env`에 `LANGSMITH_TRACING=true`, `LANGSMITH_API_KEY`, `LANGSMITH_PROJECT`를 넣으면 LangSmith(필수 라이브러리)로 프롬프트 1·2·3과 LangGraph retrieve → generate 실행 기록을 추적할 수 있습니다. 코드 변경은 필요 없습니다. 추적 기록은 LangSmith 화면에만 남고 서비스 화면에는 나오지 않습니다 (NF2004).

### 3. 데이터 준비 및 색인

모든 명령은 프로젝트 폴더에서 실행합니다.

```bash
python -m data_prep.build_novels     # ① 소설 메타데이터 수집 → data/novels.json (약 3~4분, 키 불필요)
python -m store.index_meta           # ② 메타데이터 색인 (RAG 1). 두 번 실행해도 청크 수 불변
python -m collect.bundle             # ③ 미리 받아 둔 논문 PDF 묶음 색인 (data/papers/, F2004·F2016)
```

`data/novels.json`은 저장소에 포함되어 있으므로 ①은 생략할 수 있습니다. 위키 문서는 계속 편집되므로, 결과를 재현하려면 포함된 파일을 쓰는 편이 정확합니다.

③을 뺀 외부 문서(RAG 2)는 미리 수집하지 않습니다. 앱에서 소설을 고르면 소설·영화 문서를, 질문하면 그 질문에 필요한 문서를 그때 수집해 색인하고, 한 번 수집한 것은 다시 수집하지 않습니다.

### 4. 앱 실행

```bash
streamlit run app.py
```

HTML·CSS·JavaScript 화면(F2013)으로 실행하려면:

```bash
python -m uvicorn server.api:app --port 8000   # → http://localhost:8000 (API 형식: /docs)
```

두 화면은 같은 색인과 같은 RAG 파이프라인을 씁니다. 서버는 터미널에서 `Ctrl+C`로 끕니다.

**PDF 근거 추가 (F2016)** — 소설을 고른 뒤 사이드바에서

- **관련 논문 PDF 찾기**: OpenAlex에서 이 소설을 다룬 오픈 액세스 논문(CC·퍼블릭 도메인만)을 찾아 최대 3편을 색인합니다. 소설 하나에 20초~1분 걸리고, 한 번 찾은 소설은 다시 찾지 않습니다.
- **PDF 자료 추가**: 직접 가진 해설·논문 PDF를 올립니다.

```bash
python -m collect.papers "쥬라기 공원 (소설)"            # 논문 검색·선별·색인 결과 출력
python -m collect.papers "쥬라기 공원 (소설)" --again    # 기존 논문을 지우고 다시 찾기
python -m collect.pdf "쥬라기 공원 (소설)" 해설.pdf       # 가진 PDF 올리기
```

**미리 받아 둔 PDF 묶음 (F2004 "제공된 문서 묶음")** — 시연할 소설은 논문을 미리 받아 두면, 처음 묻는 순간에도 기다리지 않고 외부 API 장애와 무관하게 같은 근거가 나옵니다.

```bash
python -m collect.papers --batch data/papers/novels.txt   # 목록의 소설 20편 논문을 미리 수집 (끊겨도 다시 실행하면 이어서)
python -m collect.bundle                                  # data/papers/의 PDF 묶음을 색인 (chroma_db를 새로 만든 뒤)
```

- 받은 PDF는 `data/papers/<소설 id>/`에, 출처·라이선스는 `data/papers/manifest.json`에 남습니다.
- 직접 구한 PDF(예: RISS·KCI의 한국어 논문)는 `data/papers/` 아래에 두고 `manifest.json`에 `{"item_title", "title", "file", "url", "license", "source": "manual"}` 한 줄을 추가한 뒤 `python -m collect.bundle`을 실행합니다. 라이선스가 CC 계열·퍼블릭 도메인이 아니면 색인하지 않습니다.
- `chroma_db/`는 저장소에 포함되지 않지만 `data/papers/manifest.json`은 남으므로, `store.index_meta` → `collect.bundle` 두 명령으로 같은 근거를 다시 만듭니다. 저장소에는 PDF 파일이 없으며, `collect.bundle`이 `manifest.json`의 `pdf_url`에서 다시 받습니다.

> 폴더 경로에 한글이 있어도(예: `novel-lab - 복사본`) 동작하도록 Chroma에는 상대 경로를 넘깁니다. **명령은 항상 프로젝트 폴더에서 실행하세요.** (설계문서 9.10)

### 진단·검증용 명령

```bash
python -m rag.graph --show                                      # LangGraph 구조 출력
python -m rag.graph "쥬라기 공원 (소설)" "질문"                   # 근거 목록·답변·인용 근거 출력
python -m rag.graph "쥬라기 공원 (소설)" "질문" --context        # 모델에 들어간 근거 원문까지 출력
python -m collect.pipeline "쥬라기 공원 (소설)" "질문"            # 검색어·색인 문서·버린 후보 출력
python -m collect.pipeline "쥬라기 공원 (소설)" --reset           # 이 소설의 외부 문서·수집 기록 초기화
python -m collect.nlk "앵무새 죽이기"                             # 국립중앙도서관에서 걸러진 한국어판 판본 (색인하지 않음)
python -m store.inspect_rank "일본 침몰" "질문" "고베시 출신"      # 키워드가 든 청크의 검색 순위
python -m service.features "1990년대에 출간된 미국 과학 소설"      # 조건 해석·필터·LLM 판정 단계별 출력
python -m evaluate.compare_rag                                  # RAG 전후 비교 → docs/rag_comparison_*.md
python -m evaluate.capture_steps --auto                         # 검증 캡처: 터미널 단계 → docs/images/
python -m evaluate.capture_app                                  # 검증 캡처: 앱·웹 화면 (pip install playwright, Edge 사용)
python -m evaluate.compare_models --set claude                  # 답변 모델 비교: Claude (pip install anthropic, GMS 크레딧 약 3,700)
python -m evaluate.compare_models --set gpt                     # 답변 모델 비교: GMS GPT 후보 (약 1,450) → docs/model_comparison_*.md
```

---

## 주요 설정 (`config.py`)

| 설정 | 값 | 이유 |
|---|---|---|
| `CHUNK_SIZE` / `CHUNK_OVERLAP` | 1000 / 200 | 위키 절 하나가 대개 한두 청크에 들어가는 크기 |
| `TOP_K` | 5 | 10으로 늘려도 정답 청크는 안 들어오고 무관한 청크만 늘었다 |
| `SEARCH_TYPE` / `HYBRID_BASE` | `hybrid` / `mmr` | MMR로 고른 Top-k + 키워드 점수 상위 2개. 유사도·MMR만으로는 놓친 질문을 해결하면서, 같은 문서 청크가 근거에 몰리지 않게 함 |
| `CHAT_MODEL` | gpt-5.4-nano | 검색어 추출·후보 선별처럼 짧고 자주 호출하는 단계 |
| `ANSWER_MODEL` | gpt-6-luna | 근거 해석 단계. nano는 근거에 있는 내용을 "확인되지 않음"으로 답했다. 10-22에 gpt-5.4-mini에서 교체: 근거 밖 답이 없고 크레딧 1/14, 대신 답변이 평균 3.5초 느림 ([점검 결과](docs/answer_model_check.md)) |
| `EMBED_MODEL` | text-embedding-3-small | large 대비 비용 1/10. 컬렉션 이름에 모델명을 넣어 차원이 섞이지 않게 함 |

값을 정한 과정과 비교 결과는 [RAG 설계문서](docs/RAG_설계문서.md) 5장, 겪은 문제와 해결은 9장에 있습니다.

---

## 데이터 · 문서의 출처와 이용 조건 (NF2007)

| 출처 | 쓰임 | 이용 조건 |
|---|---|---|
| 한국어 위키백과 (ko.wikipedia.org) | 소설 목록·분류·도입부, 외부 문서 본문 | CC BY-SA 4.0 — 출처 표기, 동일조건변경허락. 화면의 모든 근거에 원문 링크 표시 |
| Wikidata (wikidata.org) | 소설을 원작으로 한 영화 (P144 원작) 와 개봉연도 | CC0 |
| 사용자가 올린 PDF | 해설·논문 등 추가 근거 (F2016) | 올리는 사람이 이용 권한을 확인. 근거에 파일명·쪽 번호 표시 |
| 국립중앙도서관 ISBN 서지정보 (seoji.nl.go.kr) | 소설의 한국어판 판본 — 제목·저작자(번역자)·출판사·발행일·ISBN (F2016) | 인증키 필요. 판본의 사실 정보만 쓰고 출판사가 작성한 책 소개·요약은 쓰지 않음. 근거에 출처 표시 |
| OpenAlex (openalex.org) | 소설을 다룬 오픈 액세스 논문 검색 (F2016) | 메타데이터 CC0 |
| 오픈 액세스 논문 PDF | 논문 본문 (F2016) | CC 라이선스·퍼블릭 도메인으로 확인된 사본만 수집. 청크에 라이선스 기록, 근거에 원문 링크 표시 |

- 수집 시 User-Agent에 프로젝트명과 연락처를 넣고, 429 응답에는 `Retry-After`만큼 기다려 재시도하며, 요청 사이에 0.5초 간격을 둡니다. (NF2006)
- 소설 **본문**은 수집하지 않습니다. 위키백과의 줄거리 요약과 해설만 사용합니다.
- `data/novels.json`에 출처, 라이선스, 수집일, 수집 기준이 함께 기록되어 있습니다.

---

## 문서

| 문서 | 내용 |
|---|---|
| [명령 모음](COMMANDS.md) | 설치·색인·실행·진단·검증 명령을 한곳에 |
| [요구사항 정의서](docs/요구사항정의서.md) | 도메인 조건 충족 근거, 기능·비기능 요구사항 |
| [RAG 설계문서](docs/RAG_설계문서.md) | 컬렉션 구조, 수집·청킹·색인 흐름, 프롬프트, 설정값 근거, 겪은 문제와 해결 |
| [검증 결과](docs/검증결과.md) | 확인 항목별 결과, 요구사항 대조표, 테스트 결과표, 제출 전 점검 목록 |
| `docs/rag_comparison_*.md` | RAG 전후 답변 비교 (실행별 결과) |
| [답변 모델 비교 1 (Claude)](docs/model_comparison_20261022_151339.md), [2 (GPT)](docs/model_comparison_gpt_20261022_160641.md) | 같은 근거로 답변 모델을 비교한 결과와 모델 선택 근거 |
