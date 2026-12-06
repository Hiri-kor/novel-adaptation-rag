"""LLM 클라이언트와 JSON 응답 파싱."""

import json
import os
import re
from functools import lru_cache

from dotenv import load_dotenv
from langchain_openai import ChatOpenAI

import config
from store.vector import MissingKeyError

load_dotenv()


@lru_cache(maxsize=4)
def get_chat(model: str | None = None) -> ChatOpenAI:
    """model을 안 주면 CHAT_MODEL(검색어 추출·선별용 가벼운 모델).

    시간 제한이 지나면 SDK가 최대 2번 다시 보낸다 (config.CHAT_TIMEOUT 참고).
    """
    key = os.environ.get("GMS_KEY")
    if not key:
        raise MissingKeyError("GMS_KEY가 없습니다. .env를 확인하세요.")
    model = model or config.CHAT_MODEL
    timeout = config.CHAT_TIMEOUT if model == config.CHAT_MODEL else config.ANSWER_TIMEOUT
    return ChatOpenAI(model=model, api_key=key, base_url=config.GMS_BASE_URL, timeout=timeout, max_retries=2)


def get_answer_chat() -> ChatOpenAI:
    """근거를 해석해 답하는 단계(프롬프트 3, 비교표)용 모델."""
    return get_chat(getattr(config, "ANSWER_MODEL", None) or config.CHAT_MODEL)


@lru_cache(maxsize=1)
def get_claude():
    """GMS를 거치는 Claude 클라이언트 (공식 Anthropic SDK). 답변 모델 비교 실험(evaluate/compare_models.py)에 쓴다.

    GMS는 키를 x-api-key 헤더에서만 읽는다. anthropic SDK 2.x는 키를 Authorization 헤더로 보내므로
    x-api-key를 함께 실어 보낸다.
    """
    import anthropic

    key = os.environ.get("GMS_KEY")
    if not key:
        raise MissingKeyError("GMS_KEY가 없습니다. .env를 확인하세요.")
    return anthropic.Anthropic(api_key=key, base_url=config.GMS_CLAUDE_URL, default_headers={"x-api-key": key})


def parse_json_array(text: str) -> list:
    """LLM 출력에서 JSON 배열만 꺼낸다. ```json 코드블록이나 앞뒤 설명이 붙어도 처리한다."""
    match = re.search(r"\[.*\]", text, re.DOTALL)
    if not match:
        return []
    try:
        value = json.loads(match.group(0))
    except json.JSONDecodeError:
        return []
    return value if isinstance(value, list) else []


def parse_json_object(text: str) -> dict:
    """LLM 출력에서 JSON 객체 하나를 꺼낸다. 실패하면 빈 dict."""
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        return {}
    try:
        value = json.loads(match.group(0))
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}
