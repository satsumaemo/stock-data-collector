"""해외주식 종목코드 매핑 유틸리티.

KIS 거래소코드 ↔ yfinance 티커 간 변환을 담당한다.
거래소별 접미사 매핑, 브라질 ADR 매핑을 지원한다.
"""

from __future__ import annotations

from src.utils.logger import get_logger

logger = get_logger(__name__)


# KIS 거래소코드 → yfinance 접미사 매핑
_EXCHANGE_SUFFIX: dict[str, str] = {
    # 미국
    "NYS": "",    # NYSE
    "NAS": "",    # NASDAQ
    "AMS": "",    # AMEX
    # 일본
    "TSE": ".T",  # 도쿄증권거래소
    "TKS": ".T",  # TSE 별칭
    # 중국
    "SHS": ".SS", # 상해증권거래소
    "SZS": ".SZ", # 심천증권거래소
    # 홍콩
    "HKS": ".HK", # 홍콩증권거래소
    # 브라질 (KIS 미지원 — yfinance 전용)
    "B3": ".SA",  # B3 (구 BM&FBOVESPA)
}

# KIS 거래소코드 → 국가
_EXCHANGE_COUNTRY: dict[str, str] = {
    "NYS": "US", "NAS": "US", "AMS": "US",
    "TSE": "JP", "TKS": "JP",
    "SHS": "CN", "SZS": "CN",
    "HKS": "HK",
    "B3": "BR",
}

# 국가코드 → 거래소 리스트
_COUNTRY_EXCHANGES: dict[str, list[str]] = {
    "US": ["NYS", "NAS", "AMS"],
    "JP": ["TSE"],
    "CN": ["SHS", "SZS"],
    "HK": ["HKS"],
    "BR": ["B3"],
}

# KIS 거래소코드 → 통화
_EXCHANGE_CURRENCY: dict[str, str] = {
    "NYS": "USD", "NAS": "USD", "AMS": "USD",
    "TSE": "JPY", "TKS": "JPY",
    "SHS": "CNY", "SZS": "CNY",
    "HKS": "HKD",
    "B3": "BRL",
}

# 브라질 대형주 → 미국 ADR 매핑
_BRAZIL_ADR_MAP: dict[str, str] = {
    "PETR4.SA": "PBR",   # Petrobras
    "VALE3.SA": "VALE",  # Vale
    "ITUB4.SA": "ITUB",  # Itaú Unibanco
    "BBDC4.SA": "BBD",   # Bradesco
    "NU": "NU",          # 미국 직상장 (Nu Holdings)
}

# 역매핑: ADR → B3 티커
_ADR_TO_B3: dict[str, str] = {v: k for k, v in _BRAZIL_ADR_MAP.items()}

# yfinance 접미사 → KIS 거래소코드 (역매핑)
_SUFFIX_EXCHANGE: dict[str, str] = {
    "": "NAS",    # 미국 (기본값, NYS/AMS는 별도 판단 필요)
    ".T": "TSE",
    ".SS": "SHS",
    ".SZ": "SZS",
    ".HK": "HKS",
    ".SA": "B3",
}


class TickerMapper:
    """해외주식 종목코드 매핑기.

    KIS API 종목코드와 yfinance 티커 간의 변환,
    브라질 ADR 매핑 등을 제공한다.
    """

    def kis_to_yfinance(self, kis_code: str, exchange: str) -> str:
        """KIS 종목코드를 yfinance 티커로 변환한다.

        Args:
            kis_code: KIS 종목코드 (예: ``"AAPL"``, ``"7203"``).
            exchange: KIS 거래소코드 (예: ``"NAS"``, ``"TSE"``).

        Returns:
            yfinance 티커 문자열 (예: ``"AAPL"``, ``"7203.T"``).
        """
        suffix = _EXCHANGE_SUFFIX.get(exchange.upper(), "")
        ticker = f"{kis_code}{suffix}"
        logger.debug("KIS→yfinance 변환: %s(%s) → %s", kis_code, exchange, ticker)
        return ticker

    def yfinance_to_kis(self, yf_ticker: str) -> tuple[str, str]:
        """yfinance 티커를 KIS 종목코드 + 거래소코드로 변환한다.

        Args:
            yf_ticker: yfinance 티커 (예: ``"AAPL"``, ``"7203.T"``).

        Returns:
            ``(종목코드, 거래소코드)`` 튜플.
        """
        # 접미사 분리
        for suffix, exch in sorted(_SUFFIX_EXCHANGE.items(), key=lambda x: -len(x[0])):
            if suffix and yf_ticker.upper().endswith(suffix):
                code = yf_ticker[: -len(suffix)]
                logger.debug("yfinance→KIS 변환: %s → %s(%s)", yf_ticker, code, exch)
                return code, exch

        # 접미사 없음 → 미국 (기본 NAS)
        logger.debug("yfinance→KIS 변환: %s → %s(NAS)", yf_ticker, yf_ticker)
        return yf_ticker, "NAS"

    def get_adr_mapping(self, b3_ticker: str) -> str | None:
        """B3 티커의 미국 ADR 티커를 반환한다.

        Args:
            b3_ticker: 브라질 B3 티커 (예: ``"PETR4.SA"``).

        Returns:
            ADR 티커 문자열 또는 None.
        """
        adr = _BRAZIL_ADR_MAP.get(b3_ticker.upper())
        if adr:
            logger.debug("B3→ADR 매핑: %s → %s", b3_ticker, adr)
        return adr

    def get_b3_from_adr(self, adr_ticker: str) -> str | None:
        """ADR 티커로부터 원래 B3 티커를 반환한다.

        Args:
            adr_ticker: 미국 ADR 티커 (예: ``"PBR"``).

        Returns:
            B3 티커 문자열 또는 None.
        """
        return _ADR_TO_B3.get(adr_ticker.upper())

    def get_exchange_suffix(self, exchange: str) -> str:
        """거래소코드로 yfinance 접미사를 반환한다.

        Args:
            exchange: KIS 거래소코드.

        Returns:
            yfinance 접미사 (예: ``".T"``, ``".SS"``). 미국은 빈 문자열.
        """
        return _EXCHANGE_SUFFIX.get(exchange.upper(), "")

    def is_supported_exchange(self, exchange: str) -> bool:
        """지원하는 거래소인지 확인한다.

        Args:
            exchange: KIS 거래소코드.

        Returns:
            지원 여부.
        """
        return exchange.upper() in _EXCHANGE_SUFFIX

    def get_country(self, exchange: str) -> str:
        """거래소코드로 국가코드를 반환한다."""
        return _EXCHANGE_COUNTRY.get(exchange.upper(), "")

    def get_currency(self, exchange: str) -> str:
        """거래소코드로 통화코드를 반환한다."""
        return _EXCHANGE_CURRENCY.get(exchange.upper(), "")

    def is_us_exchange(self, exchange: str) -> bool:
        """미국 거래소인지 확인한다."""
        return exchange.upper() in ("NYS", "NAS", "AMS")

    def is_brazil_exchange(self, exchange: str) -> bool:
        """브라질 거래소인지 확인한다 (KIS 미지원)."""
        return exchange.upper() == "B3"

    def get_exchanges_for_country(self, country: str) -> list[str]:
        """국가코드에 대응하는 거래소 코드 리스트를 반환한다.

        Args:
            country: 국가코드 (US/JP/CN/HK/BR).

        Returns:
            거래소코드 리스트 (예: ``["NYS", "NAS", "AMS"]``).
        """
        return _COUNTRY_EXCHANGES.get(country.upper(), [])
