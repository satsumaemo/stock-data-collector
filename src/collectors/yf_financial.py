"""yfinance 기반 해외주식 재무지표 수집 모듈.

yfinance(Yahoo Finance 비공식 API)를 통해 해외주식의 재무지표,
재무제표, 현재가를 수집한다. KIS가 제공하지 않는 PER, PBR, ROE 등의
재무비율과 브라질 등 KIS 미지원 거래소의 시세를 보완한다.

Note:
    - yfinance는 비공식 API이므로 간혹 실패할 수 있다.
    - 과도한 호출을 자제하고 일 1회 캐싱을 권장한다.
    - 중소형주에서 일부 지표가 None일 수 있으며, 이는 정상이다.
"""

from __future__ import annotations

from datetime import datetime

import pandas as pd
import yfinance as yf

from src.utils.logger import get_logger

logger = get_logger(__name__)

# yfinance Ticker.info 키 → 한국어 라벨 매핑
_INFO_FIELDS: dict[str, str] = {
    "trailingPE": "PER",
    "forwardPE": "선행PER",
    "priceToBook": "PBR",
    "trailingEps": "EPS",
    "bookValue": "BPS",
    "returnOnEquity": "ROE",
    "returnOnAssets": "ROA",
    "operatingMargins": "영업이익률",
    "profitMargins": "순이익률",
    "debtToEquity": "부채비율",
    "marketCap": "시가총액",
    "dividendYield": "배당수익률",
}

# 소수점 → 퍼센트 변환 대상 필드
_PERCENT_FIELDS = {"ROE", "ROA", "영업이익률", "순이익률", "배당수익률"}


def _to_percent(value: float | None) -> float | None:
    """소수점 비율을 퍼센트로 변환한다 (예: 0.25 → 25.0)."""
    if value is None:
        return None
    return round(value * 100, 2)


class YFinanceCollector:
    """yfinance 해외주식 재무지표 수집기.

    Yahoo Finance에서 재무지표, 재무제표, 현재가를 수집한다.
    """

    # ------------------------------------------------------------------ #
    #  단일 종목 재무지표
    # ------------------------------------------------------------------ #

    def get_stock_info(self, ticker: str) -> dict:
        """단일 종목의 재무지표를 조회한다.

        Args:
            ticker: yfinance 티커 (예: ``"AAPL"``, ``"7203.T"``).

        Returns:
            재무지표 딕셔너리. 조회 실패 시 빈 딕셔너리.

        Note:
            ROE, ROA, 영업이익률, 순이익률, 배당수익률은
            소수점(0.25)을 퍼센트(25.0)로 자동 변환한다.
        """
        logger.info("yfinance 재무지표 조회: %s", ticker)
        try:
            tk = yf.Ticker(ticker)
            info = tk.info
        except Exception as e:
            logger.warning("yfinance 재무지표 조회 실패 (%s): %s", ticker, e)
            return {}

        if not info or info.get("regularMarketPrice") is None:
            logger.warning("yfinance 데이터 없음: %s", ticker)
            return {}

        result: dict = {"티커": ticker}

        for api_key, label in _INFO_FIELDS.items():
            value = info.get(api_key)
            # 퍼센트 변환 대상이면 변환
            if label in _PERCENT_FIELDS and value is not None:
                value = _to_percent(value)
            result[label] = value

        # 종목명, 섹터, 산업
        result["종목명"] = info.get("shortName", info.get("longName", ""))
        result["섹터"] = info.get("sector", "")
        result["산업"] = info.get("industry", "")
        result["통화"] = info.get("currency", "")
        result["조회시각"] = datetime.now().isoformat()

        logger.info(
            "yfinance 재무지표 완료: %s PER=%s PBR=%s ROE=%s",
            ticker, result.get("PER"), result.get("PBR"), result.get("ROE"),
        )
        return result

    # ------------------------------------------------------------------ #
    #  재무제표 3종
    # ------------------------------------------------------------------ #

    def get_financial_statements(self, ticker: str) -> dict[str, pd.DataFrame]:
        """재무제표 3종(대차대조표, 손익계산서, 현금흐름표)을 조회한다.

        Args:
            ticker: yfinance 티커.

        Returns:
            ``{"balance_sheet": ..., "income_stmt": ..., "cashflow": ...}``
            형태 딕셔너리. 각 값은 최근 3~4년치 DataFrame.
        """
        logger.info("yfinance 재무제표 조회: %s", ticker)
        try:
            tk = yf.Ticker(ticker)
            result = {
                "balance_sheet": tk.balance_sheet,
                "income_stmt": tk.income_stmt,
                "cashflow": tk.cashflow,
            }
            for key, df in result.items():
                count = len(df.columns) if df is not None and not df.empty else 0
                logger.info("  %s: %d기", key, count)
            return result
        except Exception as e:
            logger.warning("yfinance 재무제표 조회 실패 (%s): %s", ticker, e)
            return {
                "balance_sheet": pd.DataFrame(),
                "income_stmt": pd.DataFrame(),
                "cashflow": pd.DataFrame(),
            }

    # ------------------------------------------------------------------ #
    #  복수 종목 일괄 조회
    # ------------------------------------------------------------------ #

    def get_multiple_stock_info(self, tickers: list[str]) -> pd.DataFrame:
        """복수 종목의 재무지표를 일괄 조회한다.

        각 종목별로 개별 에러를 처리하여 한 종목 실패 시에도
        나머지 종목은 계속 조회한다.

        Args:
            tickers: yfinance 티커 리스트.

        Returns:
            종목별 재무지표 DataFrame.
        """
        logger.info("yfinance 복수 종목 재무지표 조회: %d종목", len(tickers))
        results: list[dict] = []

        for i, ticker in enumerate(tickers):
            try:
                info = self.get_stock_info(ticker)
                if info:
                    results.append(info)
            except Exception as e:
                logger.warning("종목 %s 조회 실패 (건너뜀): %s", ticker, e)

            if (i + 1) % 5 == 0:
                logger.info("yfinance 진행: %d/%d", i + 1, len(tickers))

        df = pd.DataFrame(results) if results else pd.DataFrame()
        logger.info("yfinance 복수 종목 완료: %d/%d 성공", len(results), len(tickers))
        return df

    # ------------------------------------------------------------------ #
    #  현재가 조회 (KIS 미지원 거래소용)
    # ------------------------------------------------------------------ #

    def get_current_price(self, ticker: str) -> dict:
        """yfinance로 현재가를 조회한다.

        KIS가 지원하지 않는 거래소(브라질 B3 등)의 시세를 조회할 때 사용한다.

        Args:
            ticker: yfinance 티커 (예: ``"PETR4.SA"``).

        Returns:
            현재가 정보 딕셔너리. 조회 실패 시 빈 딕셔너리.
        """
        logger.info("yfinance 현재가 조회: %s", ticker)
        try:
            tk = yf.Ticker(ticker)
            info = tk.info

            if not info or info.get("regularMarketPrice") is None:
                logger.warning("yfinance 현재가 데이터 없음: %s", ticker)
                return {}

            prev_close = info.get("previousClose") or info.get("regularMarketPreviousClose")
            current = info.get("regularMarketPrice") or info.get("currentPrice")
            diff = None
            rate = None
            if current is not None and prev_close:
                diff = round(current - prev_close, 4)
                rate = round(diff / prev_close * 100, 2) if prev_close != 0 else None

            result = {
                "티커": ticker,
                "종목명": info.get("shortName", ""),
                "현재가": current,
                "전일대비": diff,
                "등락률": rate,
                "거래량": info.get("regularMarketVolume"),
                "시가": info.get("regularMarketOpen"),
                "고가": info.get("regularMarketDayHigh"),
                "저가": info.get("regularMarketDayLow"),
                "통화": info.get("currency", ""),
                "데이터소스": "yfinance",
            }

            logger.info(
                "yfinance 현재가 완료: %s 현재가=%s %s",
                ticker, result.get("현재가"), result.get("통화"),
            )
            return result

        except Exception as e:
            logger.warning("yfinance 현재가 조회 실패 (%s): %s", ticker, e)
            return {}
