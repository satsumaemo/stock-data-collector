"""한국투자증권(KIS) API 인증 모듈.

OAuth2 토큰 발급/캐싱/갱신/폐기 및 요청 헤더 생성을 담당한다.
모의투자/실전투자 환경을 자동으로 구분하여 올바른 Base URL을 사용한다.

토큰 캐싱:
    발급받은 토큰은 ``config/token_cache.json`` 에 저장되어
    프로그램 재시작 시 유효한 토큰을 재사용한다.
    만료 30분 전에 자동으로 갱신한다.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import requests

from src import CONFIG_DIR, settings
from src.utils.logger import get_logger

logger = get_logger(__name__)

# 만료 전 갱신 여유 시간 (30분)
_REFRESH_MARGIN = timedelta(minutes=30)

# 토큰 캐시 파일 경로
_TOKEN_CACHE_PATH = CONFIG_DIR / "token_cache.json"


@dataclass
class KISToken:
    """KIS API 접근 토큰 정보."""

    access_token: str = ""
    token_type: str = "Bearer"
    expires_at: str = ""  # ISO 형식 문자열로 저장 (JSON 직렬화 호환)

    def _expires_at_dt(self) -> datetime:
        """만료 시각을 datetime 객체로 반환한다."""
        if not self.expires_at:
            return datetime.min
        try:
            return datetime.fromisoformat(self.expires_at)
        except ValueError:
            return datetime.min

    @property
    def is_expired(self) -> bool:
        """토큰이 만료되었는지 여부를 반환한다."""
        return datetime.now() >= self._expires_at_dt()

    @property
    def needs_refresh(self) -> bool:
        """토큰이 만료 임박(30분 이내) 또는 이미 만료되었는지 반환한다."""
        expires = self._expires_at_dt()
        if expires == datetime.min:
            return True
        return datetime.now() >= (expires - _REFRESH_MARGIN)

    @property
    def is_valid(self) -> bool:
        """유효한 토큰인지(값이 있고 만료되지 않음) 반환한다."""
        return bool(self.access_token) and not self.is_expired


class KISAuth:
    """한국투자증권 API 인증 관리자.

    환경 변수에서 APP_KEY, APP_SECRET, 계좌번호를 읽고,
    모의투자/실전투자 여부에 따라 적절한 Base URL을 선택한다.
    토큰은 ``config/token_cache.json`` 에 캐싱되어 재사용된다.
    """

    def __init__(self) -> None:
        self.app_key: str = os.getenv("KIS_APP_KEY", "")
        self.app_secret: str = os.getenv("KIS_APP_SECRET", "")
        self.account_no: str = os.getenv("KIS_ACCOUNT_NO", "")
        # .env 값에 괄호 설명이 포함될 수 있으므로 첫 단어만 추출
        _paper_raw = os.getenv("KIS_IS_PAPER_TRADING", "true").split()[0].lower()
        self.is_paper: bool = _paper_raw == "true"

        kis_cfg = settings.get("kis", {})
        env = "paper" if self.is_paper else "real"
        self.base_url: str = kis_cfg.get(env, {}).get("base_url", "")
        self.endpoints: dict = kis_cfg.get("endpoints", {})
        self._token_expires_in: int = kis_cfg.get("token_expires_in", 86400)

        self._token = self._load_cached_token()

        env_label = "모의투자" if self.is_paper else "실전투자"
        logger.info("KIS 인증 관리자 초기화 (환경: %s, URL: %s)", env_label, self.base_url)

    # ------------------------------------------------------------------ #
    #  토큰 캐시 관리
    # ------------------------------------------------------------------ #

    def _load_cached_token(self) -> KISToken:
        """캐시 파일에서 토큰을 로드한다. 유효하면 재사용, 아니면 빈 토큰 반환."""
        if not _TOKEN_CACHE_PATH.exists():
            logger.debug("토큰 캐시 파일이 없습니다: %s", _TOKEN_CACHE_PATH)
            return KISToken()

        try:
            data = json.loads(_TOKEN_CACHE_PATH.read_text(encoding="utf-8"))
            token = KISToken(
                access_token=data.get("access_token", ""),
                token_type=data.get("token_type", "Bearer"),
                expires_at=data.get("expires_at", ""),
            )
            if token.is_valid:
                logger.info(
                    "캐시된 토큰 로드 완료 (만료: %s, 갱신 필요: %s)",
                    token.expires_at,
                    token.needs_refresh,
                )
                return token
            logger.info("캐시된 토큰이 만료되었습니다. 새로 발급합니다.")
        except (json.JSONDecodeError, KeyError) as e:
            logger.warning("토큰 캐시 파일 파싱 실패: %s", e)

        return KISToken()

    def _save_token_cache(self) -> None:
        """현재 토큰을 캐시 파일에 저장한다."""
        try:
            _TOKEN_CACHE_PATH.write_text(
                json.dumps(asdict(self._token), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            logger.debug("토큰 캐시 저장 완료: %s", _TOKEN_CACHE_PATH)
        except OSError as e:
            logger.warning("토큰 캐시 저장 실패: %s", e)

    # ------------------------------------------------------------------ #
    #  토큰 발급 / 갱신 / 폐기
    # ------------------------------------------------------------------ #

    def get_access_token(self) -> str:
        """유효한 접근 토큰을 반환한다.

        만료 30분 전이면 자동으로 갱신하고, 만료되었으면 재발급한다.
        최대 3회 재시도하며, 재시도 전 캐시 파일도 다시 확인한다.
        """
        if self._token.needs_refresh:
            self._issue_token_with_retry()
        return self._token.access_token

    def _issue_token_with_retry(self, max_retries: int = 3) -> None:
        """토큰 발급을 재시도 로직으로 감싼다.

        1) 캐시 파일에서 유효한 토큰 재로드 시도
        2) 실패 시 최대 max_retries회 새로 발급 시도 (1초 간격)
        """
        # 먼저 캐시 파일에서 다시 로드 시도 (다른 프로세스가 갱신했을 수 있음)
        cached = self._load_cached_token()
        if cached.is_valid and not cached.needs_refresh:
            self._token = cached
            logger.info("캐시 파일에서 유효한 토큰 재로드 성공")
            return

        last_error: Exception | None = None
        for attempt in range(1, max_retries + 1):
            try:
                self._issue_token()
                return  # 성공
            except Exception as e:
                last_error = e
                if attempt < max_retries:
                    logger.warning(
                        "KIS 토큰 발급 실패 (시도 %d/%d): %s - 1초 후 재시도",
                        attempt, max_retries, e,
                    )
                    time.sleep(1)

        logger.error("KIS 토큰 발급 실패 (%d회 재시도 후): %s", max_retries, last_error)
        raise last_error  # type: ignore[misc]

    def _issue_token(self) -> None:
        """OAuth2 접근 토큰을 발급받는다.

        Raises:
            requests.HTTPError: API 요청 실패 시.
        """
        url = f"{self.base_url}{self.endpoints.get('token', '/oauth2/tokenP')}"
        payload = {
            "grant_type": "client_credentials",
            "appkey": self.app_key,
            "appsecret": self.app_secret,
        }
        logger.info("KIS 접근 토큰 발급 요청: %s", url)

        try:
            resp = requests.post(url, json=payload, timeout=10)
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as e:
            logger.error("KIS 토큰 발급 실패: %s", e)
            raise

        expires_at = datetime.now() + timedelta(seconds=self._token_expires_in)
        self._token = KISToken(
            access_token=data["access_token"],
            token_type=data.get("token_type", "Bearer"),
            expires_at=expires_at.isoformat(),
        )
        self._save_token_cache()
        logger.info("KIS 접근 토큰 발급 완료 (만료: %s)", self._token.expires_at)

    def revoke_token(self) -> None:
        """발급된 접근 토큰을 폐기한다."""
        if not self._token.access_token:
            return

        url = f"{self.base_url}{self.endpoints.get('token_revoke', '/oauth2/revokeP')}"
        payload = {
            "appkey": self.app_key,
            "appsecret": self.app_secret,
            "token": self._token.access_token,
        }
        logger.info("KIS 접근 토큰 폐기 요청")
        try:
            resp = requests.post(url, json=payload, timeout=10)
            resp.raise_for_status()
        except requests.RequestException as e:
            logger.error("KIS 토큰 폐기 실패: %s", e)
            raise

        self._token = KISToken()
        # 캐시 파일도 삭제
        if _TOKEN_CACHE_PATH.exists():
            _TOKEN_CACHE_PATH.unlink()
        logger.info("KIS 접근 토큰 폐기 완료")

    # ------------------------------------------------------------------ #
    #  Hashkey
    # ------------------------------------------------------------------ #

    def get_hashkey(self, body: dict) -> str:
        """주문 등에서 필요한 hashkey를 발급받는다.

        Args:
            body: hashkey 생성 대상 요청 본문 딕셔너리.

        Returns:
            hashkey 문자열.

        Raises:
            requests.HTTPError: API 요청 실패 시.
        """
        url = f"{self.base_url}{self.endpoints.get('hashkey', '/uapi/hashkey')}"
        headers = {
            "content-type": "application/json; charset=utf-8",
            "appkey": self.app_key,
            "appsecret": self.app_secret,
        }
        logger.debug("hashkey 발급 요청")

        try:
            resp = requests.post(url, json=body, headers=headers, timeout=10)
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as e:
            logger.error("hashkey 발급 실패: %s", e)
            raise

        hashkey = data.get("HASH", "")
        logger.debug("hashkey 발급 완료")
        return hashkey

    # ------------------------------------------------------------------ #
    #  요청 헤더 생성
    # ------------------------------------------------------------------ #

    def get_headers(self, tr_id: str, *, hashkey: str = "") -> dict[str, str]:
        """API 요청에 필요한 공통 헤더를 생성한다.

        Args:
            tr_id: 거래 ID (예: ``"FHKST01010100"``).
            hashkey: 주문 등에서 필요한 hashkey. 빈 문자열이면 포함하지 않는다.

        Returns:
            요청 헤더 딕셔너리.
        """
        headers = {
            "content-type": "application/json; charset=utf-8",
            "authorization": f"Bearer {self.get_access_token()}",
            "appkey": self.app_key,
            "appsecret": self.app_secret,
            "tr_id": tr_id,
        }
        if hashkey:
            headers["hashkey"] = hashkey
        return headers
