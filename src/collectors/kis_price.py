"""KIS API를 통한 주식 시세 수집 모듈.

현재가, 일봉/주봉/월봉 차트, 호가, 복수 종목 조회 기능을 제공한다.
"""

from __future__ import annotations

import pandas as pd
import requests

from src import settings
from src.auth.kis_auth import KISAuth
from src.utils.logger import get_logger
from src.utils.rate_limiter import rate_limit

logger = get_logger(__name__)

# 현재가 응답에서 추출할 주요 필드와 한국어 라벨
_PRICE_FIELDS: dict[str, str] = {
    "stck_prpr": "현재가",
    "prdy_vrss": "전일대비",
    "prdy_vrss_sign": "전일대비부호",
    "prdy_ctrt": "등락률",
    "acml_vol": "누적거래량",
    "acml_tr_pbmn": "누적거래대금",
    "stck_oprc": "시가",
    "stck_hgpr": "고가",
    "stck_lwpr": "저가",
    "stck_mxpr": "상한가",
    "stck_llam": "하한가",
    "per": "PER",
    "pbr": "PBR",
    "hts_avls": "시가총액",
}


def _safe_numeric(value: str | None) -> int | float | None:
    """문자열 숫자를 적절한 숫자 타입으로 변환한다."""
    if value is None or value == "":
        return None
    try:
        return float(value) if "." in value else int(value)
    except (ValueError, TypeError):
        return None


def _check_kis_response(data: dict, context: str) -> None:
    """KIS API 응답의 rt_cd를 확인하고 에러 시 예외를 발생시킨다."""
    rt_cd = data.get("rt_cd")
    if rt_cd != "0":
        msg = data.get("msg1", "알 수 없는 오류")
        logger.error("%s 실패: rt_cd=%s, msg=%s", context, rt_cd, msg)
        raise ValueError(f"KIS API 오류: [{rt_cd}] {msg}")


class KISPriceCollector:
    """KIS API 주식 시세 수집기.

    Args:
        auth: KISAuth 인스턴스. None이면 새로 생성한다.
    """

    def __init__(self, auth: KISAuth | None = None) -> None:
        self.auth = auth or KISAuth()
        self._ep = settings.get("kis", {}).get("endpoints", {})

    # ------------------------------------------------------------------ #
    #  현재가 조회
    # ------------------------------------------------------------------ #

    @rate_limit("kis")
    def get_current_price(self, stock_code: str) -> dict:
        """단일 종목의 현재가를 조회한다.

        Args:
            stock_code: 종목코드 6자리.

        Returns:
            주요 시세 정보 딕셔너리 (한국어 키).
        """
        stock_code = stock_code.strip()
        url = f"{self.auth.base_url}{self._ep.get('price_current', '')}"
        headers = self.auth.get_headers(tr_id="FHKST01010100")
        params = {"FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": stock_code}

        logger.info("현재가 조회: %s", stock_code)
        try:
            resp = requests.get(url, headers=headers, params=params, timeout=10)
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as e:
            logger.error("현재가 조회 실패 (%s): %s", stock_code, e)
            raise

        _check_kis_response(data, f"현재가 조회({stock_code})")

        output = data.get("output", {})
        if not output or output.get("stck_prpr", "0") in ("0", ""):
            raise ValueError(f"종목 {stock_code}의 시세를 조회할 수 없습니다.")

        result: dict = {"종목코드": stock_code}
        for api_key, label in _PRICE_FIELDS.items():
            result[label] = _safe_numeric(output.get(api_key))

        logger.info("현재가 완료: %s 현재가=%s", stock_code, result.get("현재가"))
        return result

    # ------------------------------------------------------------------ #
    #  시세 기반 재무지표 (PER, PBR, EPS, BPS, 시가총액, 배당수익률)
    # ------------------------------------------------------------------ #

    @rate_limit("kis")
    def get_price_metrics(self, stock_code: str) -> dict:
        """단일 종목의 시세 기반 재무지표를 조회한다.

        KIS ``inquire-price`` API 1회 호출로 PER, PBR, EPS, BPS,
        시가총액, 배당수익률을 추출한다.

        Args:
            stock_code: 종목코드 6자리.

        Returns:
            ``{"PER": ..., "PBR": ..., "EPS": ..., "BPS": ...,
            "시가총액": ..., "배당수익률": ...}`` 형태 딕셔너리.
            조회 실패 시 빈 딕셔너리.
        """
        stock_code = stock_code.strip()
        url = f"{self.auth.base_url}{self._ep.get('price_current', '')}"
        headers = self.auth.get_headers(tr_id="FHKST01010100")
        params = {"FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": stock_code}

        logger.debug("시세지표 조회: %s", stock_code)
        try:
            resp = requests.get(url, headers=headers, params=params, timeout=10)
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as e:
            logger.warning("시세지표 조회 실패 (%s): %s", stock_code, e)
            return {}

        rt_cd = data.get("rt_cd")
        if rt_cd != "0":
            logger.warning("시세지표 조회 실패 (%s): rt_cd=%s", stock_code, rt_cd)
            return {}

        output = data.get("output", {})
        if not output:
            return {}

        def _val(key: str) -> float | None:
            v = _safe_numeric(output.get(key))
            # PER/PBR/EPS/BPS 가 0이면 데이터 없음으로 처리
            if v is not None and v == 0:
                return None
            return v

        return {
            "종목명": output.get("hts_kor_isnm", ""),
            "PER": _val("per"),
            "PBR": _val("pbr"),
            "EPS": _val("eps"),
            "BPS": _val("bps"),
            "시가총액": _safe_numeric(output.get("hts_avls")),
            "배당수익률": _val("hts_dvdn_rate"),
        }

    # ------------------------------------------------------------------ #
    #  일봉/주봉/월봉 차트
    # ------------------------------------------------------------------ #

    @rate_limit("kis")
    def get_price_history(
        self,
        stock_code: str,
        start_date: str,
        end_date: str,
        period: str = "D",
        save_to_db: bool = False,
    ) -> pd.DataFrame:
        """일봉/주봉/월봉 차트 데이터를 조회한다.

        Args:
            stock_code: 종목코드 6자리.
            start_date: 조회 시작일 (``"YYYYMMDD"``).
            end_date: 조회 종료일 (``"YYYYMMDD"``).
            period: 기간 구분. ``"D"`` 일봉, ``"W"`` 주봉, ``"M"`` 월봉.
            save_to_db: True이면 수집 후 자동으로 DB에 저장.

        Returns:
            날짜, 시가, 고가, 저가, 종가, 거래량 컬럼의 DataFrame.
        """
        stock_code = stock_code.strip()
        url = f"{self.auth.base_url}{self._ep.get('price_daily_chart', '')}"
        headers = self.auth.get_headers(tr_id="FHKST03010100")
        params = {
            "FID_COND_MRKT_DIV_CODE": "J",
            "FID_INPUT_ISCD": stock_code,
            "FID_INPUT_DATE_1": start_date,
            "FID_INPUT_DATE_2": end_date,
            "FID_PERIOD_DIV_CODE": period,
            "FID_ORG_ADJ_PRC": "0",  # 수정주가 반영
        }

        logger.info("차트 조회: %s %s~%s (%s봉)", stock_code, start_date, end_date, period)
        try:
            resp = requests.get(url, headers=headers, params=params, timeout=15)
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as e:
            logger.error("차트 조회 실패 (%s): %s", stock_code, e)
            raise

        _check_kis_response(data, f"차트 조회({stock_code})")

        items = data.get("output2", [])
        if not items:
            logger.warning("차트 데이터 없음: %s", stock_code)
            return pd.DataFrame()

        rows = []
        for item in items:
            date_val = item.get("stck_bsop_date", "")
            if not date_val:
                continue
            rows.append({
                "날짜": date_val,
                "시가": _safe_numeric(item.get("stck_oprc")),
                "고가": _safe_numeric(item.get("stck_hgpr")),
                "저가": _safe_numeric(item.get("stck_lwpr")),
                "종가": _safe_numeric(item.get("stck_clpr")),
                "거래량": _safe_numeric(item.get("acml_vol")),
            })

        df = pd.DataFrame(rows)
        if not df.empty:
            df["날짜"] = pd.to_datetime(df["날짜"], format="%Y%m%d")
            df = df.sort_values("날짜").reset_index(drop=True)

        logger.info("차트 완료: %s %d건", stock_code, len(df))

        if save_to_db and not df.empty and period == "D":
            try:
                from src.storage.database import DatabaseManager
                db = DatabaseManager()
                db.save_daily_prices(stock_code, df)
                logger.info("일봉 DB 저장 완료: %s %d건", stock_code, len(df))
            except Exception as e:
                logger.error("일봉 DB 저장 실패 (%s): %s", stock_code, e)

        return df

    # ------------------------------------------------------------------ #
    #  호가 10단계
    # ------------------------------------------------------------------ #

    @rate_limit("kis")
    def get_orderbook(self, stock_code: str) -> dict:
        """호가 10단계(매도/매수)를 조회한다.

        Args:
            stock_code: 종목코드 6자리.

        Returns:
            매도호가/잔량, 매수호가/잔량을 담은 딕셔너리.
        """
        stock_code = stock_code.strip()
        url = f"{self.auth.base_url}{self._ep.get('orderbook', '')}"
        headers = self.auth.get_headers(tr_id="FHKST01010200")
        params = {"FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": stock_code}

        logger.info("호가 조회: %s", stock_code)
        try:
            resp = requests.get(url, headers=headers, params=params, timeout=10)
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as e:
            logger.error("호가 조회 실패 (%s): %s", stock_code, e)
            raise

        _check_kis_response(data, f"호가 조회({stock_code})")

        out1 = data.get("output1", {})
        out2 = data.get("output2", {})

        asks: list[dict] = []
        bids: list[dict] = []
        for i in range(1, 11):
            asks.append({
                "단계": i,
                "호가": _safe_numeric(out1.get(f"askp{i}")),
                "잔량": _safe_numeric(out1.get(f"askp_rsqn{i}")),
            })
            bids.append({
                "단계": i,
                "호가": _safe_numeric(out1.get(f"bidp{i}")),
                "잔량": _safe_numeric(out1.get(f"bidp_rsqn{i}")),
            })

        result = {
            "종목코드": stock_code,
            "매도호가": asks,
            "매수호가": bids,
            "매도총잔량": _safe_numeric(out1.get("total_askp_rsqn")),
            "매수총잔량": _safe_numeric(out1.get("total_bidp_rsqn")),
        }
        logger.info("호가 완료: %s", stock_code)
        return result

    # ------------------------------------------------------------------ #
    #  복수 종목 현재가
    # ------------------------------------------------------------------ #

    def get_multiple_prices(self, stock_codes: list[str]) -> pd.DataFrame:
        """복수 종목의 현재가를 일괄 조회한다.

        Args:
            stock_codes: 종목코드 리스트.

        Returns:
            종목별 현재가 정보 DataFrame.
        """
        logger.info("복수 종목 현재가 조회: %d종목", len(stock_codes))
        results: list[dict] = []
        for code in stock_codes:
            try:
                price = self.get_current_price(code)
                results.append(price)
            except Exception as e:
                logger.warning("종목 %s 조회 실패 (건너뜀): %s", code, e)

        df = pd.DataFrame(results) if results else pd.DataFrame()
        logger.info("복수 현재가 완료: %d/%d 성공", len(results), len(stock_codes))
        return df
