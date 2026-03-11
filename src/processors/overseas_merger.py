"""해외주식 데이터 통합 모듈.

KIS 해외 시세와 yfinance 재무지표를 합치는 기능을 제공한다.
브라질 등 KIS 미지원 거래소는 yfinance에서 시세까지 수집한다.
"""

from __future__ import annotations

from datetime import datetime

import pandas as pd

from src.collectors.kis_overseas import KISOverseasCollector
from src.collectors.yf_financial import YFinanceCollector
from src.utils.logger import get_logger
from src.utils.ticker_mapper import TickerMapper

logger = get_logger(__name__)


class OverseasDataMerger:
    """해외주식 데이터 통합기.

    KIS 해외 시세 + yfinance 재무지표를 하나로 합친다.
    브라질 등 KIS 미지원 거래소는 yfinance에서 시세도 가져온다.

    Args:
        kis_collector: KIS 해외 수집기. None이면 새로 생성한다.
        yf_collector: yfinance 수집기. None이면 새로 생성한다.
        mapper: 티커 매퍼. None이면 새로 생성한다.
    """

    def __init__(
        self,
        kis_collector: KISOverseasCollector | None = None,
        yf_collector: YFinanceCollector | None = None,
        mapper: TickerMapper | None = None,
    ) -> None:
        self.kis = kis_collector or KISOverseasCollector()
        self.yf = yf_collector or YFinanceCollector()
        self.mapper = mapper or TickerMapper()

    # ------------------------------------------------------------------ #
    #  데이터 병합
    # ------------------------------------------------------------------ #

    def merge_overseas_data(self, kis_price: dict, yf_info: dict) -> dict:
        """KIS 시세 + yfinance 재무지표를 하나로 병합한다.

        Args:
            kis_price: KIS 해외 현재가 딕셔너리.
            yf_info: yfinance 재무지표 딕셔너리.

        Returns:
            통합 데이터 딕셔너리.
        """
        result = {
            # KIS 시세 데이터
            "종목코드": kis_price.get("종목코드", ""),
            "거래소": kis_price.get("거래소", ""),
            "종목명": kis_price.get("종목명") or yf_info.get("종목명", ""),
            "현재가": kis_price.get("현재가"),
            "전일대비": kis_price.get("전일대비"),
            "등락률": kis_price.get("등락률"),
            "거래량": kis_price.get("거래량"),
            "시가": kis_price.get("시가"),
            "고가": kis_price.get("고가"),
            "저가": kis_price.get("저가"),
            "통화": kis_price.get("통화") or yf_info.get("통화", ""),
            # yfinance 재무지표
            "PER": yf_info.get("PER"),
            "선행PER": yf_info.get("선행PER"),
            "PBR": yf_info.get("PBR"),
            "EPS": yf_info.get("EPS"),
            "BPS": yf_info.get("BPS"),
            "ROE": yf_info.get("ROE"),
            "ROA": yf_info.get("ROA"),
            "영업이익률": yf_info.get("영업이익률"),
            "순이익률": yf_info.get("순이익률"),
            "부채비율": yf_info.get("부채비율"),
            "시가총액": yf_info.get("시가총액"),
            "배당수익률": yf_info.get("배당수익률"),
            # 메타
            "데이터소스": "KIS+yfinance",
            "시세지연": "15분 지연",
            "조회시각": datetime.now().isoformat(),
        }
        return result

    def merge_brazil_data(self, yf_info: dict) -> dict:
        """브라질 종목 데이터를 통합한다 (yfinance 전담).

        브라질은 KIS 미지원이므로 시세도 yfinance에서 가져온다.

        Args:
            yf_info: yfinance 재무지표 + 현재가 딕셔너리.

        Returns:
            통합 데이터 딕셔너리.
        """
        result = {
            "종목코드": yf_info.get("티커", ""),
            "거래소": "B3",
            "종목명": yf_info.get("종목명", ""),
            "현재가": yf_info.get("현재가"),
            "전일대비": yf_info.get("전일대비"),
            "등락률": yf_info.get("등락률"),
            "거래량": yf_info.get("거래량"),
            "시가": yf_info.get("시가"),
            "고가": yf_info.get("고가"),
            "저가": yf_info.get("저가"),
            "통화": yf_info.get("통화", "BRL"),
            # 재무지표
            "PER": yf_info.get("PER"),
            "선행PER": yf_info.get("선행PER"),
            "PBR": yf_info.get("PBR"),
            "EPS": yf_info.get("EPS"),
            "BPS": yf_info.get("BPS"),
            "ROE": yf_info.get("ROE"),
            "ROA": yf_info.get("ROA"),
            "영업이익률": yf_info.get("영업이익률"),
            "순이익률": yf_info.get("순이익률"),
            "부채비율": yf_info.get("부채비율"),
            "시가총액": yf_info.get("시가총액"),
            "배당수익률": yf_info.get("배당수익률"),
            # 메타
            "데이터소스": "yfinance",
            "시세지연": "실시간 (yfinance)",
            "조회시각": datetime.now().isoformat(),
        }
        return result

    # ------------------------------------------------------------------ #
    #  단일 종목 통합 조회
    # ------------------------------------------------------------------ #

    def get_full_overseas_stock(self, stock_code: str, exchange: str) -> dict:
        """해외주식 통합 데이터를 조회한다.

        거래소에 따라 자동으로 적절한 데이터 소스를 선택한다:
        - 브라질(B3): yfinance 전담 (시세 + 재무)
        - 기타: KIS 시세 + yfinance 재무

        Args:
            stock_code: 종목코드 (예: ``"AAPL"``, ``"PETR4.SA"``).
            exchange: 거래소코드 (예: ``"NAS"``, ``"B3"``).

        Returns:
            통합 데이터 딕셔너리.
        """
        exchange = exchange.upper()
        logger.info("해외 통합 조회: %s(%s)", stock_code, exchange)

        # 브라질 → yfinance 전담
        if self.mapper.is_brazil_exchange(exchange):
            return self._get_brazil_stock(stock_code)

        # 기타 거래소 → KIS 시세 + yfinance 재무
        return self._get_standard_stock(stock_code, exchange)

    def _get_brazil_stock(self, stock_code: str) -> dict:
        """브라질 종목 통합 데이터를 조회한다."""
        # 시세 + 재무를 한 번에 수집
        yf_ticker = stock_code if ".SA" in stock_code else f"{stock_code}.SA"

        # 현재가 조회
        price_info = self.yf.get_current_price(yf_ticker)
        # 재무지표 조회
        fin_info = self.yf.get_stock_info(yf_ticker)

        # 시세와 재무를 합침
        merged = {**fin_info, **price_info}
        return self.merge_brazil_data(merged)

    def _get_standard_stock(self, stock_code: str, exchange: str) -> dict:
        """일반 거래소(미국/일본/중국/홍콩) 통합 데이터를 조회한다."""
        # KIS 시세 조회
        kis_price: dict = {}
        try:
            kis_price = self.kis.get_overseas_price(stock_code, exchange)
        except Exception as e:
            logger.warning(
                "KIS 해외 시세 조회 실패 (%s/%s): %s. yfinance로 대체합니다.",
                stock_code, exchange, e,
            )

        # yfinance 티커 변환 후 재무지표 조회
        yf_ticker = self.mapper.kis_to_yfinance(stock_code, exchange)
        yf_info = self.yf.get_stock_info(yf_ticker)

        # KIS 시세 실패 시 yfinance 현재가로 대체
        if not kis_price:
            price_info = self.yf.get_current_price(yf_ticker)
            kis_price = {
                "종목코드": stock_code,
                "거래소": exchange,
                "종목명": price_info.get("종목명", ""),
                "현재가": price_info.get("현재가"),
                "전일대비": price_info.get("전일대비"),
                "등락률": price_info.get("등락률"),
                "거래량": price_info.get("거래량"),
                "시가": price_info.get("시가"),
                "고가": price_info.get("고가"),
                "저가": price_info.get("저가"),
                "통화": price_info.get("통화", ""),
            }

        return self.merge_overseas_data(kis_price, yf_info)

    # ------------------------------------------------------------------ #
    #  복수 종목 통합 조회
    # ------------------------------------------------------------------ #

    def get_multiple_full_overseas(self, stocks: list[dict]) -> pd.DataFrame:
        """복수 해외종목의 통합 데이터를 일괄 조회한다.

        Args:
            stocks: ``[{"code": "AAPL", "exchange": "NAS"}, ...]`` 형태 리스트.

        Returns:
            통합 데이터 DataFrame.
        """
        logger.info("복수 해외종목 통합 조회: %d종목", len(stocks))
        results: list[dict] = []

        for i, stock in enumerate(stocks):
            code = stock.get("code", "")
            exchange = stock.get("exchange", "")
            try:
                data = self.get_full_overseas_stock(code, exchange)
                results.append(data)
            except Exception as e:
                logger.warning(
                    "해외 통합 조회 실패 (%s/%s) (건너뜀): %s", code, exchange, e,
                )

            if (i + 1) % 3 == 0:
                logger.info("해외 통합 진행: %d/%d", i + 1, len(stocks))

        df = pd.DataFrame(results) if results else pd.DataFrame()
        logger.info("복수 해외 통합 완료: %d/%d 성공", len(results), len(stocks))
        return df
