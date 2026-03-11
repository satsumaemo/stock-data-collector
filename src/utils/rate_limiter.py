"""API 호출 속도 제한(Rate Limiter) 모듈.

토큰 버킷 알고리즘을 사용하여 API 호출 빈도를 제어한다.
KIS(초당 20회)와 DART(일 10,000건) 두 가지 프로파일을 지원하며,
동기/비동기 함수 모두에 ``@rate_limit`` 데코레이터로 적용할 수 있다.
"""

from __future__ import annotations

import asyncio
import functools
import threading
import time
from typing import Any, Callable

from src import settings


class RateLimiter:
    """토큰 버킷 알고리즘 기반 Rate Limiter.

    Args:
        max_tokens: 버킷의 최대 토큰 수.
        refill_rate: 초당 토큰 충전 속도.
        name: 디버깅용 이름.

    Example:
        >>> limiter = RateLimiter(max_tokens=20, refill_rate=20.0, name="KIS")
        >>> limiter.acquire()  # 토큰 1개 소비, 부족하면 대기
    """

    def __init__(self, max_tokens: int, refill_rate: float, name: str = "") -> None:
        self.max_tokens = max_tokens
        self.refill_rate = refill_rate
        self.name = name

        self._tokens = float(max_tokens)
        self._last_refill = time.monotonic()
        self._lock = threading.Lock()
        self._async_lock = asyncio.Lock()

    def _refill(self) -> None:
        """경과 시간에 따라 토큰을 충전한다."""
        now = time.monotonic()
        elapsed = now - self._last_refill
        self._tokens = min(self.max_tokens, self._tokens + elapsed * self.refill_rate)
        self._last_refill = now

    def acquire(self, tokens: int = 1) -> None:
        """동기 방식으로 토큰을 획득한다. 부족하면 충분해질 때까지 대기한다.

        Args:
            tokens: 소비할 토큰 수.
        """
        with self._lock:
            while True:
                self._refill()
                if self._tokens >= tokens:
                    self._tokens -= tokens
                    return
                # 필요한 토큰이 충전될 때까지 대기할 시간 계산
                wait_time = (tokens - self._tokens) / self.refill_rate
                # 락 해제 후 대기
                self._lock.release()
                time.sleep(wait_time)
                self._lock.acquire()

    async def async_acquire(self, tokens: int = 1) -> None:
        """비동기 방식으로 토큰을 획득한다. 부족하면 충분해질 때까지 대기한다.

        Args:
            tokens: 소비할 토큰 수.
        """
        async with self._async_lock:
            while True:
                self._refill()
                if self._tokens >= tokens:
                    self._tokens -= tokens
                    return
                wait_time = (tokens - self._tokens) / self.refill_rate
                # 비동기 대기 (다른 코루틴에 제어권 양보)
                self._async_lock.release()
                await asyncio.sleep(wait_time)
                await self._async_lock.acquire()

    @property
    def available_tokens(self) -> float:
        """현재 사용 가능한 토큰 수를 반환한다."""
        self._refill()
        return self._tokens


# --- 미리 설정된 프로파일 인스턴스 ---

_kis_cfg = settings.get("kis", {}).get("rate_limit", {})
_dart_cfg = settings.get("dart", {}).get("rate_limit", {})

# KIS: 초당 20회 → max_tokens=20, refill_rate=20.0/초
kis_limiter = RateLimiter(
    max_tokens=_kis_cfg.get("requests_per_second", 20),
    refill_rate=float(_kis_cfg.get("requests_per_second", 20)),
    name="KIS",
)

# DART: 일 10,000건 → max_tokens=10000, refill_rate=10000/(24*3600)≈0.1157/초
_dart_daily = _dart_cfg.get("requests_per_day", 10000)
dart_limiter = RateLimiter(
    max_tokens=_dart_daily,
    refill_rate=_dart_daily / 86400.0,
    name="DART",
)

# 이름으로 프로파일 조회
_PROFILES: dict[str, RateLimiter] = {
    "kis": kis_limiter,
    "dart": dart_limiter,
}


def rate_limit(profile: str = "kis") -> Callable:
    """API 호출 함수에 Rate Limit을 적용하는 데코레이터.

    동기 함수와 비동기(async) 함수 모두 자동으로 감지하여 처리한다.

    Args:
        profile: 사용할 Rate Limiter 프로파일 이름. ``"kis"`` 또는 ``"dart"``.

    Returns:
        데코레이터 함수.

    Example:
        >>> @rate_limit("kis")
        ... def get_price(stock_code: str) -> dict:
        ...     return requests.get(...).json()

        >>> @rate_limit("dart")
        ... async def get_financial(corp_code: str) -> dict:
        ...     async with aiohttp.ClientSession() as session:
        ...         ...
    """
    limiter = _PROFILES.get(profile)
    if limiter is None:
        raise ValueError(
            f"알 수 없는 Rate Limiter 프로파일: '{profile}'. "
            f"사용 가능: {list(_PROFILES.keys())}"
        )

    def decorator(func: Callable) -> Callable:
        if asyncio.iscoroutinefunction(func):

            @functools.wraps(func)
            async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                await limiter.async_acquire()
                return await func(*args, **kwargs)

            return async_wrapper

        @functools.wraps(func)
        def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
            limiter.acquire()
            return func(*args, **kwargs)

        return sync_wrapper

    return decorator
