"""키워드 점수 — 하이브리드 검색용.

의미 검색(임베딩)은 문맥에는 강하지만 '출신지'처럼 드물고 구체적인 단어를 놓칠 때가 있다.
예) "오노데라의 출신지는?" → 의미 검색 1위는 '오노데라'가 반복되는 출연진 목록, 정답 청크는 12위.

한국어 형태소 분석기 없이 쓰려고 2글자 묶음(바이그램)으로 겹침을 센다.
- 조사를 떼고, 의문사·서술어는 버린다.
- 이 소설 범위 청크에서 드문 바이그램일수록 점수를 크게 준다(IDF).
"""

import math
import re

JOSA = re.compile(r"(으로|에서|에게|까지|부터|과|와|은|는|이|가|을|를|의|에|도|로)$")
STOPWORDS = {
    "어떻게", "다른가", "다른", "무엇", "누구", "어디", "언제", "어떤", "얼마나", "있나", "인가",
    "무엇인가", "알려줘", "설명해줘", "있는가", "했나", "되나", "됐나", "이유",
}
NON_WORD = re.compile(r"[^가-힣a-zA-Z0-9]")


def _bigrams(word: str) -> list[str]:
    return [word[i:i + 2] for i in range(len(word) - 1)]


def query_terms(question: str) -> list[str]:
    words = [JOSA.sub("", w) for w in NON_WORD.sub(" ", question).split()]
    words = [w for w in words if len(w) >= 2 and w not in STOPWORDS]
    return list(dict.fromkeys(g for w in words for g in _bigrams(w)))


def text_terms(text: str) -> set[str]:
    return {g for w in NON_WORD.sub(" ", text).split() for g in _bigrams(w)}


def rank(question: str, texts: list[str]) -> list[tuple[int, float]]:
    """texts의 (인덱스, 점수)를 점수 높은 순으로. 점수 0은 뺀다."""
    terms = query_terms(question)
    if not terms or not texts:
        return []
    bags = [text_terms(t) for t in texts]
    n = len(texts)
    df = {g: sum(1 for b in bags if g in b) for g in terms}
    idf = {g: math.log(1 + n / df[g]) for g in terms if df[g]}
    scores = [(i, sum(idf[g] for g in idf if g in bag)) for i, bag in enumerate(bags)]
    return sorted((s for s in scores if s[1] > 0), key=lambda s: -s[1])
