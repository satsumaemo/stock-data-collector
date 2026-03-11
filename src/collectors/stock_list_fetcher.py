"""국가별 전체 종목 리스트 수집 모듈.

SEC EDGAR, JPX, SSE, SZSE, HKEX, BRAPI 등 공개 데이터소스를 활용하여
국가별 상장 종목 리스트를 일괄 수집한다.
하드코딩 없이 외부 소스에서 최신 데이터를 실시간으로 가져온다.
"""

from __future__ import annotations

import io
import json
import re
import time
from typing import Callable

import requests

from src.utils.logger import get_logger

logger = get_logger(__name__)

# 진행 콜백 타입
ProgressCallback = Callable[[int, int, str], None] | None

# 공통 브라우저 UA
_BROWSER_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"


class StockListFetcher:
    """국가별 종목 리스트 수집기.

    모든 국가에 대해 하드코딩 대신 공개 데이터소스에서 실시간으로 종목 리스트를 가져온다.
    1차 소스 실패 시 자동으로 2차 소스(폴백)로 전환한다.
    """

    # SEC EDGAR requires "Company/App contact@email.com" format
    _USER_AGENT = "StockDataCollector/1.0 admin@stockcollector.local"

    # SEC 거래소명 → 내부 거래소코드 매핑
    _SEC_EXCHANGE_MAP: dict[str, str] = {
        "NYSE": "NYS",
        "Nasdaq": "NAS",
        "NASDAQ": "NAS",
        "AMEX": "AMS",
        "CBOE": "AMS",
        "BATS": "AMS",
    }

    # ================================================================== #
    #  US: SEC EDGAR + NASDAQ Screener 폴백
    # ================================================================== #

    def fetch_us_stocks(
        self, progress_callback: ProgressCallback = None,
    ) -> list[dict]:
        """미국 전체 상장 종목(NYSE+NASDAQ+AMEX)을 수집한다.

        1차: SEC EDGAR company_tickers_exchange.json (거래소 정보 포함)
        2차 폴백: NASDAQ Screener API (거래소별 조회)
        """
        stocks = self._fetch_us_from_sec_edgar(progress_callback)
        if stocks:
            return stocks

        logger.warning("SEC EDGAR 실패, NASDAQ Screener API로 폴백")
        if progress_callback:
            progress_callback(0, 1, "SEC EDGAR 실패, NASDAQ Screener로 전환...")
        return self._fetch_us_from_nasdaq_screener(progress_callback)

    def _fetch_us_from_sec_edgar(
        self, progress_callback: ProgressCallback = None,
    ) -> list[dict]:
        """SEC EDGAR company_tickers_exchange.json에서 종목 리스트를 수집한다."""
        url = "https://www.sec.gov/files/company_tickers_exchange.json"
        logger.info("SEC EDGAR 종목 리스트 수집 시작: %s", url)

        if progress_callback:
            progress_callback(0, 1, "SEC EDGAR 데이터 다운로드 중...")

        try:
            resp = requests.get(
                url,
                headers={"User-Agent": self._USER_AGENT},
                timeout=30,
            )
            resp.raise_for_status()
            raw = resp.json()
        except Exception as e:
            logger.error("SEC EDGAR 데이터 다운로드 실패: %s", e)
            return []

        fields = raw.get("fields", [])
        data_rows = raw.get("data", [])
        if not data_rows:
            logger.error("SEC EDGAR 데이터가 비어있음")
            return []

        try:
            idx_ticker = fields.index("ticker")
            idx_name = fields.index("name")
            idx_exchange = fields.index("exchange")
        except ValueError:
            logger.error("SEC EDGAR 필드 구조 변경됨: %s", fields)
            return []

        stocks: list[dict] = []
        total = len(data_rows)
        for i, row in enumerate(data_rows):
            ticker = str(row[idx_ticker]).strip().upper()
            name = str(row[idx_name]).strip()
            exchange_raw = str(row[idx_exchange]).strip()

            if not ticker:
                continue
            if any(c in ticker for c in ("/", "^", "#")):
                continue

            exchange_code = self._SEC_EXCHANGE_MAP.get(exchange_raw, "")
            if not exchange_code:
                continue

            stocks.append({
                "stock_code": ticker,
                "exchange": exchange_code,
                "stock_name": name,
                "yfinance_ticker": ticker,
                "country": "US",
                "currency": "USD",
            })

            if progress_callback and (i + 1) % 1000 == 0:
                progress_callback(i + 1, total, f"SEC EDGAR 파싱: {i + 1}/{total}")

        if progress_callback:
            progress_callback(total, total, f"SEC EDGAR 종목 수집 완료: {len(stocks)}개")

        logger.info("SEC EDGAR 종목 리스트 수집 완료: %d개 (NYSE/NAS/AMEX)", len(stocks))
        return stocks

    def _fetch_us_from_nasdaq_screener(
        self, progress_callback: ProgressCallback = None,
    ) -> list[dict]:
        """NASDAQ Screener API에서 전체 미국 종목을 수집한다 (폴백용)."""
        base_url = "https://api.nasdaq.com/api/screener/stocks"
        headers = {"User-Agent": _BROWSER_UA, "Accept": "application/json"}
        exchanges = [("NASDAQ", "NAS"), ("NYSE", "NYS"), ("AMEX", "AMS")]

        stocks: list[dict] = []
        for ex_idx, (exchange_name, exchange_code) in enumerate(exchanges):
            if progress_callback:
                progress_callback(
                    ex_idx, len(exchanges),
                    f"NASDAQ Screener: {exchange_name} 종목 다운로드 중...",
                )
            try:
                resp = requests.get(
                    base_url,
                    params={
                        "tableonly": "true",
                        "limit": "10000",
                        "offset": "0",
                        "exchange": exchange_name.lower(),
                    },
                    headers=headers,
                    timeout=30,
                )
                resp.raise_for_status()
                data = resp.json()
                rows = data.get("data", {}).get("table", {}).get("rows", [])
                for row in rows:
                    symbol = str(row.get("symbol", "")).strip().upper()
                    name = str(row.get("name", "")).strip()
                    if not symbol or any(c in symbol for c in ("/", "^", "#")):
                        continue
                    stocks.append({
                        "stock_code": symbol,
                        "exchange": exchange_code,
                        "stock_name": name,
                        "yfinance_ticker": symbol,
                        "country": "US",
                        "currency": "USD",
                    })
                logger.info("NASDAQ Screener %s: %d개 수집", exchange_name, len(rows))
            except Exception as e:
                logger.error("NASDAQ Screener %s 실패: %s", exchange_name, e)
            time.sleep(1)

        if progress_callback:
            progress_callback(
                len(exchanges), len(exchanges),
                f"NASDAQ Screener 종목 수집 완료: {len(stocks)}개",
            )
        logger.info("NASDAQ Screener 전체 종목 수집 완료: %d개", len(stocks))
        return stocks

    # ================================================================== #
    #  JP: JPX 공식 상장 종목 Excel + yfinance 폴백
    # ================================================================== #

    def fetch_jp_stocks(
        self, progress_callback: ProgressCallback = None,
    ) -> list[dict]:
        """일본 전체 상장 종목을 수집한다.

        1차: JPX(도쿄거래소) 공식 상장종목 Excel
        2차 폴백: yfinance 코드 범위 스캔
        """
        stocks = self._fetch_jp_from_jpx(progress_callback)
        if stocks:
            return stocks

        logger.warning("JPX Excel 실패, yfinance 스캔으로 폴백")
        if progress_callback:
            progress_callback(0, 1, "JPX 실패, yfinance 스캔으로 전환...")
        return self._fetch_jp_from_yfinance(progress_callback)

    def _fetch_jp_from_jpx(
        self, progress_callback: ProgressCallback = None,
    ) -> list[dict]:
        """JPX 공식 상장종목 Excel에서 일본 종목을 수집한다.

        https://www.jpx.co.jp/markets/statistics-equities/misc/tvdivq0000001vg2-att/data_j.xls
        프라임/스탠다드/그로스 시장의 전체 주식 종목을 가져온다.
        """
        url = "https://www.jpx.co.jp/markets/statistics-equities/misc/tvdivq0000001vg2-att/data_j.xls"
        logger.info("JPX 종목 리스트 수집 시작: %s", url)

        if progress_callback:
            progress_callback(0, 1, "JPX 상장종목 Excel 다운로드 중...")

        try:
            resp = requests.get(url, headers={"User-Agent": _BROWSER_UA}, timeout=30)
            resp.raise_for_status()
        except Exception as e:
            logger.error("JPX Excel 다운로드 실패: %s", e)
            return []

        try:
            import pandas as pd
            df = pd.read_excel(io.BytesIO(resp.content), header=0)
        except Exception as e:
            logger.error("JPX Excel 파싱 실패: %s", e)
            return []

        # 컬럼: 日付, コード, 銘柄名, 市場・商品区分, 33業種コード, ...
        col_code = "コード"
        col_name = "銘柄名"
        col_market = "市場・商品区分"

        if col_code not in df.columns:
            logger.error("JPX Excel 컬럼 구조 변경됨: %s", list(df.columns))
            return []

        # 주식 종목만 필터 (ETF/ETN, REIT, PRO Market 제외)
        stock_markets = {"プライム（内国株式）", "スタンダード（内国株式）", "グロース（内国株式）",
                         "プライム（外国株式）", "スタンダード（外国株式）", "グロース（外国株式）"}
        df_stocks = df[df[col_market].isin(stock_markets)].copy()

        stocks: list[dict] = []
        total = len(df_stocks)
        for i, (_, row) in enumerate(df_stocks.iterrows()):
            code_raw = row[col_code]
            if pd.isna(code_raw):
                continue
            code = str(code_raw).strip()
            # 순수 숫자 코드는 정수 변환 후 문자열 (1301.0 → "1301")
            try:
                code = str(int(float(code)))
            except (ValueError, TypeError):
                pass  # "130A" 같은 알파벳 포함 코드는 그대로 유지
            name = str(row[col_name]).strip() if not pd.isna(row[col_name]) else ""
            if not code:
                continue

            stocks.append({
                "stock_code": code,
                "exchange": "TSE",
                "stock_name": name,
                "yfinance_ticker": f"{code}.T",
                "country": "JP",
                "currency": "JPY",
            })

            if progress_callback and (i + 1) % 500 == 0:
                progress_callback(i + 1, total, f"JPX 파싱: {i + 1}/{total}")

        if progress_callback:
            progress_callback(total, total, f"JPX 종목 수집 완료: {len(stocks)}개")

        logger.info("JPX 종목 리스트 수집 완료: %d개", len(stocks))
        return stocks

    def _fetch_jp_from_yfinance(
        self, progress_callback: ProgressCallback = None,
    ) -> list[dict]:
        """yfinance 코드 범위 스캔으로 일본 종목을 수집한다 (폴백용)."""
        import yfinance as yf

        # 1000~9999 범위를 배치로 스캔
        codes = [f"{c}" for c in range(1000, 10000)]
        total = len(codes)
        stocks: list[dict] = []
        batch_size = 50

        for batch_start in range(0, total, batch_size):
            batch = codes[batch_start: batch_start + batch_size]
            tickers_str = " ".join(f"{c}.T" for c in batch)

            try:
                data = yf.download(tickers_str, period="1d", progress=False, threads=True)
                if data is not None and not data.empty:
                    valid = self._extract_valid_tickers(data)
                    for code in batch:
                        yf_ticker = f"{code}.T"
                        if yf_ticker in valid:
                            stocks.append({
                                "stock_code": code,
                                "exchange": "TSE",
                                "stock_name": "",
                                "yfinance_ticker": yf_ticker,
                                "country": "JP",
                                "currency": "JPY",
                            })
            except Exception:
                pass

            done = min(batch_start + batch_size, total)
            if progress_callback and done % 500 < batch_size:
                progress_callback(
                    done, total,
                    f"일본 yfinance 스캔: {done}/{total} (확인: {len(stocks)}개)",
                )
            time.sleep(0.3)

        if progress_callback:
            progress_callback(total, total, f"일본 종목 수집 완료: {len(stocks)}개")

        logger.info("일본 yfinance 종목 스캔 완료: %d개", len(stocks))
        return stocks

    # ================================================================== #
    #  CN: SSE + SZSE 공식 API + yfinance 폴백
    # ================================================================== #

    def fetch_cn_stocks(
        self, progress_callback: ProgressCallback = None,
    ) -> list[dict]:
        """중국 전체 상장 종목(상해+심천)을 수집한다.

        1차: SSE/SZSE 공식 API (상해증권거래소 + 심천증권거래소)
        2차 폴백: yfinance 코드 범위 스캔
        """
        stocks = self._fetch_cn_from_exchanges(progress_callback)
        if stocks:
            return stocks

        logger.warning("SSE/SZSE API 실패, yfinance 스캔으로 폴백")
        if progress_callback:
            progress_callback(0, 1, "SSE/SZSE 실패, yfinance 스캔으로 전환...")
        return self._fetch_cn_from_yfinance(progress_callback)

    def _fetch_cn_from_exchanges(
        self, progress_callback: ProgressCallback = None,
    ) -> list[dict]:
        """SSE/SZSE 공식 API에서 중국 종목을 수집한다."""
        stocks: list[dict] = []

        # ---- 상해 (SSE) ----
        if progress_callback:
            progress_callback(0, 2, "상해증권거래소(SSE) 종목 다운로드 중...")

        sse_stocks = self._fetch_sse_stocks()
        stocks.extend(sse_stocks)
        logger.info("SSE 종목 수집: %d개", len(sse_stocks))

        # ---- 심천 (SZSE) ----
        if progress_callback:
            progress_callback(1, 2, "심천증권거래소(SZSE) 종목 다운로드 중...")

        szse_stocks = self._fetch_szse_stocks()
        stocks.extend(szse_stocks)
        logger.info("SZSE 종목 수집: %d개", len(szse_stocks))

        if not stocks:
            return []

        if progress_callback:
            progress_callback(2, 2, f"중국 종목 수집 완료: {len(stocks)}개 (SSE: {len(sse_stocks)}, SZSE: {len(szse_stocks)})")

        logger.info("중국 종목 리스트 수집 완료: %d개 (SSE %d + SZSE %d)", len(stocks), len(sse_stocks), len(szse_stocks))
        return stocks

    def _fetch_sse_stocks(self) -> list[dict]:
        """상해증권거래소(SSE) API에서 A주 종목을 수집한다."""
        url = (
            "http://query.sse.com.cn/sseQuery/commonQuery.do"
            "?sqlId=COMMON_SSE_CP_GPJCTPZ_GPLB_GP_L"
            "&isPagination=false&pageHelp.pageSize=5000"
        )
        try:
            resp = requests.get(
                url,
                headers={"User-Agent": _BROWSER_UA, "Referer": "http://www.sse.com.cn/"},
                timeout=30,
            )
            resp.raise_for_status()
            data = resp.json()
        except Exception as e:
            logger.error("SSE API 실패: %s", e)
            return []

        results = data.get("result", [])
        stocks: list[dict] = []
        for item in results:
            code = str(item.get("A_STOCK_CODE", "")).strip()
            name = str(item.get("COMPANY_ABBR", "")).strip()
            delist = str(item.get("DELIST_DATE", "")).strip()

            if not code or delist != "-":
                continue  # 상장폐지 종목 제외

            stocks.append({
                "stock_code": code,
                "exchange": "SHS",
                "stock_name": name,
                "yfinance_ticker": f"{code}.SS",
                "country": "CN",
                "currency": "CNY",
            })

        return stocks

    def _fetch_szse_stocks(self) -> list[dict]:
        """심천증권거래소(SZSE)에서 A주 종목을 수집한다.

        Excel 일괄 다운로드를 우선 시도하고, 실패 시 JSON 페이지네이션으로 폴백한다.
        """
        stocks = self._fetch_szse_via_excel()
        if stocks:
            return stocks

        logger.warning("SZSE Excel 실패, JSON API 페이지네이션으로 폴백")
        return self._fetch_szse_via_json()

    def _fetch_szse_via_excel(self) -> list[dict]:
        """SZSE Excel 일괄 다운로드로 종목을 수집한다."""
        url = "https://www.szse.cn/api/report/ShowReport?SHOWTYPE=xlsx&CATALOGID=1110&TABKEY=tab1&random=0.5"
        try:
            resp = requests.get(
                url,
                headers={"User-Agent": _BROWSER_UA, "Referer": "https://www.szse.cn/"},
                timeout=60,
            )
            resp.raise_for_status()
        except Exception as e:
            logger.error("SZSE Excel 다운로드 실패: %s", e)
            return []

        try:
            import pandas as pd
            df = pd.read_excel(io.BytesIO(resp.content), header=0)
        except Exception as e:
            logger.error("SZSE Excel 파싱 실패: %s", e)
            return []

        # 컬럼: 板块, A股代码, A股简称, A股上市日期, ...
        col_code = "A股代码"
        col_name = "A股简称"
        if col_code not in df.columns:
            # 컬럼명이 영문일 수도 있음
            for c in df.columns:
                if "代码" in str(c) or "code" in str(c).lower():
                    col_code = c
                if "简称" in str(c) or "name" in str(c).lower():
                    col_name = c

        stocks: list[dict] = []
        for _, row in df.iterrows():
            code = str(row.get(col_code, "")).strip()
            name = str(row.get(col_name, "")).strip()
            if not code or not code.isdigit():
                continue

            stocks.append({
                "stock_code": code,
                "exchange": "SZS",
                "stock_name": name,
                "yfinance_ticker": f"{code}.SZ",
                "country": "CN",
                "currency": "CNY",
            })

        logger.info("SZSE Excel 종목 수집: %d개", len(stocks))
        return stocks

    def _fetch_szse_via_json(self) -> list[dict]:
        """SZSE JSON API 페이지네이션으로 종목을 수집한다 (폴백용)."""
        stocks: list[dict] = []
        page = 1
        max_pages = 200

        while page <= max_pages:
            url = (
                f"https://www.szse.cn/api/report/ShowReport/data"
                f"?SHOWTYPE=JSON&CATALOGID=1110&TABKEY=tab1"
                f"&PAGENO={page}&PAGESIZE=100&random=0.5"
            )
            try:
                resp = requests.get(
                    url,
                    headers={
                        "User-Agent": _BROWSER_UA,
                        "Referer": "https://www.szse.cn/",
                        "Accept": "application/json",
                    },
                    timeout=30,
                )
                resp.raise_for_status()
                raw = resp.json()
            except Exception as e:
                logger.error("SZSE JSON 페이지 %d 실패: %s", page, e)
                break

            if not isinstance(raw, list) or not raw:
                break

            meta = raw[0].get("metadata", {})
            rows = raw[0].get("data", [])
            total_pages = int(meta.get("pagecount", 0))

            if not rows:
                break

            for item in rows:
                code = str(item.get("agdm", "")).strip()
                name_raw = str(item.get("agjc", "")).strip()
                name = re.sub(r"<[^>]+>", "", name_raw).strip()
                if not code:
                    continue

                stocks.append({
                    "stock_code": code,
                    "exchange": "SZS",
                    "stock_name": name,
                    "yfinance_ticker": f"{code}.SZ",
                    "country": "CN",
                    "currency": "CNY",
                })

            if page >= total_pages:
                break
            page += 1
            time.sleep(0.5)

        return stocks

    def _fetch_cn_from_yfinance(
        self, progress_callback: ProgressCallback = None,
    ) -> list[dict]:
        """yfinance 코드 범위 스캔으로 중국 종목을 수집한다 (폴백용)."""
        import yfinance as yf

        sh_codes = [f"{c:06d}" for c in range(600000, 604000)]
        sz_codes = (
            [f"{c:06d}" for c in range(1, 3000)]
            + [f"{c:06d}" for c in range(300001, 302000)]
        )

        all_entries = [(c, "SHS", ".SS") for c in sh_codes] + [(c, "SZS", ".SZ") for c in sz_codes]
        total = len(all_entries)
        stocks: list[dict] = []
        batch_size = 50

        for batch_start in range(0, total, batch_size):
            batch = all_entries[batch_start: batch_start + batch_size]
            tickers_str = " ".join(f"{code}{suffix}" for code, _, suffix in batch)

            try:
                data = yf.download(tickers_str, period="1d", progress=False, threads=True)
                if data is not None and not data.empty:
                    valid = self._extract_valid_tickers(data)
                    for code, exchange, suffix in batch:
                        yf_ticker = f"{code}{suffix}"
                        if yf_ticker in valid:
                            stocks.append({
                                "stock_code": code,
                                "exchange": exchange,
                                "stock_name": "",
                                "yfinance_ticker": yf_ticker,
                                "country": "CN",
                                "currency": "CNY",
                            })
            except Exception:
                pass

            done = min(batch_start + batch_size, total)
            if progress_callback and done % 500 < batch_size:
                progress_callback(
                    done, total,
                    f"중국 yfinance 스캔: {done}/{total} (확인: {len(stocks)}개)",
                )
            time.sleep(0.5)

        if progress_callback:
            progress_callback(total, total, f"중국 종목 수집 완료: {len(stocks)}개")

        logger.info("중국 yfinance 종목 스캔 완료: %d개", len(stocks))
        return stocks

    # ================================================================== #
    #  HK: HKEX 공식 상장증권 Excel + yfinance 폴백
    # ================================================================== #

    def fetch_hk_stocks(
        self, progress_callback: ProgressCallback = None,
    ) -> list[dict]:
        """홍콩 전체 상장 종목을 수집한다.

        1차: HKEX 공식 상장증권 Excel (ListOfSecurities.xlsx)
        2차 폴백: yfinance 코드 범위 스캔
        """
        stocks = self._fetch_hk_from_hkex(progress_callback)
        if stocks:
            return stocks

        logger.warning("HKEX Excel 실패, yfinance 스캔으로 폴백")
        if progress_callback:
            progress_callback(0, 1, "HKEX 실패, yfinance 스캔으로 전환...")
        return self._fetch_hk_from_yfinance(progress_callback)

    def _fetch_hk_from_hkex(
        self, progress_callback: ProgressCallback = None,
    ) -> list[dict]:
        """HKEX 공식 상장증권 Excel에서 홍콩 주식 종목을 수집한다."""
        url = "https://www.hkex.com.hk/eng/services/trading/securities/securitieslists/ListOfSecurities.xlsx"
        logger.info("HKEX 종목 리스트 수집 시작: %s", url)

        if progress_callback:
            progress_callback(0, 1, "HKEX 상장증권 Excel 다운로드 중...")

        try:
            resp = requests.get(url, headers={"User-Agent": _BROWSER_UA}, timeout=60)
            resp.raise_for_status()
        except Exception as e:
            logger.error("HKEX Excel 다운로드 실패: %s", e)
            return []

        try:
            import pandas as pd
            df = pd.read_excel(io.BytesIO(resp.content), header=2)
        except Exception as e:
            logger.error("HKEX Excel 파싱 실패: %s", e)
            return []

        # 컬럼: Stock Code, Name of Securities, Category, Sub-Category, ...
        col_code = "Stock Code"
        col_name = "Name of Securities"
        col_category = "Category"

        if col_code not in df.columns:
            logger.error("HKEX Excel 컬럼 구조 변경됨: %s", list(df.columns))
            return []

        # Equity 카테고리만 필터 (워런트, 채권, ETF 등 제외)
        df_equity = df[df[col_category] == "Equity"].copy()

        stocks: list[dict] = []
        total = len(df_equity)
        for i, (_, row) in enumerate(df_equity.iterrows()):
            try:
                code_raw = row[col_code]
                if isinstance(code_raw, (int, float)):
                    code = f"{int(code_raw):04d}"
                else:
                    code = str(code_raw).strip().zfill(4)
            except (ValueError, TypeError):
                continue

            name = str(row[col_name]).strip() if not isinstance(row[col_name], float) else ""

            if not code or not code.isdigit():
                continue

            stocks.append({
                "stock_code": code,
                "exchange": "HKS",
                "stock_name": name,
                "yfinance_ticker": f"{code}.HK",
                "country": "HK",
                "currency": "HKD",
            })

            if progress_callback and (i + 1) % 500 == 0:
                progress_callback(i + 1, total, f"HKEX 파싱: {i + 1}/{total}")

        if progress_callback:
            progress_callback(total, total, f"HKEX 종목 수집 완료: {len(stocks)}개")

        logger.info("HKEX 종목 리스트 수집 완료: %d개", len(stocks))
        return stocks

    def _fetch_hk_from_yfinance(
        self, progress_callback: ProgressCallback = None,
    ) -> list[dict]:
        """yfinance 코드 범위 스캔으로 홍콩 종목을 수집한다 (폴백용)."""
        import yfinance as yf

        codes = [f"{c:04d}" for c in range(1, 10000)]
        total = len(codes)
        stocks: list[dict] = []
        batch_size = 50

        for batch_start in range(0, total, batch_size):
            batch = codes[batch_start: batch_start + batch_size]
            tickers_str = " ".join(f"{c}.HK" for c in batch)

            try:
                data = yf.download(tickers_str, period="1d", progress=False, threads=True)
                if data is not None and not data.empty:
                    valid = self._extract_valid_tickers(data)
                    for code in batch:
                        yf_ticker = f"{code}.HK"
                        if yf_ticker in valid:
                            stocks.append({
                                "stock_code": code,
                                "exchange": "HKS",
                                "stock_name": "",
                                "yfinance_ticker": yf_ticker,
                                "country": "HK",
                                "currency": "HKD",
                            })
            except Exception:
                pass

            done = min(batch_start + batch_size, total)
            if progress_callback and done % 500 < batch_size:
                progress_callback(
                    done, total,
                    f"홍콩 yfinance 스캔: {done}/{total} (확인: {len(stocks)}개)",
                )
            time.sleep(0.3)

        if progress_callback:
            progress_callback(total, total, f"홍콩 종목 수집 완료: {len(stocks)}개")

        logger.info("홍콩 yfinance 종목 스캔 완료: %d개", len(stocks))
        return stocks

    # ================================================================== #
    #  BR: BRAPI + B3 API 폴백
    # ================================================================== #

    def fetch_br_stocks(
        self, progress_callback: ProgressCallback = None,
    ) -> list[dict]:
        """브라질 전체 상장 종목을 수집한다.

        1차: BRAPI (brapi.dev) - 브라질 주식 전용 무료 API
        2차 폴백: B3 공식 API (상장기업 리스트)
        """
        stocks = self._fetch_br_from_brapi(progress_callback)
        if stocks:
            return stocks

        logger.warning("BRAPI 실패, B3 API로 폴백")
        if progress_callback:
            progress_callback(0, 1, "BRAPI 실패, B3 API로 전환...")
        return self._fetch_br_from_b3(progress_callback)

    def _fetch_br_from_brapi(
        self, progress_callback: ProgressCallback = None,
    ) -> list[dict]:
        """brapi.dev API에서 브라질 주식 종목을 수집한다."""
        logger.info("BRAPI 종목 리스트 수집 시작")

        if progress_callback:
            progress_callback(0, 1, "BRAPI 종목 리스트 다운로드 중...")

        stocks: list[dict] = []
        page = 1
        max_pages = 50

        while page <= max_pages:
            try:
                resp = requests.get(
                    "https://brapi.dev/api/quote/list",
                    params={
                        "type": "stock",
                        "sortBy": "name",
                        "sortOrder": "asc",
                        "limit": "100",
                        "page": str(page),
                    },
                    headers={"User-Agent": _BROWSER_UA},
                    timeout=30,
                )
                resp.raise_for_status()
                data = resp.json()
            except Exception as e:
                logger.error("BRAPI 페이지 %d 실패: %s", page, e)
                break

            page_stocks = data.get("stocks", [])
            if not page_stocks:
                break

            total_count = data.get("totalCount", 0)
            has_next = data.get("hasNextPage", False)

            for item in page_stocks:
                symbol = str(item.get("stock", "")).strip().upper()
                name = str(item.get("name", "")).strip()
                if not symbol:
                    continue

                stocks.append({
                    "stock_code": symbol,
                    "exchange": "B3",
                    "stock_name": name,
                    "yfinance_ticker": f"{symbol}.SA",
                    "country": "BR",
                    "currency": "BRL",
                })

            if progress_callback:
                progress_callback(
                    len(stocks), total_count,
                    f"BRAPI 수집: {len(stocks)}/{total_count}",
                )

            if not has_next:
                break
            page += 1
            time.sleep(0.5)

        if progress_callback:
            progress_callback(len(stocks), len(stocks), f"BRAPI 종목 수집 완료: {len(stocks)}개")

        logger.info("BRAPI 종목 리스트 수집 완료: %d개", len(stocks))
        return stocks

    def _fetch_br_from_b3(
        self, progress_callback: ProgressCallback = None,
    ) -> list[dict]:
        """B3 공식 API에서 브라질 상장기업을 수집한다 (폴백용)."""
        import base64 as b64

        logger.info("B3 API 종목 리스트 수집 시작")
        stocks: list[dict] = []
        page = 1
        page_size = 120
        max_pages = 50

        while page <= max_pages:
            if progress_callback:
                progress_callback(page - 1, max_pages, f"B3 API 페이지 {page} 다운로드 중...")

            params = json.dumps({"language": "en-us", "pageNumber": page, "pageSize": page_size})
            encoded = b64.b64encode(params.encode()).decode()
            url = f"https://sistemaswebb3-listados.b3.com.br/listedCompaniesProxy/CompanyCall/GetInitialCompanies/{encoded}"

            try:
                resp = requests.get(url, headers={"User-Agent": _BROWSER_UA}, timeout=30)
                resp.raise_for_status()
                data = resp.json()
            except Exception as e:
                logger.error("B3 API 페이지 %d 실패: %s", page, e)
                break

            results = data.get("results", [])
            page_info = data.get("page", {})
            total_pages = page_info.get("totalPages", 0)

            if not results:
                break

            for item in results:
                code = str(item.get("issuingCompany", "")).strip().upper()
                name = str(item.get("companyName", "")).strip()

                if not code:
                    continue

                stocks.append({
                    "stock_code": code,
                    "exchange": "B3",
                    "stock_name": name,
                    "yfinance_ticker": f"{code}.SA",
                    "country": "BR",
                    "currency": "BRL",
                })

            if page >= total_pages:
                break
            page += 1
            time.sleep(0.5)

        if progress_callback:
            progress_callback(len(stocks), len(stocks), f"B3 종목 수집 완료: {len(stocks)}개")

        logger.info("B3 API 종목 리스트 수집 완료: %d개", len(stocks))
        return stocks

    # ================================================================== #
    #  공통 유틸리티
    # ================================================================== #

    @staticmethod
    def _extract_valid_tickers(data) -> set[str]:
        """yfinance download 결과에서 유효한 티커를 추출한다."""
        import pandas as pd

        valid: set[str] = set()
        if isinstance(data.columns, pd.MultiIndex):
            for col in data.columns:
                ticker_name = col[1] if len(col) > 1 else col[0]
                if data[col].notna().any():
                    valid.add(str(ticker_name))
        else:
            # 단일 티커일 때
            if data.notna().any().any():
                valid.add("single")
        return valid

    # ================================================================== #
    #  통합 디스패처
    # ================================================================== #

    def fetch_stocks_for_country(
        self, country: str, progress_callback: ProgressCallback = None,
    ) -> list[dict]:
        """국가코드 기반으로 해당 국가의 종목 리스트를 수집한다.

        Args:
            country: 국가코드 (US/JP/CN/HK/BR).
            progress_callback: ``(current, total, message)`` 콜백.

        Returns:
            종목 딕셔너리 리스트.
        """
        dispatchers = {
            "US": self.fetch_us_stocks,
            "JP": self.fetch_jp_stocks,
            "CN": self.fetch_cn_stocks,
            "HK": self.fetch_hk_stocks,
            "BR": self.fetch_br_stocks,
        }
        fn = dispatchers.get(country.upper())
        if fn is None:
            logger.warning("지원하지 않는 국가: %s", country)
            return []
        return fn(progress_callback=progress_callback)
