"""Development-stage authentication and per-IP analysis limits."""

import os
import secrets
import time
from collections import defaultdict, deque
from math import ceil
from pathlib import Path
from threading import Lock

from dotenv import load_dotenv
from fastapi import Header, HTTPException, Request

load_dotenv(dotenv_path=Path(__file__).with_name(".env"), override=False)

API_TOKEN = os.environ.get("BETA_API_TOKEN", "").strip()
RATE_LIMIT = int(os.environ.get("BETA_ANALYZE_RATE_LIMIT", "10"))
RATE_WINDOW_SECONDS = int(os.environ.get("BETA_ANALYZE_RATE_WINDOW_SECONDS", "3600"))
# 말하기 전사와 카드 다시 고르기는 분석과 다른 한도를 쓴다.
# 전사를 여러 번 다시 시도해도 다음 녹음 분석이 막히지 않게 하기 위해서다.
TRANSCRIBE_RATE_LIMIT = int(os.environ.get("BETA_TRANSCRIBE_RATE_LIMIT", "30"))
CARDS_RATE_LIMIT = int(os.environ.get("BETA_CARDS_RATE_LIMIT", "20"))

for _name, _value in (
    ("BETA_ANALYZE_RATE_LIMIT", RATE_LIMIT),
    ("BETA_ANALYZE_RATE_WINDOW_SECONDS", RATE_WINDOW_SECONDS),
    ("BETA_TRANSCRIBE_RATE_LIMIT", TRANSCRIBE_RATE_LIMIT),
    ("BETA_CARDS_RATE_LIMIT", CARDS_RATE_LIMIT),
):
    if _value < 1:
        raise ValueError(f"{_name} must be greater than zero")

_requests_by_bucket = defaultdict(lambda: defaultdict(deque))
_requests_lock = Lock()


def _require_token(authorization: str | None) -> None:
    if len(API_TOKEN) < 32:
        raise HTTPException(
            status_code=503,
            detail="Analysis API is not configured with a sufficiently long BETA_API_TOKEN",
        )

    expected = f"Bearer {API_TOKEN}"
    if authorization is None or not secrets.compare_digest(authorization, expected):
        raise HTTPException(
            status_code=401,
            detail="A valid bearer token is required",
            headers={"WWW-Authenticate": "Bearer"},
        )


def _enforce_rate_limit(request: Request, bucket: str, limit: int, label: str) -> None:
    client_ip = request.client.host if request.client else "unknown"
    now = time.monotonic()
    with _requests_lock:
        requests_by_ip = _requests_by_bucket[bucket]
        for ip, recent_requests in tuple(requests_by_ip.items()):
            while recent_requests and now - recent_requests[0] >= RATE_WINDOW_SECONDS:
                recent_requests.popleft()
            if not recent_requests:
                del requests_by_ip[ip]

        requests = requests_by_ip[client_ip]
        if len(requests) >= limit:
            retry_after = max(1, ceil(RATE_WINDOW_SECONDS - (now - requests[0])))
            raise HTTPException(
                status_code=429,
                detail=f"{label} request limit reached; try again later",
                headers={"Retry-After": str(retry_after)},
            )
        requests.append(now)


def require_analysis_access(
    request: Request,
    authorization: str | None = Header(default=None),
) -> None:
    _require_token(authorization)
    _enforce_rate_limit(request, "analyze", RATE_LIMIT, "Analysis")


def require_transcribe_access(
    request: Request,
    authorization: str | None = Header(default=None),
) -> None:
    _require_token(authorization)
    _enforce_rate_limit(request, "transcribe", TRANSCRIBE_RATE_LIMIT, "Transcription")


def require_cards_access(
    request: Request,
    authorization: str | None = Header(default=None),
) -> None:
    _require_token(authorization)
    _enforce_rate_limit(request, "cards", CARDS_RATE_LIMIT, "Card selection")
