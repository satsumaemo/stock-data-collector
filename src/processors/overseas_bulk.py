"""해외주식 벌크 재무지표 수집 프로세서.

전체 해외 종목의 재무지표를 yfinance로 일괄 수집한다.
시가총액 상위 N개 필터, 진행률 콜백, 중지 기능을 지원한다.
"""

from __future__ import annotations

import time
from datetime import datetime
from typing import Callable

from src.utils.logger import get_logger

logger = get_logger(__name__)

# 콜백 타입
ProgressCallback = Callable[[int, int, str, float, float | None], None] | None
StopFlagFn = Callable[[], bool] | None


class OverseasBulkProcessor:
    """해외주식 벌크 재무지표 수집기.

    Args:
        yf_collector: YFinanceCollector 인스턴스.
        db: DatabaseManager 인스턴스.
    """

    def __init__(self, yf_collector, db) -> None:
        self.yf_collector = yf_collector
        self.db = db

    def collect_financial_metrics(
        self,
        stocks: list[dict],
        progress_callback: ProgressCallback = None,
        stop_flag_fn: StopFlagFn = None,
        top_n_by_cap: int = 500,
    ) -> dict:
        """전체 종목의 재무지표를 벌크 수집한다.

        Args:
            stocks: ``[{"stock_code", "exchange", "yfinance_ticker"}, ...]``
            progress_callback: ``(current, total, stock_code, elapsed, eta)``
            stop_flag_fn: ``() -> bool`` — True이면 수집 중단.
            top_n_by_cap: 시가총액 상위 N개만 수집 (0이면 전체).

        Returns:
            ``{"total": N, "success": M, "skipped": S, "failed": F}``
        """
        if not stocks:
            return {"total": 0, "success": 0, "skipped": 0, "failed": 0}

        # 1. 시가총액 필터링 (상위 N개)
        if top_n_by_cap > 0 and len(stocks) > top_n_by_cap:
            stocks = self._filter_by_market_cap(
                stocks, top_n_by_cap, progress_callback, stop_flag_fn,
            )
            if stop_flag_fn and stop_flag_fn():
                return {"total": 0, "success": 0, "skipped": 0, "failed": 0}

        # 2. 오늘 이미 수집된 종목 skip
        collected_today = self.db.get_overseas_stocks_collected_today()
        original_total = len(stocks)
        skipped_count = 0
        target_stocks = []
        for s in stocks:
            key = f"{s['stock_code']}_{s.get('exchange', '')}"
            if key in collected_today:
                skipped_count += 1
            else:
                target_stocks.append(s)

        if skipped_count > 0:
            logger.info(
                "오늘 이미 수집된 %d개 종목 건너뜀 (대상: %d개)",
                skipped_count, len(target_stocks),
            )

        total = len(target_stocks)
        success = 0
        failed = 0
        start_time = time.time()

        for i, stock in enumerate(target_stocks):
            # 중지 체크
            if stop_flag_fn and stop_flag_fn():
                logger.info("사용자 요청으로 수집 중단 (진행: %d/%d)", i, total)
                break

            stock_code = stock["stock_code"]
            exchange = stock.get("exchange", "")
            yf_ticker = stock.get("yfinance_ticker", stock_code)

            elapsed = time.time() - start_time
            eta = (elapsed / (i + 1)) * (total - i - 1) if i > 0 else None

            if progress_callback:
                progress_callback(i + 1, total, stock_code, elapsed, eta)

            try:
                info = self.yf_collector.get_stock_info(yf_ticker)
                if not info:
                    failed += 1
                    continue

                metrics = {
                    "fiscal_year": str(datetime.now().year),
                    "PER": info.get("PER"),
                    "PBR": info.get("PBR"),
                    "EPS": info.get("EPS"),
                    "BPS": info.get("BPS"),
                    "ROE": info.get("ROE"),
                    "ROA": info.get("ROA"),
                    "영업이익률": info.get("영업이익률"),
                    "부채비율": info.get("부채비율"),
                    "시가총액": info.get("시가총액"),
                    "배당수익률": info.get("배당수익률"),
                    "데이터소스": "yfinance",
                }
                self.db.save_overseas_financial_metrics(stock_code, exchange, metrics)

                # 종목명 업데이트
                name = info.get("종목명", "")
                if name:
                    self.db.save_overseas_stock({
                        "stock_code": stock_code,
                        "exchange": exchange,
                        "stock_name": name,
                        "yfinance_ticker": yf_ticker,
                        "country": stock.get("country", ""),
                        "currency": info.get("통화", stock.get("currency", "")),
                    })

                success += 1
            except Exception as e:
                logger.warning("재무지표 수집 실패 (%s): %s", yf_ticker, e)
                failed += 1

            time.sleep(0.5)

        result = {
            "total": original_total,
            "success": success,
            "skipped": skipped_count,
            "failed": failed,
        }
        logger.info(
            "벌크 재무지표 수집 완료: 전체=%d 성공=%d 건너뜀=%d 실패=%d",
            result["total"], result["success"], result["skipped"], result["failed"],
        )
        return result

    def _filter_by_market_cap(
        self,
        stocks: list[dict],
        top_n: int,
        progress_callback: ProgressCallback = None,
        stop_flag_fn: StopFlagFn = None,
    ) -> list[dict]:
        """시가총액 기준 상위 N개 종목만 필터링한다."""
        logger.info("시가총액 기준 상위 %d개 필터링 시작 (%d개 대상)", top_n, len(stocks))

        cap_data: list[tuple[dict, int]] = []
        total = len(stocks)

        for i, stock in enumerate(stocks):
            if stop_flag_fn and stop_flag_fn():
                return stocks[:top_n]

            yf_ticker = stock.get("yfinance_ticker", stock["stock_code"])
            try:
                tk = __import__("yfinance").Ticker(yf_ticker)
                info = tk.info
                mcap = info.get("marketCap")
                if mcap and mcap > 0:
                    cap_data.append((stock, mcap))
            except Exception:
                pass

            if progress_callback and (i + 1) % 50 == 0:
                elapsed = 0.0
                progress_callback(
                    i + 1, total, f"시가총액 확인: {yf_ticker}",
                    elapsed, None,
                )
            time.sleep(0.2)

        # 시가총액 내림차순 정렬
        cap_data.sort(key=lambda x: x[1], reverse=True)
        filtered = [item[0] for item in cap_data[:top_n]]
        logger.info(
            "시가총액 필터 완료: %d개 → 상위 %d개",
            len(cap_data), len(filtered),
        )
        return filtered
