import json
import threading
import time
from datetime import datetime, timezone

from openai import APIConnectionError, APIStatusError, OpenAI, RateLimitError

from config import DATA, LLM_BASE_URL, LLM_MODEL, openai_api_key

_client = None
_lock = threading.Lock()
USAGE_LOG = DATA / "llm_usage.jsonl"


def client() -> OpenAI:
    global _client
    if _client is None:
        _client = OpenAI(api_key=openai_api_key(), base_url=LLM_BASE_URL, max_retries=0, timeout=180)
    return _client


def parse(system: str, user: str, schema, *, tag: str, model: str = LLM_MODEL, attempts: int = 4):
    """Structured Outputs로 schema(pydantic) 형식의 응답을 받는다."""
    for attempt in range(attempts):
        try:
            resp = client().chat.completions.parse(
                model=model,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                response_format=schema,
            )
            _log(tag, model, resp.usage)
            msg = resp.choices[0].message
            if msg.parsed is None:
                raise ValueError(f"응답 파싱 실패: {msg.refusal or msg.content[:200]}")
            return msg.parsed
        except (RateLimitError, APIConnectionError) as e:
            wait = 2 ** attempt * 5
        except APIStatusError as e:
            if e.status_code < 500:
                raise
            wait = 2 ** attempt * 5
        except ValueError:
            if attempt == attempts - 1:
                raise
            wait = 1
        time.sleep(wait)
    raise RuntimeError(f"LLM 호출 실패: {tag}")


def _log(tag, model, usage):
    row = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "tag": tag, "model": model,
           "input": usage.prompt_tokens, "output": usage.completion_tokens,
           "cached": getattr(usage.prompt_tokens_details, "cached_tokens", 0) or 0}
    with _lock, USAGE_LOG.open("a") as f:
        f.write(json.dumps(row) + "\n")
