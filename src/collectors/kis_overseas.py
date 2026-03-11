"""KIS API를 통한 해외주식 시세 수집 모듈.

해외주식 현재가, 일봉 차트, 복수 종목 일괄 조회 기능을 제공한다.
미국(NYS/NAS/AMS), 일본(TSE), 중국(SHS/SZS), 홍콩(HKS)을 지원한다.
브라질(B3)은 KIS 미지원이므로 yfinance를 사용해야 한다.

Note:
    KIS 해외주식 시세는 15분 지연 데이터이다.
    모의투자 서버에서는 해외주식 API가 제한될 수 있다.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pandas as pd
import requests

from src import settings
from src.auth.kis_auth import KISAuth
from src.utils.logger import get_logger
from src.utils.rate_limiter import rate_limit

logger = get_logger(__name__)

# 미국 거래소 코드 (tr_id 구분 용도)
_US_EXCHANGES = {"NYS", "NAS", "AMS"}

# 거래소별 EXCD 매핑 (KIS API 파라미터용)
_EXCD_MAP: dict[str, str] = {
    "NYS": "NYS",
    "NAS": "NAS",
    "AMS": "AMS",
    "TSE": "TSE",
    "TKS": "TSE",
    "SHS": "SHS",
    "SZS": "SZS",
    "HKS": "HKS",
}


def _safe_numeric(value: str | None) -> int | float | None:
    """문자열 숫자를 적절한 숫자 타입으로 변환한다.

    KIS 해외주식 API는 등락률에 ``"+0.77"`` 형태로 부호가 붙거나,
    장 마감 후 ``"0"`` / ``"0.0"`` 등 빈 값이 올 수 있다.
    """
    if value is None or value == "":
        return None
    # +/- 부호 접두사 처리
    cleaned = value.strip().lstrip("+")
    try:
        return float(cleaned) if "." in cleaned else int(cleaned)
    except (ValueError, TypeError):
        return None


# 미국(HHDFS00000300) 응답에서 통화 추론
_EXCHANGE_CURRENCY: dict[str, str] = {
    "NYS": "USD", "NAS": "USD", "AMS": "USD",
    "TSE": "JPY", "TKS": "JPY",
    "SHS": "CNY", "SZS": "CNY",
    "HKS": "HKD",
}


def _check_kis_response(data: dict, context: str) -> None:
    """KIS API 응답의 rt_cd를 확인하고 에러 시 예외를 발생시킨다."""
    rt_cd = data.get("rt_cd")
    if rt_cd != "0":
        msg = data.get("msg1", "알 수 없는 오류")
        logger.error("%s 실패: rt_cd=%s, msg=%s", context, rt_cd, msg)
        raise ValueError(f"KIS API 오류: [{rt_cd}] {msg}")


class KISOverseasCollector:
    """KIS API 해외주식 시세 수집기.

    Args:
        auth: KISAuth 인스턴스. None이면 새로 생성한다.
    """

    def __init__(self, auth: KISAuth | None = None) -> None:
        self.auth = auth or KISAuth()
        self._ep = settings.get("kis", {}).get("endpoints", {})

    def _get_tr_id_price(self, exchange: str) -> str:
        """거래소에 따른 현재가 조회 tr_id를 반환한다."""
        if exchange.upper() in _US_EXCHANGES:
            return "HHDFS00000300"
        return "HHDFS76200200"

    # ------------------------------------------------------------------ #
    #  해외주식 현재가 조회
    # ------------------------------------------------------------------ #

    @rate_limit("kis")
    def get_overseas_price(self, stock_code: str, exchange: str) -> dict:
        """해외 단일 종목의 현재가를 조회한다.

        Args:
            stock_code: 종목코드 (예: ``"AAPL"``, ``"7203"``).
            exchange: 거래소코드 (예: ``"NAS"``, ``"TSE"``).

        Returns:
            주요 시세 정보 딕셔너리.

        Raises:
            ValueError: 지원하지 않는 거래소이거나 API 오류 시.
        """
        exchange = exchange.upper()
        excd = _EXCD_MAP.get(exchange)
        if not excd:
            raise ValueError(f"지원하지 않는 거래소: {exchange}")

        url = f"{self.auth.base_url}{self._ep.get('overseas_price', '')}"
        tr_id = self._get_tr_id_price(exchange)
        headers = self.auth.get_headers(tr_id=tr_id)
        params = {
            "AUTH": "",
            "EXCD": excd,
            "SYMB": stock_code,
        }

        logger.info("해외 현재가 조회: %s(%s)", stock_code, exchange)
        try:
            resp = requests.get(url, headers=headers, params=params, timeout=10)
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as e:
            logger.error("해외 현재가 조회 실패 (%s/%s): %s", stock_code, exchange, e)
            raise

        _check_kis_response(data, f"해외 현재가({stock_code}/{exchange})")

        output = data.get("output", {})
        if not output:
            raise ValueError(f"해외 종목 {stock_code}({exchange})의 시세를 조회할 수 없습니다.")

        # 미국(HHDFS00000300)과 아시아(HHDFS76200200)의 응답 필드가 다르다.
        # 미국: last, diff, rate, tvol, base, sign (11개 필드)
        # 아시아: last, high, low, open, curr, perx, pbrx, tvol 등 (41개 필드)
        result = self._parse_overseas_output(output, stock_code, exchange)

        logger.info(
            "해외 현재가 완료: %s(%s) 현재가=%s %s",
            stock_code, exchange, result.get("현재가"), result.get("통화"),
        )
        return result

    def _parse_overseas_output(
        self, output: dict, stock_code: str, exchange: str,
    ) -> dict:
        """거래소별 응답 필드를 통일된 형식으로 파싱한다."""
        if exchange in _US_EXCHANGES:
            return self._parse_us_output(output, stock_code, exchange)
        return self._parse_asia_output(output, stock_code, exchange)

    def _parse_us_output(
        self, output: dict, stock_code: str, exchange: str,
    ) -> dict:
        """미국 거래소(HHDFS00000300) 응답을 파싱한다.

        미국 응답 필드: last, diff, rate, tvol, base, sign, rsym, pvol, tamt, zdiv.
        시가/고가/저가/종목명/통화는 제공하지 않으므로 None 또는 기본값을 사용한다.
        """
        return {
            "종목코드": stock_code,
            "거래소": exchange,
            "현재가": _safe_numeric(output.get("last")),
            "전일대비": _safe_numeric(output.get("diff")),
            "등락률": _safe_numeric(output.get("rate")),
            "거래량": _safe_numeric(output.get("tvol")),
            "전일종가": _safe_numeric(output.get("base")),
            "시가": None,   # 미국 현재가 API에 미포함
            "고가": None,   # 미국 현재가 API에 미포함
            "저가": None,   # 미국 현재가 API에 미포함
            "종목명": "",   # 미국 현재가 API에 미포함
            "통화": _EXCHANGE_CURRENCY.get(exchange, "USD"),
            "지연여부": "15분 지연",
        }

    def _parse_asia_output(
        self, output: dict, stock_code: str, exchange: str,
    ) -> dict:
        """아시아 거래소(HHDFS76200200) 응답을 파싱한다.

        아시아 응답 필드: last, high, low, open, curr, perx, pbrx, epsx, bpsx,
        mcap, tvol, base, e_icod, tomv 등 41개.
        """
        # 0/0.0 인 값은 장 마감 후 빈 값이므로 None 처리
        def _nonzero(key: str) -> int | float | None:
            val = _safe_numeric(output.get(key))
            if val is not None and val == 0:
                return None
            return val

        return {
            "종목코드": stock_code,
            "거래소": exchange,
            "현재가": _safe_numeric(output.get("last")),
            "전일대비": _safe_numeric(output.get("diff")) or _safe_numeric(output.get("t_xdif")),
            "등락률": _safe_numeric(output.get("rate")) or _safe_numeric(output.get("t_xrat")),
            "거래량": _safe_numeric(output.get("tvol")),
            "전일종가": _safe_numeric(output.get("base")),
            "시가": _nonzero("open"),
            "고가": _nonzero("high"),
            "저가": _nonzero("low"),
            "종목명": output.get("e_icod", ""),
            "통화": output.get("curr") or _EXCHANGE_CURRENCY.get(exchange, ""),
            "PER": _nonzero("perx"),
            "PBR": _nonzero("pbrx"),
            "EPS": _safe_numeric(output.get("epsx")),
            "BPS": _safe_numeric(output.get("bpsx")),
            "시가총액": _safe_numeric(output.get("tomv")) or _safe_numeric(output.get("mcap")),
            "지연여부": "15분 지연",
        }

    # ------------------------------------------------------------------ #
    #  해외주식 일봉 차트
    # ------------------------------------------------------------------ #

    @rate_limit("kis")
    def get_overseas_price_history(
        self,
        stock_code: str,
        exchange: str,
        period: str = "D",
        count: int = 100,
    ) -> pd.DataFrame:
        """해외주식 일봉 차트 데이터를 조회한다.

        Args:
            stock_code: 종목코드.
            exchange: 거래소코드.
            period: 기간 구분 (``"D"`` 일봉, ``"W"`` 주봉, ``"M"`` 월봉).
            count: 조회 건수 (최대 100).

        Returns:
            날짜, 시가, 고가, 저가, 종가, 거래량 컬럼의 DataFrame.
        """
        exchange = exchange.upper()
        excd = _EXCD_MAP.get(exchange)
        if not excd:
            raise ValueError(f"지원하지 않는 거래소: {exchange}")

        url = f"{self.auth.base_url}{self._ep.get('overseas_dailyprice', '')}"
        tr_id = "HHDFS76240000"
        headers = self.auth.get_headers(tr_id=tr_id)

        # 종료일 = 오늘, 시작일은 API가 count로 제한
        end_date = datetime.now().strftime("%Y%m%d")

        params = {
            "AUTH": "",
            "EXCD": excd,
            "SYMB": stock_code,
            "GUBN": "0",  # 0=일봉, 1=주봉, 2=월봉
            "BYMD": end_date,
            "MODP": "1",  # 수정주가 반영
        }

        # 기간 구분 매핑
        period_map = {"D": "0", "W": "1", "M": "2"}
        params["GUBN"] = period_map.get(period.upper(), "0")

        logger.info("해외 일봉 조회: %s(%s) %s봉 %d건", stock_code, exchange, period, count)
        try:
            resp = requests.get(url, headers=headers, params=params, timeout=15)
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as e:
            logger.error("해외 일봉 조회 실패 (%s/%s): %s", stock_code, exchange, e)
            raise

        _check_kis_response(data, f"해외 일봉({stock_code}/{exchange})")

        items = data.get("output2", [])
        if not items:
            logger.warning("해외 일봉 데이터 없음: %s(%s)", stock_code, exchange)
            return pd.DataFrame()

        rows = []
        for item in items:
            date_val = item.get("xymd", "")
            if not date_val:
                continue
            rows.append({
                "날짜": date_val,
                "시가": _safe_numeric(item.get("open")),
                "고가": _safe_numeric(item.get("high")),
                "저가": _safe_numeric(item.get("low")),
                "종가": _safe_numeric(item.get("clos")),
                "거래량": _safe_numeric(item.get("tvol")),
            })

        df = pd.DataFrame(rows)
        if not df.empty:
            df["날짜"] = pd.to_datetime(df["날짜"], format="%Y%m%d")
            df = df.sort_values("날짜").reset_index(drop=True)
            df = df.tail(count).reset_index(drop=True)

        logger.info("해외 일봉 완료: %s(%s) %d건", stock_code, exchange, len(df))
        return df

    # ------------------------------------------------------------------ #
    #  복수 해외종목 일괄 조회
    # ------------------------------------------------------------------ #

    def get_multiple_overseas_prices(self, stocks: list[dict]) -> pd.DataFrame:
        """복수 해외종목의 현재가를 일괄 조회한다.

        Args:
            stocks: ``[{"code": "AAPL", "exchange": "NAS"}, ...]`` 형태 리스트.

        Returns:
            종목별 현재가 정보 DataFrame.
        """
        logger.info("복수 해외종목 현재가 조회: %d종목", len(stocks))
        results: list[dict] = []

        for i, stock in enumerate(stocks):
            code = stock.get("code", "")
            exchange = stock.get("exchange", "")
            try:
                price = self.get_overseas_price(code, exchange)
                results.append(price)
            except Exception as e:
                logger.warning(
                    "해외종목 %s(%s) 조회 실패 (건너뜀): %s", code, exchange, e,
                )

            if (i + 1) % 5 == 0:
                logger.info("해외 현재가 진행: %d/%d", i + 1, len(stocks))

        df = pd.DataFrame(results) if results else pd.DataFrame()
        logger.info("복수 해외 현재가 완료: %d/%d 성공", len(results), len(stocks))
        return df
