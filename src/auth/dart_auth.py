"""DART Open API 인증 모듈.

DART API 키 관리 및 요청 파라미터·URL 생성을 담당한다.
API 키는 ``.env`` 파일의 ``DART_API_KEY`` 에서 로드한다.
"""

from __future__ import annotations

import os

from src import settings
from src.utils.logger import get_logger

logger = get_logger(__name__)


class DARTAuthError(Exception):
    """DART 인증 관련 에러."""


class DARTAuth:
    """DART Open API 인증 관리자.

    환경 변수에서 API 키를 읽고, API 요청에 필요한 기본 파라미터를 제공한다.

    Raises:
        DARTAuthError: API 키가 설정되지 않았거나 비어 있을 때.
    """

    def __init__(self) -> None:
        self.api_key: str = os.getenv("DART_API_KEY", "").strip()

        dart_cfg = settings.get("dart", {})
        self.base_url: str = dart_cfg.get("base_url", "")
        self.endpoints: dict = dart_cfg.get("endpoints", {})

        if not self.api_key:
            msg = (
                "DART API 키가 설정되지 않았습니다.\n"
                "  1. config/.env 파일을 열어 주세요.\n"
                "  2. DART_API_KEY=발급받은_키 형태로 입력해 주세요.\n"
                "  3. API 키는 https://opendart.fss.or.kr 에서 발급받을 수 있습니다."
            )
            logger.error(msg)
            raise DARTAuthError(msg)

        logger.info("DART 인증 관리자 초기화 완료 (API 키: %s****)", self.api_key[:4])

    def get_params(self, **extra: str) -> dict[str, str]:
        """API 요청에 필요한 기본 파라미터를 생성한다.

        Args:
            **extra: 추가 쿼리 파라미터. ``crtfc_key`` 는 자동으로 포함된다.

        Returns:
            ``crtfc_key`` 를 포함하는 요청 파라미터 딕셔너리.
        """
        params: dict[str, str] = {"crtfc_key": self.api_key}
        params.update(extra)
        return params

    def build_url(self, endpoint_key: str) -> str:
        """설정에 정의된 엔드포인트 키로 전체 URL을 생성한다.

        Args:
            endpoint_key: ``settings.yaml`` 에 정의된 엔드포인트 키 이름.
                (예: ``"financial_detail"``, ``"corp_code"``)

        Returns:
            전체 API URL 문자열.

        Raises:
            KeyError: 정의되지 않은 엔드포인트 키일 때.
        """
        path = self.endpoints.get(endpoint_key)
        if path is None:
            available = ", ".join(self.endpoints.keys())
            raise KeyError(
                f"정의되지 않은 DART 엔드포인트: '{endpoint_key}'. "
                f"사용 가능: {available}"
            )
        return f"{self.base_url}{path}"
