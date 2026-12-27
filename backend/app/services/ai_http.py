"""DeepSeek / OpenAI 兼容 API 的共享 HTTP 会话（按线程隔离连接复用）。"""

from __future__ import annotations

import threading
from time import sleep
from typing import Any

import requests
from requests.adapters import HTTPAdapter

_thread_local = threading.local()


def get_ai_session() -> requests.Session:
    session = getattr(_thread_local, "session", None)
    if session is None:
        session = requests.Session()
        adapter = HTTPAdapter(pool_connections=16, pool_maxsize=16)
        session.mount("https://", adapter)
        session.mount("http://", adapter)
        _thread_local.session = session
    return session


def reset_ai_session() -> None:
    session = getattr(_thread_local, "session", None)
    if session is not None:
        try:
            session.close()
        except Exception:
            pass
        _thread_local.session = None


def post_ai_json(
    url: str,
    *,
    headers: dict[str, str],
    payload: dict[str, Any],
    timeout: int | tuple[int, int],
    attempts: int = 2,
) -> requests.Response:
    last_exc: Exception | None = None
    total_attempts = max(1, attempts)
    for index in range(total_attempts):
        try:
            response = get_ai_session().post(url, headers=headers, json=payload, timeout=timeout)
            if (response.status_code == 429 or response.status_code >= 500) and index + 1 < total_attempts:
                sleep(1)
                continue
            response.raise_for_status()
            return response
        except requests.RequestException as exc:
            last_exc = exc
            if isinstance(exc, requests.ConnectionError):
                reset_ai_session()
            if index + 1 >= total_attempts:
                break
            sleep(1)
    raise last_exc or RuntimeError("AI request failed")
