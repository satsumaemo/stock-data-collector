"""KIS API를 통한 종목 검색 및 순위 조회 모듈.

전체 종목 마스터, 시가총액·거래량·등락률 순위, 업종별 종목 조회를 제공한다.
"""

from __future__ import annotations

import pandas as pd
import requests

from src import settings
from src.auth.kis_auth import KISAuth
from src.utils.logger import get_logger
from src.utils.rate_limiter import rate_limit

logger = get_logger(__name__)

# 시장 코드 매핑 (KIS API 공식 기준)
# J=KRX(KOSPI), NX=NXT(KOSDAQ), UN=통합, W=ELW
_MARKET_CODES: dict[str, str] = {
    "ALL": "J",    # 전체 (J + FID_INPUT_ISCD="0000")
    "KOSPI": "J",  # 코스피
    "KOSDAQ": "NX", # 코스닥
}


def _safe_numeric(value: str | None) -> int | float | None:
    """문자열 숫자를 적절한 숫자 타입으로 변환한다."""
    if value is None or value == "":
        return None
    try:
        return float(value) if "." in value else int(value)
    except (ValueError, TypeError):
        return None


def _check_response(data: dict, context: str) -> None:
    """KIS API 응답의 rt_cd를 확인한다."""
    rt_cd = data.get("rt_cd")
    if rt_cd != "0":
        msg = data.get("msg1", "알 수 없는 오류")
        logger.error("%s 실패: rt_cd=%s, msg=%s", context, rt_cd, msg)
        raise ValueError(f"KIS API 오류: [{rt_cd}] {msg}")


class KISSearchCollector:
    """KIS API 종목 검색 및 순위 수집기.

    Args:
        auth: KISAuth 인스턴스. None이면 새로 생성한다.
    """

    def __init__(self, auth: KISAuth | None = None) -> None:
        self.auth = auth or KISAuth()
        self._ep = settings.get("kis", {}).get("endpoints", {})

    # ------------------------------------------------------------------ #
    #  거래량 순위
    # ------------------------------------------------------------------ #

    @rate_limit("kis")
    def get_volume_ranking(
        self,
        market: str = "ALL",
        top_n: int = 50,
    ) -> pd.DataFrame:
        """거래량 상위 종목을 조회한다.

        Args:
            market: ``"KOSPI"``, ``"KOSDAQ"``, ``"ALL"``.
            top_n: 반환할 최대 종목 수.

        Returns:
            종목코드, 종목명, 현재가, 등락률, 거래량 등의 DataFrame.
        """
        url = f"{self.auth.base_url}{self._ep.get('volume_rank', '')}"
        headers = self.auth.get_headers(tr_id="FHPST01710000")

        mrkt_code = _MARKET_CODES.get(market.upper(), "J")
        params = {
            "FID_COND_MRKT_DIV_CODE": mrkt_code,
            "FID_COND_SCR_DIV_CODE": "20171",
            "FID_INPUT_ISCD": "0000",
            "FID_DIV_CLS_CODE": "0",
            "FID_BLNG_CLS_CODE": "0",
            "FID_TRGT_CLS_CODE": "111111111",
            "FID_TRGT_EXLS_CLS_CODE": "0000000000",
            "FID_INPUT_PRICE_1": "",
            "FID_INPUT_PRICE_2": "",
            "FID_VOL_CNT": "",
            "FID_INPUT_DATE_1": "",
        }

        logger.info("거래량 순위 조회: market=%s, mrkt_code=%s, top_n=%d", market, mrkt_code, top_n)
        logger.debug("거래량 순위 요청 URL: %s, params: %s", url, params)
        try:
            resp = requests.get(url, headers=headers, params=params, timeout=10)
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as e:
            logger.error("거래량 순위 조회 실패: %s", e)
            raise

        _check_response(data, "거래량 순위")

        items = data.get("output", [])
        rows = []
        for item in items[:top_n]:
            rows.append({
                "순위": _safe_numeric(item.get("data_rank")),
                "종목코드": item.get("mksc_shrn_iscd", ""),
                "종목명": item.get("hts_kor_isnm", ""),
                "현재가": _safe_numeric(item.get("stck_prpr")),
                "전일대비": _safe_numeric(item.get("prdy_vrss")),
                "등락률": _safe_numeric(item.get("prdy_ctrt")),
                "거래량": _safe_numeric(item.get("acml_vol")),
                "거래대금": _safe_numeric(item.get("acml_tr_pbmn")),
            })

        df = pd.DataFrame(rows)
        logger.info("거래량 순위 완료: %d건", len(df))
        return df

    # ------------------------------------------------------------------ #
    #  시가총액 순위 (거래량 순위 API를 활용하여 시가총액 내림차순 정렬)
    # ------------------------------------------------------------------ #

    @rate_limit("kis")
    def get_market_cap_ranking(
        self,
        market: str = "ALL",
        top_n: int = 50,
    ) -> pd.DataFrame:
        """시가총액 상위 종목을 조회한다.

        Args:
            market: ``"KOSPI"``, ``"KOSDAQ"``, ``"ALL"``.
            top_n: 반환할 최대 종목 수.

        Returns:
            종목코드, 종목명, 시가총액, 현재가, 등락률 등의 DataFrame.
        """
        url = f"{self.auth.base_url}{self._ep.get('volume_rank', '')}"
        headers = self.auth.get_headers(tr_id="FHPST01710000")

        mrkt_code = _MARKET_CODES.get(market.upper(), "J")
        params = {
            "FID_COND_MRKT_DIV_CODE": mrkt_code,
            "FID_COND_SCR_DIV_CODE": "20174",  # 시가총액 순위
            "FID_INPUT_ISCD": "0000",
            "FID_DIV_CLS_CODE": "0",
            "FID_BLNG_CLS_CODE": "0",
            "FID_TRGT_CLS_CODE": "111111111",
            "FID_TRGT_EXLS_CLS_CODE": "0000000000",
            "FID_INPUT_PRICE_1": "",
            "FID_INPUT_PRICE_2": "",
            "FID_VOL_CNT": "",
            "FID_INPUT_DATE_1": "",
        }

        logger.info("시가총액 순위 조회: market=%s, mrkt_code=%s, top_n=%d", market, mrkt_code, top_n)
        logger.debug("시가총액 순위 요청 URL: %s, params: %s", url, params)
        try:
            resp = requests.get(url, headers=headers, params=params, timeout=10)
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as e:
            logger.error("시가총액 순위 조회 실패: %s", e)
            raise

        _check_response(data, "시가총액 순위")

        items = data.get("output", [])
        rows = []
        for item in items[:top_n]:
            rows.append({
                "순위": _safe_numeric(item.get("data_rank")),
                "종목코드": item.get("mksc_shrn_iscd", ""),
                "종목명": item.get("hts_kor_isnm", ""),
                "현재가": _safe_numeric(item.get("stck_prpr")),
                "전일대비": _safe_numeric(item.get("prdy_vrss")),
                "등락률": _safe_numeric(item.get("prdy_ctrt")),
                "거래량": _safe_numeric(item.get("acml_vol")),
                "시가총액": _safe_numeric(item.get("lstn_stcn")),  # 상장주식수 기반
            })

        df = pd.DataFrame(rows)
        logger.info("시가총액 순위 완료: %d건", len(df))
        return df

    # ------------------------------------------------------------------ #
    #  등락률 순위
    # ------------------------------------------------------------------ #

    @rate_limit("kis")
    def get_fluctuation_ranking(
        self,
        market: str = "ALL",
        direction: str = "up",
        top_n: int = 50,
    ) -> pd.DataFrame:
        """등락률 상위/하위 종목을 조회한다.

        Args:
            market: ``"KOSPI"``, ``"KOSDAQ"``, ``"ALL"``.
            direction: ``"up"`` 상승률 상위, ``"down"`` 하락률 상위.
            top_n: 반환할 최대 종목 수.

        Returns:
            종목코드, 종목명, 현재가, 등락률 등의 DataFrame.
        """
        url = f"{self.auth.base_url}{self._ep.get('volume_rank', '')}"
        headers = self.auth.get_headers(tr_id="FHPST01710000")

        mrkt_code = _MARKET_CODES.get(market.upper(), "J")
        # 상승률: 20170, 하락률: 20175
        scr_code = "20170" if direction == "up" else "20175"
        params = {
            "FID_COND_MRKT_DIV_CODE": mrkt_code,
            "FID_COND_SCR_DIV_CODE": scr_code,
            "FID_INPUT_ISCD": "0000",
            "FID_DIV_CLS_CODE": "0",
            "FID_BLNG_CLS_CODE": "0",
            "FID_TRGT_CLS_CODE": "111111111",
            "FID_TRGT_EXLS_CLS_CODE": "0000000000",
            "FID_INPUT_PRICE_1": "",
            "FID_INPUT_PRICE_2": "",
            "FID_VOL_CNT": "",
            "FID_INPUT_DATE_1": "",
        }

        label = "상승률" if direction == "up" else "하락률"
        logger.info("%s 순위 조회: market=%s, mrkt_code=%s, top_n=%d", label, market, mrkt_code, top_n)
        logger.debug("%s 순위 요청 URL: %s, params: %s", label, url, params)
        try:
            resp = requests.get(url, headers=headers, params=params, timeout=10)
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as e:
            logger.error("%s 순위 조회 실패: %s", label, e)
            raise

        _check_response(data, f"{label} 순위")

        items = data.get("output", [])
        rows = []
        for item in items[:top_n]:
            rows.append({
                "순위": _safe_numeric(item.get("data_rank")),
                "종목코드": item.get("mksc_shrn_iscd", ""),
                "종목명": item.get("hts_kor_isnm", ""),
                "현재가": _safe_numeric(item.get("stck_prpr")),
                "전일대비": _safe_numeric(item.get("prdy_vrss")),
                "등락률": _safe_numeric(item.get("prdy_ctrt")),
                "거래량": _safe_numeric(item.get("acml_vol")),
            })

        df = pd.DataFrame(rows)
        logger.info("%s 순위 완료: %d건", label, len(df))
        return df

    # ------------------------------------------------------------------ #
    #  전체 종목 마스터 (거래량 순위 전체를 가져와서 목록으로 활용)
    # ------------------------------------------------------------------ #

    def get_stock_list(self, market: str = "ALL") -> pd.DataFrame:
        """KOSPI/KOSDAQ 종목 리스트를 조회한다.

        거래량 순위 API를 활용하여 상위 종목 목록을 가져온다.

        Args:
            market: ``"KOSPI"``, ``"KOSDAQ"``, ``"ALL"``.

        Returns:
            종목코드, 종목명, 현재가, 거래량 등의 DataFrame.
        """
        logger.info("종목 리스트 조회: market=%s", market)

        if market.upper() == "ALL":
            df_kospi = self.get_volume_ranking(market="KOSPI", top_n=300)
            df_kosdaq = self.get_volume_ranking(market="KOSDAQ", top_n=300)
            df_kospi["시장"] = "KOSPI"
            df_kosdaq["시장"] = "KOSDAQ"
            df = pd.concat([df_kospi, df_kosdaq], ignore_index=True)
        else:
            df = self.get_volume_ranking(market=market, top_n=300)
            df["시장"] = market.upper()

        logger.info("종목 리스트 완료: %d건", len(df))
        return df

    # ------------------------------------------------------------------ #
    #  업종별 종목 조회
    # ------------------------------------------------------------------ #

    @rate_limit("kis")
    def get_sector_stocks(self, sector_code: str) -> pd.DataFrame:
        """업종코드에 해당하는 종목의 시세를 조회한다.

        Args:
            sector_code: 업종코드 (예: ``"0001"`` 종합).

        Returns:
            업종 소속 종목 시세 DataFrame.
        """
        url = f"{self.auth.base_url}{self._ep.get('volume_rank', '')}"
        headers = self.auth.get_headers(tr_id="FHPST01710000")
        params = {
            "FID_COND_MRKT_DIV_CODE": "J",
            "FID_COND_SCR_DIV_CODE": "20171",
            "FID_INPUT_ISCD": sector_code,
            "FID_DIV_CLS_CODE": "0",
            "FID_BLNG_CLS_CODE": "0",
            "FID_TRGT_CLS_CODE": "111111111",
            "FID_TRGT_EXLS_CLS_CODE": "0000000000",
            "FID_INPUT_PRICE_1": "",
            "FID_INPUT_PRICE_2": "",
            "FID_VOL_CNT": "",
            "FID_INPUT_DATE_1": "",
        }

        logger.info("업종별 종목 조회: sector=%s", sector_code)
        logger.debug("업종별 종목 요청 URL: %s, params: %s", url, params)
        try:
            resp = requests.get(url, headers=headers, params=params, timeout=10)
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as e:
            logger.error("업종별 종목 조회 실패: %s", e)
            raise

        _check_response(data, f"업종({sector_code}) 종목")

        items = data.get("output", [])
        rows = []
        for item in items:
            rows.append({
                "종목코드": item.get("mksc_shrn_iscd", ""),
                "종목명": item.get("hts_kor_isnm", ""),
                "현재가": _safe_numeric(item.get("stck_prpr")),
                "등락률": _safe_numeric(item.get("prdy_ctrt")),
                "거래량": _safe_numeric(item.get("acml_vol")),
            })

        df = pd.DataFrame(rows)
        logger.info("업종 종목 완료: sector=%s, %d건", sector_code, len(df))
        return df
