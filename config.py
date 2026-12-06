"""프로젝트 설정. 값을 바꿔 비교할 수 있도록 코드가 아닌 여기서 관리한다. (F2005, F2006)"""

from pathlib import Path

ROOT = Path(__file__).parent
DATA_DIR = ROOT / "data"

# ── 항목(소설) 수집 기준 ────────────────────────────────────────────
# 한국어 위키백과에서 아래 분류에 속한 문서를 합집합으로 모은다.
SOURCE_CATEGORIES = [
    "영화화된 소설",
    "영화화된 미국 소설",
    "영화화된 영국 소설",
    "영화화된 일본 소설",
    "영화화된 스웨덴 소설",
    "영화화된 캐나다 소설",
]
# Wikidata에서도 후보를 더한다: 영화의 원작(P144)이면서 형식(P7937)이 소설·중편소설인 작품 중
# 한국어 위키 문서가 있는 것. 분류만으로는 414편이었고, Wikidata를 더해 602편, 영화 분류 역추적을 더해 675편이 됐다.
WIKIDATA_NOVEL_FORMS = ["Q8261", "Q149537"]  # 소설, 중편소설
WIKIDATA_SOURCE = "Wikidata (P144 원작 · P7937 소설)"  # novels.json에 남길 출처 이름
# 영화 분류 역추적: 「○○의 소설을 바탕으로 한 영화」 분류의 영화 문서에서 {{원작|작가|소설|[[제목]]}} 틀로
# 원작 소설을 찾는다. Wikidata에 원작(P144) 관계가 없는 영화(특히 한국 영화)의 원작이 여기서 잡힌다.
FILM_CATEGORY_PATTERN = r".+의 (웹 )?소설을 바탕으로 한 영화"
REVERSE_SOURCE = "영화 분류 역추적 ({{원작}} 틀)"
# 이 크기(바이트) 미만 문서는 정의 한두 줄뿐이라 항목에서 제외한다.
# 한글은 1자 ≈ 3바이트이므로 1500바이트 ≈ 500자.
MIN_DOC_BYTES = 1500
# 다만 한국어 위키 영화 문서가 있으면 영화 문서가 근거를 보태므로 이 크기부터 인정한다.
MIN_DOC_BYTES_WITH_FILM = 1000
NOVELS_JSON = DATA_DIR / "novels.json"

# ── LLM / 임베딩 (GMS) ──────────────────────────────────────────────
GMS_BASE_URL = "https://gms.ssafy.io/gmsapi/api.openai.com/v1/"
CHAT_MODEL = "gpt-5.4-nano"
ANSWER_MODEL = "gpt-6-luna"  # 근거 해석 단계(답변·비교표·탐색 판정·논문 선별). 10-22 gpt-5.4-mini에서 교체 (docs/answer_model_check.md)
EMBED_MODEL = "text-embedding-3-small"
# GMS 게이트웨이가 가끔 요청을 20~30초 붙잡았다가 504/502를 돌려준다(10-22 측정, 설계문서 9.16).
# 짧은 호출(CHAT_MODEL)은 이 시간이 지나면 끊고 다시 보낸다. 답변 모델은 비교표가 40초 넘게 걸릴 수 있어 길게 둔다.
CHAT_TIMEOUT = 15
ANSWER_TIMEOUT = 120
GMS_CLAUDE_URL = "https://gms.ssafy.io/gmsapi/api.anthropic.com"  # Claude 모델 (답변 모델 비교 실험용)

# 임베딩 모델이 바뀌면 벡터 차원도 바뀌므로 컬렉션 이름에 모델명을 넣어 섞이지 않게 한다.
META_COLLECTION = f"novel_meta__{EMBED_MODEL}"
DOC_COLLECTION = f"novel_docs__{EMBED_MODEL}"

# ── 청킹 / 검색 ─────────────────────────────────────────────────────
CHUNK_SIZE = 1000
CHUNK_OVERLAP = 200
TOP_K = 5

# ── Vector DB ──────────────────────────────────────────────────────
CHROMA_DIR = ROOT / "chroma_db"

# ── 외부 문서 수집 (F2003 ~ F2005) ─────────────────────────────────
MAX_QUERIES = 3  # 프롬프트 1이 뽑을 검색어 최대 개수
SEARCH_LIMIT = 5  # 검색어 하나당 위키 후보 수
MAX_SELECT = 3  # 프롬프트 2가 검색어 하나당 고를 문서 최대 수
MAX_DOC_CHARS = (
    20000  # 관련 문서 본문 상한. 선택한 소설 자체 문서에는 적용하지 않는다(F2004).
)
COLLECT_CACHE = DATA_DIR / "collect_cache.json"

# ── 논문 PDF 수집 (F2016) ──────────────────────────────────────────
OPENALEX_URL = "https://api.openalex.org/works"
PAPER_SEARCH_LIMIT = 8  # 검색어 하나당 OpenAlex 후보 수
PAPER_MAX_SELECT = 3  # 소설 하나당 색인할 논문 최대 수
PAPER_PICK = 6  # 선별 프롬프트가 고를 최대 수. PDF를 못 받는 논문이 많아 여분을 둔다
PAPER_MAX_PAGES = 40  # 논문 PDF에서 색인할 최대 쪽 수 (참고문헌·부록까지 넣지 않으려고)
PAPER_MAX_BYTES = 20 * 1024 * 1024  # 내려받을 PDF 최대 크기
# 이용 조건을 확인할 수 있는 라이선스만 수집한다 (NF2007). OpenAlex의 license 값 기준.
PAPER_LICENSE_PREFIXES = ("cc-", "cc0", "public-domain")
# PDF 근거 자리. 영어 논문 청크는 한국어 질문과의 유사도가 한국어 위키 청크보다 낮게 나와 Top-k에서
# 밀리므로, PDF가 있는 소설은 PDF 안에서만 따로 검색해 이만큼 근거에 더한다. 0이면 끈다.
PDF_SLOTS = 2

# ── 검색 방식 (F2014) ───────────────────────────────────────────────
SEARCH_TYPE = "hybrid"  # "similarity" 또는 "mmr"
MMR_FETCH_K = 30  # MMR이 먼저 가져올 후보 수
MMR_LAMBDA = 0.5  # 1에 가까울수록 관련도, 0에 가까울수록 다양성 우선
HYBRID_KEYWORD_SLOTS = 2  # hybrid 검색에서 키워드 점수로 채울 근거 자리 수
HYBRID_BASE = "mmr"  # hybrid의 의미 검색 부분: "similarity" 또는 "mmr" (F2014, 설계문서 5.3)
