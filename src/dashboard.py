"""Streamlit 기반 웹 대시보드 (DB-first + session_state 기반 상태 관리).

DB에 저장된 데이터를 우선 표시하고,
사용자가 명시적으로 "새로고침" 버튼을 누를 때만 API를 호출한다.

모든 사용자 상호작용 상태를 st.session_state로 관리하여
버튼 클릭 시 탭 이동/초기화 문제를 방지한다.

실행::

    streamlit run src/dashboard.py
"""

from __future__ import annotations

import os
import sys

# streamlit run src/dashboard.py 실행 시 sys.path[0]이 src/ 가 되어
# 'from src.xxx' import가 실패한다. 프로젝트 루트를 명시적으로 추가한다.
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

import logging
from datetime import datetime, timedelta

import pandas as pd
import streamlit as st

logger = logging.getLogger(__name__)

# ================================================================== #
#  페이지 설정
# ================================================================== #

st.set_page_config(
    page_title="Stock Data Collector",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded",
)


# ================================================================== #
#  session_state 초기화 (최상단 — 첫 로드 시 1회)
# ================================================================== #

_DEFAULTS: dict = {
    # 탭 1: 시세
    "tab1_api_result": None,        # API 조회 결과 (dict)
    "tab1_fetching": False,         # 데이터 수집 진행 중 플래그
    # 탭 2: 재무제표
    "tab2_fetching": False,
    "tab2_api_metrics": None,       # API에서 가져온 metrics_list
    "tab2_api_failed": None,        # 실패 연도 리스트
    "tab2_stmt_fetching": False,    # 재무제표 상세 수집 진행 중
    "tab2_stmt_result": None,       # 재무제표 상세 수집 결과
    # 탭 3: 순위
    "tab3_price_api_result": None,  # API 순위 조회 결과 (DataFrame)
    "tab3_bulk_running": False,     # 전체 업데이트 진행 중
    # 탭 4: 스크리닝
    "tab4_preset_result": None,     # 프리셋 결과 (DataFrame)
    "tab4_custom_result": None,     # 커스텀 결과 (DataFrame)
    # 탭 5: 찜목록
    "tab5_selected_group": None,    # 선택된 그룹 ID (None=전체)
    # 사이드바: 종목 선택
    "recent_stocks": [],            # 최근 조회 종목 코드 리스트 (최대 5개)
    # 해외주식
    "overseas_country": "한국",     # 선택된 국가
    "overseas_exchange": None,      # 선택된 해외 거래소
    "overseas_stock_code": "",      # 해외 종목코드
    "overseas_stock_name": "",      # 해외 종목명
    "overseas_price_result": None,  # 해외 현재가 조회 결과
    "overseas_fetching": False,     # 해외 데이터 수집 진행 중
    "overseas_fin_result": None,    # 해외 재무지표 결과
    "overseas_fin_fetching": False, # 해외 재무지표 수집 중
    "overseas_bulk_running": False, # 해외 전체 업데이트 진행 중
    # 해외 종목 리스트 / 벌크 수집
    "ov_list_fetching": False,       # 종목 리스트 수집 중
    "ov_list_result": None,          # 종목 리스트 수집 결과
    "ov_bulk_fin_running": False,    # 벌크 재무지표 수집 중
    "ov_bulk_fin_stop": False,       # 벌크 수집 중지 요청
    "ov_bulk_fin_progress": None,    # 벌크 수집 진행률 정보
    "ov_bulk_fin_result": None,      # 벌크 수집 결과
    "ov_list_page": 0,               # 종목 리스트 페이지네이션
    # KIS 연결 상태
    "kis_connected": None,           # None=미확인, True=연결됨, False=실패
    "kis_error_msg": "",             # 실패 시 에러 메시지
}

for _key, _val in _DEFAULTS.items():
    if _key not in st.session_state:
        st.session_state[_key] = _val


# ================================================================== #
#  DB 인스턴스 (세션 캐싱)
# ================================================================== #

@st.cache_resource
def _get_db():
    """DatabaseManager 싱글턴 (앱 세션 동안 1개만 유지)."""
    from src.storage.database import DatabaseManager
    return DatabaseManager()


# ================================================================== #
#  KIS 연결 상태 확인 (비블로킹 — 캐시 파일 우선, 네트워크는 명시적 요청 시만)
# ================================================================== #

def _check_kis_cache_only() -> tuple[bool, str]:
    """token_cache.json만 확인하여 유효한 토큰이 있는지 빠르게 판단한다.

    네트워크 호출 없음 — 페이지 렌더링을 블로킹하지 않는다.

    Returns:
        (성공 여부, 에러 메시지). 성공 시 에러 메시지는 빈 문자열.
    """
    try:
        from src.auth.kis_auth import KISAuth
        auth = KISAuth()  # 캐시 파일만 로드, 네트워크 호출 없음
        if auth._token.is_valid:
            return True, ""
        return False, "토큰이 만료되었거나 없습니다"
    except Exception as e:
        return False, str(e)


def _check_kis_connection_full() -> tuple[bool, str]:
    """KIS API에 실제 토큰 발급을 시도하여 연결 상태를 반환한다.

    네트워크 호출 포함 — 재연결 버튼 클릭 시에만 사용.

    Returns:
        (성공 여부, 에러 메시지). 성공 시 에러 메시지는 빈 문자열.
    """
    try:
        from src.auth.kis_auth import KISAuth
        auth = KISAuth()
        token = auth.get_access_token()
        if token:
            return True, ""
        return False, "토큰이 비어 있습니다"
    except Exception as e:
        return False, str(e)


def _init_kis_status() -> None:
    """앱 시작 시 KIS 연결 상태를 확인한다 (미확인 상태일 때만).

    캐시 파일만 확인하여 빠르게 판단한다 (블로킹 없음).
    """
    if st.session_state.get("kis_connected") is not None:
        return
    ok, err = _check_kis_cache_only()
    st.session_state["kis_connected"] = ok
    st.session_state["kis_error_msg"] = err


def _retry_kis_connection() -> None:
    """KIS 재연결을 시도하는 콜백 (네트워크 호출 포함)."""
    ok, err = _check_kis_connection_full()
    st.session_state["kis_connected"] = ok
    st.session_state["kis_error_msg"] = err


def _is_kis_available() -> bool:
    """KIS API 사용 가능 여부를 반환한다."""
    return st.session_state.get("kis_connected") is True


# ================================================================== #
#  DB 조회 캐싱 헬퍼 (TTL 5분 — 동일 세션 내 반복 쿼리 방지)
# ================================================================== #

@st.cache_data(ttl=300)
def _db_get_stock_list() -> pd.DataFrame:
    try:
        return _get_db().get_all_stocks()
    except Exception:
        return pd.DataFrame()


@st.cache_data(ttl=600)
def _db_get_stock_name_map() -> dict[str, str]:
    """종목코드→종목명 매핑 딕셔너리 (앱 시작 시 1회 로딩, 10분 캐싱)."""
    try:
        df = _get_db().get_all_stocks()
        if not df.empty:
            return dict(zip(df["stock_code"], df["stock_name"]))
    except Exception:
        pass
    return {}


def _stock_label(stock_code: str) -> str:
    """종목코드에 대응하는 '종목명 (코드)' 문자열을 반환한다."""
    name_map = _db_get_stock_name_map()
    name = name_map.get(stock_code, "")
    if name and not name.startswith("종목_"):
        return f"{name} ({stock_code})"
    return stock_code


@st.cache_data(ttl=300)
def _db_get_daily_prices(stock_code: str, start: str, end: str) -> pd.DataFrame:
    try:
        return _get_db().get_daily_prices_for_chart(stock_code, start, end)
    except Exception:
        return pd.DataFrame()


@st.cache_data(ttl=300)
def _db_get_latest_price(stock_code: str) -> dict:
    try:
        return _get_db().get_latest_price_info(stock_code)
    except Exception:
        return {}


@st.cache_data(ttl=300)
def _db_get_key_metrics(stock_code: str, year: str) -> dict:
    try:
        return _get_db().get_financial_metrics_as_dict_full(stock_code, year)
    except Exception:
        return {}


@st.cache_data(ttl=300)
def _db_get_financial_statements(stock_code: str, year: str, sj_div: str | None = None) -> pd.DataFrame:
    try:
        return _get_db().get_financial_statements_for_display(stock_code, year, sj_div)
    except Exception:
        return pd.DataFrame()


@st.cache_data(ttl=300)
def _db_get_financial_ranking(market: str | None) -> pd.DataFrame:
    try:
        return _get_db().get_all_latest_financial_metrics(market=market)
    except Exception:
        return pd.DataFrame()


@st.cache_data(ttl=300)
def _db_get_price_ranking(rank_type: str, market: str | None, top_n: int) -> pd.DataFrame:
    try:
        return _get_db().get_price_ranking_from_db(rank_type, market, top_n)
    except Exception:
        return pd.DataFrame()


@st.cache_data(ttl=300)
def _db_get_data_status() -> dict:
    try:
        return _get_db().get_data_status()
    except Exception:
        return {}


@st.cache_data(ttl=300)
def _db_get_screening_data(market: str | None) -> pd.DataFrame:
    try:
        return _get_db().get_screening_data(market=market)
    except Exception:
        return pd.DataFrame()


@st.cache_data(ttl=300)
def _db_get_stock_date_range(stock_code: str) -> tuple[str | None, str | None, int]:
    """해당 종목의 일봉 데이터 날짜 범위와 건수를 반환한다.

    Returns:
        (최초일, 최근일, 건수). 데이터 없으면 (None, None, 0).
    """
    try:
        from sqlalchemy import text as sa_text
        with _get_db().engine.connect() as conn:
            row = conn.execute(sa_text(
                "SELECT MIN(trade_date), MAX(trade_date), COUNT(*) "
                "FROM daily_prices WHERE stock_code = :code"
            ), {"code": stock_code}).fetchone()
            if row and row[2] > 0:
                return (row[0], row[1], row[2])
    except Exception:
        pass
    return (None, None, 0)


# ================================================================== #
#  해외주식 DB 캐싱 헬퍼
# ================================================================== #

# 국가 → 거래소 매핑 (사이드바 2레벨 선택용)
_COUNTRY_EXCHANGES: dict[str, list[tuple[str, str]]] = {
    "미국": [("전체", ""), ("NYSE", "NYS"), ("NASDAQ", "NAS"), ("AMEX", "AMS")],
    "일본": [("전체", ""), ("TSE", "TSE")],
    "중국": [("전체", ""), ("상해(SSE)", "SHS"), ("심천(SZSE)", "SZS")],
    "홍콩": [("전체", ""), ("HKEX", "HKS")],
    "브라질": [("전체", ""), ("B3", "B3")],
}

# 국가 → 국기 이모지
_COUNTRY_FLAG: dict[str, str] = {
    "한국": "", "미국": "US", "일본": "JP", "중국": "CN", "홍콩": "HK", "브라질": "BR",
}

# 거래소 → 통화 기호
_EXCHANGE_CURRENCY_SYMBOL: dict[str, str] = {
    "NYS": "$", "NAS": "$", "AMS": "$",
    "TSE": "¥", "TKS": "¥",
    "SHS": "¥", "SZS": "¥",
    "HKS": "HK$",
    "B3": "R$",
}


@st.cache_data(ttl=300)
def _db_get_overseas_stocks(
    exchange: str | None = None, country: str | None = None,
) -> pd.DataFrame:
    try:
        return _get_db().get_overseas_stocks(exchange, country)
    except Exception:
        return pd.DataFrame()


@st.cache_data(ttl=300)
def _db_get_overseas_daily_prices(
    stock_code: str, exchange: str, start: str | None = None, end: str | None = None,
) -> pd.DataFrame:
    try:
        return _get_db().get_overseas_daily_prices(stock_code, exchange, start, end)
    except Exception:
        return pd.DataFrame()


@st.cache_data(ttl=300)
def _db_get_overseas_financial_metrics(stock_code: str, exchange: str) -> pd.DataFrame:
    try:
        return _get_db().get_overseas_financial_metrics(stock_code, exchange)
    except Exception:
        return pd.DataFrame()


@st.cache_data(ttl=300)
def _db_get_overseas_financial_cached(stock_code: str, exchange: str) -> dict:
    try:
        return _get_db().get_overseas_financial_metrics_cached(stock_code, exchange)
    except Exception:
        return {}


@st.cache_data(ttl=300)
def _db_get_overseas_data_status() -> dict[str, dict]:
    try:
        return _get_db().get_overseas_data_status()
    except Exception:
        return {}


@st.cache_data(ttl=300)
def _db_get_overseas_screening_data(exchange: str | None, country: str | None) -> pd.DataFrame:
    try:
        return _get_db().get_overseas_screening_data(exchange=exchange, country=country)
    except Exception:
        return pd.DataFrame()


@st.cache_data(ttl=300)
def _db_get_overseas_financial_ranking(exchange: str | None, country: str | None) -> pd.DataFrame:
    try:
        return _get_db().get_overseas_financial_ranking(exchange=exchange, country=country)
    except Exception:
        return pd.DataFrame()


def _is_overseas() -> bool:
    """현재 선택이 해외주식인지 반환."""
    return st.session_state.get("overseas_country", "한국") != "한국"


def _get_current_exchange() -> str:
    """현재 선택된 해외 거래소코드를 반환."""
    return st.session_state.get("overseas_exchange") or ""


def _overseas_stock_label(code: str, exchange: str, name: str = "") -> str:
    """해외 종목 라벨 문자열."""
    sym = _EXCHANGE_CURRENCY_SYMBOL.get(exchange, "")
    if name:
        return f"{name} ({code}) [{exchange}]"
    return f"{code} [{exchange}]"


# ================================================================== #
#  해외주식 API 호출 함수
# ================================================================== #

def _api_fetch_overseas_price(stock_code: str, exchange: str) -> dict:
    """해외 종목 통합 데이터 조회 (KIS 시세 + yfinance 재무)."""
    from src.processors.overseas_merger import OverseasDataMerger
    merger = OverseasDataMerger()
    result = merger.get_full_overseas_stock(stock_code, exchange)
    # DB에 종목 마스터 + 재무지표 저장
    if result:
        db = _get_db()
        from src.utils.ticker_mapper import TickerMapper
        mapper = TickerMapper()
        yf_ticker = mapper.kis_to_yfinance(stock_code, exchange)
        db.save_overseas_stock({
            "stock_code": stock_code,
            "exchange": exchange,
            "stock_name": result.get("종목명", ""),
            "yfinance_ticker": yf_ticker,
            "country": mapper.get_country(exchange),
            "currency": result.get("통화", mapper.get_currency(exchange)),
        })
        # 재무지표 저장
        from datetime import datetime as _dt
        db.save_overseas_financial_metrics(stock_code, exchange, {
            "fiscal_year": str(_dt.now().year),
            "PER": result.get("PER"),
            "PBR": result.get("PBR"),
            "EPS": result.get("EPS"),
            "BPS": result.get("BPS"),
            "ROE": result.get("ROE"),
            "ROA": result.get("ROA"),
            "영업이익률": result.get("영업이익률"),
            "부채비율": result.get("부채비율"),
            "시가총액": result.get("시가총액"),
            "배당수익률": result.get("배당수익률"),
            "데이터소스": result.get("데이터소스", "yfinance"),
        })
    return result


def _api_fetch_overseas_history(stock_code: str, exchange: str, count: int = 100) -> pd.DataFrame:
    """해외 일봉 차트 데이터 조회 + DB 저장."""
    from src.utils.ticker_mapper import TickerMapper
    mapper = TickerMapper()
    if mapper.is_brazil_exchange(exchange):
        # 브라질은 yfinance로 일봉 조회
        import yfinance as yf_lib
        yf_ticker = mapper.kis_to_yfinance(stock_code, exchange)
        tk = yf_lib.Ticker(yf_ticker)
        hist = tk.history(period="6mo")
        if hist.empty:
            return pd.DataFrame()
        df = pd.DataFrame({
            "날짜": hist.index,
            "시가": hist["Open"].values,
            "고가": hist["High"].values,
            "저가": hist["Low"].values,
            "종가": hist["Close"].values,
            "거래량": hist["Volume"].values,
        })
    else:
        from src.collectors.kis_overseas import KISOverseasCollector
        collector = KISOverseasCollector()
        df = collector.get_overseas_price_history(stock_code, exchange, count=count)
    if not df.empty:
        _get_db().save_overseas_daily_prices(stock_code, exchange, df)
    return df


def _api_fetch_overseas_yf_financials(ticker: str) -> dict:
    """yfinance에서 재무지표를 조회한다."""
    from src.collectors.yf_financial import YFinanceCollector
    return YFinanceCollector().get_stock_info(ticker)


def _api_fetch_overseas_yf_statements(ticker: str) -> dict:
    """yfinance에서 재무제표 3종을 조회한다."""
    from src.collectors.yf_financial import YFinanceCollector
    return YFinanceCollector().get_financial_statements(ticker)


# ================================================================== #
#  KIS API 호출 가드 — 토큰 실패 시 연결 상태를 갱신하고 예외 래핑
# ================================================================== #

class KISUnavailableError(Exception):
    """KIS API를 사용할 수 없을 때 발생하는 예외."""


def _kis_api_call(func, *args, **kwargs):
    """KIS API 호출을 감싸서 토큰 실패를 통합 처리한다.

    - KIS 미연결 상태이면 즉시 KISUnavailableError 발생
    - 호출 중 토큰 관련 에러 발생 시 kis_connected 상태를 False로 갱신
    """
    if not _is_kis_available():
        raise KISUnavailableError(
            "KIS 연결 실패 — DB 저장 데이터만 표시 중. 사이드바에서 재연결을 시도해주세요."
        )
    try:
        return func(*args, **kwargs)
    except Exception as e:
        err_msg = str(e).lower()
        # 토큰/인증 관련 에러이면 KIS 상태를 실패로 갱신
        if any(kw in err_msg for kw in ("token", "토큰", "unauthorized", "401", "접근")):
            st.session_state["kis_connected"] = False
            st.session_state["kis_error_msg"] = str(e)
        raise


# ================================================================== #
#  API 호출 함수 (버튼 콜백에서만 사용)
# ================================================================== #

def _api_fetch_current_price(stock_code: str) -> dict:
    from src.collectors.kis_price import KISPriceCollector
    return _kis_api_call(KISPriceCollector().get_current_price, stock_code)


def _api_fetch_price_history(stock_code: str, start: str, end: str) -> pd.DataFrame:
    from src.collectors.kis_price import KISPriceCollector
    df = _kis_api_call(KISPriceCollector().get_price_history, stock_code, start, end, period="D")
    if not df.empty:
        _get_db().save_daily_prices(stock_code, df)
    return df


def _api_fetch_key_metrics(stock_code: str, year: str) -> dict:
    from src.collectors.dart_financial import DARTFinancialCollector
    metrics = DARTFinancialCollector().get_key_metrics(stock_code, year)
    if metrics and metrics.get("매출액") is not None:
        _get_db().save_financial_metrics(stock_code, metrics)
    return metrics


def _api_fetch_financial_statement(stock_code: str, year: str, sj_div: str | None = None) -> pd.DataFrame:
    from src.collectors.dart_financial import DARTFinancialCollector
    df = DARTFinancialCollector().get_financial_statement(stock_code, year, sj_div=sj_div)
    if not df.empty:
        _get_db().save_financial_statements(stock_code, df)
    return df


def _api_fetch_statements_with_fallback(stock_code: str, year: str) -> pd.DataFrame:
    """폴백 체인으로 재무제표 상세를 수집하고 DB에 저장한다."""
    from src.collectors.dart_financial import DARTFinancialCollector
    return DARTFinancialCollector().get_financial_statement_with_fallback(
        stock_code, year, save_to_db=True,
    )


def _api_fetch_ranking(rank_type: str, market: str, top_n: int) -> pd.DataFrame:
    from src.collectors.kis_search import KISSearchCollector

    def _do_ranking():
        search = KISSearchCollector()
        if rank_type == "시가총액":
            return search.get_market_cap_ranking(market=market, top_n=top_n)
        elif rank_type == "거래량":
            return search.get_volume_ranking(market=market, top_n=top_n)
        elif rank_type == "상승률":
            return search.get_fluctuation_ranking(market=market, direction="up", top_n=top_n)
        elif rank_type == "하락률":
            return search.get_fluctuation_ranking(market=market, direction="down", top_n=top_n)
        return pd.DataFrame()

    return _kis_api_call(_do_ranking)


# ================================================================== #
#  콜백 함수 (on_click 에서 session_state 업데이트)
# ================================================================== #

def _cb_tab1_refresh():
    """탭1: 최신 데이터 가져오기 클릭 콜백."""
    st.session_state["tab1_fetching"] = True


def _cb_tab2_refresh():
    """탭2: 재무지표 업데이트 클릭 콜백."""
    st.session_state["tab2_fetching"] = True


def _cb_tab2_stmt_fetch():
    """탭2: 재무제표 상세 가져오기 클릭 콜백."""
    st.session_state["tab2_stmt_fetching"] = True


def _cb_tab3_price_refresh():
    """탭3: 순위 새로고침 클릭 콜백."""
    st.session_state["tab3_price_api_result"] = "pending"


def _cb_tab3_bulk_update():
    """탭3: 전체 종목 재무지표 업데이트 클릭 콜백."""
    st.session_state["tab3_bulk_running"] = True


def _cb_tab4_preset_run():
    """탭4: 프리셋 필터링 실행 콜백."""
    st.session_state["tab4_preset_result"] = "pending"


def _cb_tab4_custom_run():
    """탭4: 커스텀 필터링 실행 콜백."""
    st.session_state["tab4_custom_result"] = "pending"


def _cb_overseas_refresh():
    """해외주식 시세 새로고침 콜백."""
    st.session_state["overseas_fetching"] = True


def _cb_overseas_fin_refresh():
    """해외주식 재무지표 새로고침 콜백."""
    st.session_state["overseas_fin_fetching"] = True


def _cb_overseas_bulk_update():
    """해외 전체 종목 재무지표 업데이트 콜백."""
    st.session_state["overseas_bulk_running"] = True


def _cb_sidebar_refresh():
    """사이드바: 전체 새로고침 콜백."""
    st.cache_data.clear()
    # session_state 초기화 (위젯 키는 건드리지 않음)
    for key in _DEFAULTS:
        st.session_state[key] = _DEFAULTS[key]
    # KIS 연결 상태도 재확인하도록 초기화
    st.session_state["kis_connected"] = None
    st.session_state["kis_error_msg"] = ""


# ================================================================== #
#  찜목록 헬퍼 함수
# ================================================================== #

def _wl_get_groups() -> list[dict]:
    """찜목록 그룹 목록을 반환한다."""
    return _get_db().get_watchlist_groups()


def _wl_get_current_price(stock_code: str) -> float | None:
    """DB에서 종목의 최신 종가를 가져온다."""
    info = _db_get_latest_price(stock_code)
    if info and info.get("현재가"):
        return float(info["현재가"])
    return None


def _wl_add_stock(group_id: int, stock_code: str, memo: str = "") -> bool:
    """종목을 찜목록에 추가한다. 현재가도 함께 저장."""
    price = _wl_get_current_price(stock_code)
    return _get_db().add_watchlist_item(group_id, stock_code, memo=memo, added_price=price)


def _wl_render_add_form(stock_code: str, key_prefix: str) -> None:
    """찜하기 폼을 렌더링한다. (다른 탭에서 공용으로 사용)"""
    db = _get_db()
    groups = _wl_get_groups()
    if not groups:
        st.warning("찜목록 그룹이 없습니다. 찜목록 탭에서 그룹을 먼저 만들어주세요.")
        return

    # 이미 찜한 그룹 정보
    existing = db.get_stock_watchlist_info(stock_code)
    existing_gids = {e["group_id"] for e in existing}

    if existing:
        existing_names = ", ".join(e["group_name"] for e in existing)
        st.caption(f"현재 찜한 그룹: {existing_names}")

    col_g, col_m, col_btn = st.columns([2, 3, 1])

    group_options = {g["group_name"]: g["id"] for g in groups}
    with col_g:
        sel_group = st.selectbox(
            "그룹", list(group_options.keys()),
            key=f"{key_prefix}_wl_group_{stock_code}",
        )
    with col_m:
        memo = st.text_input(
            "메모 (선택)",
            key=f"{key_prefix}_wl_memo_{stock_code}",
            placeholder="예: PBR 낮고 배당 안정적",
        )
    with col_btn:
        sel_gid = group_options[sel_group]
        is_already = sel_gid in existing_gids
        btn_label = "찜 해제" if is_already else "찜하기"

        if st.button(btn_label, key=f"{key_prefix}_wl_btn_{stock_code}"):
            if is_already:
                db.remove_watchlist_item(sel_gid, stock_code)
                st.success(f"'{sel_group}'에서 제거했습니다.")
            else:
                dated_memo = f"[{datetime.now().strftime('%Y-%m-%d')}] {memo}" if memo else ""
                ok = _wl_add_stock(sel_gid, stock_code, dated_memo)
                if ok:
                    st.success(f"'{sel_group}'에 추가했습니다.")
                else:
                    st.warning("이미 해당 그룹에 추가된 종목입니다.")
            st.rerun()


def _wl_render_bulk_add(stock_codes: list[str], key_prefix: str) -> None:
    """여러 종목을 한꺼번에 찜목록에 추가하는 UI를 렌더링한다."""
    db = _get_db()
    groups = _wl_get_groups()
    if not groups:
        return

    group_options = {g["group_name"]: g["id"] for g in groups}
    col_g, col_btn = st.columns([3, 1])
    with col_g:
        sel_group = st.selectbox(
            "선택 종목을 추가할 그룹",
            list(group_options.keys()),
            key=f"{key_prefix}_bulk_group",
        )
    with col_btn:
        if st.button("선택 종목 일괄 찜하기", key=f"{key_prefix}_bulk_btn"):
            gid = group_options[sel_group]
            added = 0
            for code in stock_codes:
                price = _wl_get_current_price(code)
                if db.add_watchlist_item(gid, code, added_price=price):
                    added += 1
            st.success(f"'{sel_group}'에 {added}건 추가 (이미 있는 종목 제외)")
            st.rerun()


# ================================================================== #
#  전체 종목 재무지표 업데이트 (장기 실행)
# ================================================================== #

def _run_bulk_financial_update() -> None:
    """전체 종목 재무지표를 KIS + DART에서 수집하여 DB에 저장한다.

    1단계: KIS 시세 지표 수집 (PER, PBR, EPS, BPS, 시가총액, 배당수익률)
    2단계: DART 재무비율 수집 (ROE, ROA, 영업이익률, 부채비율, 순이익률)
    """
    from src.collectors.dart_financial import DARTFinancialCollector
    from src.collectors.kis_price import KISPriceCollector
    from src.collectors.kis_search import KISSearchCollector

    dart = DARTFinancialCollector()
    db = _get_db()

    current_month = datetime.now().month
    year = str(datetime.now().year - 2 if current_month <= 5 else datetime.now().year - 1)

    # ── 종목 목록 수집 ── #
    status_area = st.empty()
    kis_stock_codes: set[str] = set()
    kis_price = None

    if _is_kis_available():
        status_area.info("KIS에서 종목 목록을 수집하고 있습니다... (API 호출)")
        try:
            search = KISSearchCollector()
            stock_df = search.get_stock_list(market="ALL")
            if not stock_df.empty:
                db.save_stock_info(stock_df)
                kis_stock_codes = set(stock_df["종목코드"].tolist())
                status_area.info(f"KIS 종목 목록: {len(kis_stock_codes)}개 (KOSPI+KOSDAQ)")
            kis_price = KISPriceCollector()
        except Exception as e:
            status_area.warning(f"KIS 종목 목록 조회 실패 (DB 기존 목록 사용): {e}")
    else:
        status_area.warning(
            "KIS 연결 실패 — DB 기존 종목 목록을 사용합니다. "
            "KIS 시세 지표(1단계)는 건너뜁니다."
        )

    db_stock_codes = db.get_all_stock_codes()
    target_stocks = kis_stock_codes | db_stock_codes

    if not target_stocks:
        st.error("종목 목록이 비어 있습니다. DB가 비어 있고 KIS 연결도 실패했습니다.")
        return

    target_list = sorted(target_stocks)

    # ================================================================ #
    #  1단계: KIS 시세 지표 수집 (PER, PBR, EPS, BPS, 배당수익률)
    # ================================================================ #
    st.subheader("1단계: KIS 시세 지표 수집")

    if kis_price is None:
        st.warning(
            "KIS 연결 실패 — 1단계(시세 지표 수집)를 건너뜁니다. "
            "사이드바에서 [KIS 재연결 시도] 후 다시 실행해주세요."
        )
        kis_success = kis_skip = kis_fail = 0
    else:
        st.caption(f"대상: {len(target_list)}개 종목 | PER, PBR, EPS, BPS, 배당수익률")

        kis_progress = st.progress(0, text="KIS 시세지표 수집 준비 중...")
        kis_counter = st.empty()
        kis_success = 0
        kis_skip = 0
        kis_fail = 0

        for i, code in enumerate(target_list):
            try:
                metrics = kis_price.get_price_metrics(code)
                if metrics:
                    saved = db.update_kis_metrics(code, year, metrics)
                    if saved:
                        kis_success += 1
                    else:
                        kis_skip += 1
                else:
                    kis_skip += 1
            except Exception:
                kis_fail += 1

            pct = (i + 1) / len(target_list)
            kis_progress.progress(pct, text=f"1단계 KIS: {i + 1}/{len(target_list)}")
            kis_counter.caption(
                f"성공: {kis_success} | 건너뜀: {kis_skip} | 실패: {kis_fail} | 현재: {code}"
            )

        kis_progress.progress(1.0, text="1단계 완료!")
        kis_counter.empty()
        st.success(
            f"1단계 KIS 시세지표 완료: "
            f"**{kis_success}건 저장**, {kis_skip}건 건너뜀, {kis_fail}건 실패"
        )

    # ================================================================ #
    #  2단계: DART 재무비율 수집 (ROE, ROA, 부채비율, 영업이익률)
    # ================================================================ #
    st.subheader("2단계: DART 재무비율 수집")

    status_area.info("DART 기업 코드를 확인하고 있습니다...")
    try:
        corp_map = dart.get_corp_code_map()
    except Exception as e:
        st.error(f"DART 기업 고유번호 조회 실패: {e}")
        return

    all_codes = [c for c in corp_map if c in target_stocks]
    excluded_count = len(corp_map) - len(all_codes)

    existing_codes = db.get_stocks_with_metrics(year)
    # DART 미수집 대상: 기존에 DART 지표(ROE 등)가 없는 종목만
    # (KIS 1단계에서 PER/PBR만 저장한 종목은 ROE가 NULL이므로 DART 대상)
    missing = [c for c in all_codes if c not in existing_codes]

    st.caption(
        f"DART 전체: {len(corp_map)}개 | "
        f"상장 종목: {len(all_codes)}개 | "
        f"비상장 제외: {excluded_count}개 | "
        f"기 수집: {len(existing_codes)}개 | "
        f"미수집 대상: {len(missing)}개"
    )

    if not missing:
        st.success(f"모든 상장 종목({len(all_codes)}개)의 {year}년 DART 재무비율이 이미 DB에 있습니다.")
        status_area.empty()
        return

    status_area.info(f"{len(missing)}개 종목의 {year}년 DART 재무비율을 수집합니다... (보고서 폴백 체인 적용)")

    progress = st.progress(0, text="DART 재무비율 수집 준비 중...")
    counter = st.empty()
    total = len(missing)
    success = 0
    fail_stats = {"no_data": 0, "api_error": 0, "corp_code": 0, "network": 0, "other": 0}

    for i, code in enumerate(missing):
        try:
            result = dart.get_key_metrics_with_fallback(code, year, save_to_db=True)
            if result.get("_error"):
                error_type = result["_error"]
                if error_type == "no_data" or "013" in error_type:
                    fail_stats["no_data"] += 1
                else:
                    fail_stats["api_error"] += 1
            else:
                success += 1
        except KeyError:
            fail_stats["corp_code"] += 1
        except (ConnectionError, TimeoutError, OSError):
            fail_stats["network"] += 1
        except Exception:
            fail_stats["other"] += 1

        pct = (i + 1) / total
        failed_total = sum(fail_stats.values())
        progress.progress(pct, text=f"2단계 DART: {i + 1}/{total}")
        counter.caption(f"성공: {success} | 실패: {failed_total} | 현재 종목: {code}")

    progress.progress(1.0, text="2단계 완료!")
    status_area.empty()
    counter.empty()

    failed_total = sum(fail_stats.values())
    st.success(
        f"전체 업데이트 완료!\n\n"
        f"- 1단계 KIS 시세지표: **{kis_success}건** 저장\n"
        f"- 2단계 DART 재무비율: **{success}건** 성공, {failed_total}건 실패 (대상 {total}개)"
    )

    if failed_total > 0:
        with st.expander(f"DART 실패 원인별 통계 ({failed_total}건)", expanded=True):
            if fail_stats["no_data"]:
                st.caption(f"DART 데이터 없음 (사업보고서 미공시): {fail_stats['no_data']}건")
            if fail_stats["api_error"]:
                st.caption(f"API 에러: {fail_stats['api_error']}건")
            if fail_stats["corp_code"]:
                st.caption(f"corp_code 매핑 실패: {fail_stats['corp_code']}건")
            if fail_stats["network"]:
                st.caption(f"네트워크 에러: {fail_stats['network']}건")
            if fail_stats["other"]:
                st.caption(f"기타: {fail_stats['other']}건")
            if fail_stats["no_data"] > 0:
                st.info(
                    "DART 데이터 없음 종목은 사업보고서를 아직 공시하지 않았거나 "
                    "해당 기간의 재무제표가 존재하지 않는 종목입니다."
                )


# ================================================================== #
#  사이드바
# ================================================================== #

st.sidebar.title("Stock Data Collector")

# ---- 국가/시장 선택 (2레벨) ---- #
_country_options = ["한국", "미국", "일본", "중국", "홍콩", "브라질"]
selected_country = st.sidebar.radio(
    "국가/시장",
    _country_options,
    horizontal=True,
    key="sidebar_country_radio",
)
st.session_state["overseas_country"] = selected_country

# 국가 변경 감지 → 해외 종목 선택 리셋
if st.session_state.get("_prev_overseas_country") != selected_country:
    st.session_state["_prev_overseas_country"] = selected_country
    for _reset_key in ("overseas_stock_code", "sidebar_ov_stock_text", "sidebar_ov_stock_select"):
        st.session_state.pop(_reset_key, None)

_is_overseas_mode = selected_country != "한국"

# 해외: 거래소 선택
if _is_overseas_mode:
    _exchanges = _COUNTRY_EXCHANGES.get(selected_country, [])
    _exch_labels = [e[0] for e in _exchanges]
    _exch_codes = [e[1] for e in _exchanges]
    _sel_exch_label = st.sidebar.selectbox(
        "거래소", _exch_labels, key="sidebar_overseas_exchange",
    )
    _sel_exch_code = _exch_codes[_exch_labels.index(_sel_exch_label)]
    st.session_state["overseas_exchange"] = _sel_exch_code

# 종목 검색: 드롭다운 + 직접 입력 두 가지 방법 제공
stocks_df = _db_get_stock_list()
_name_map = _db_get_stock_name_map()
# 역방향 매핑: 종목명→종목코드 (직접 입력 시 이름으로 검색용)
_name_to_code: dict[str, str] = {v: k for k, v in _name_map.items() if v and not v.startswith("종목_")}

# 종목 옵션 리스트 생성 (종목명 (코드) 형태, 이름순 정렬)
_select_options: list[str] = []
_select_to_code: dict[str, str] = {}
if not stocks_df.empty:
    _stock_pairs = []
    for _, row in stocks_df.iterrows():
        code = row["stock_code"]
        name = row["stock_name"]
        if name and not str(name).startswith("종목_"):
            label = f"{name} ({code})"
            _stock_pairs.append((name, label, code))
        else:
            _stock_pairs.append((code, code, code))
    # 종목명 기준 가나다순 정렬
    _stock_pairs.sort(key=lambda x: x[0])
    for _, label, code in _stock_pairs:
        _select_options.append(label)
        _select_to_code[label] = code

# ---- 해외: 종목코드 선택/입력 ---- #
if _is_overseas_mode:
    _ov_exch = _get_current_exchange()  # "" when "전체"
    _ov_country_code = _COUNTRY_FLAG.get(selected_country, "")

    # DB에 저장된 해외 종목 목록 (국가 + 거래소 필터)
    _ov_stocks_df = _db_get_overseas_stocks(
        exchange=_ov_exch or None,
        country=_ov_country_code or None,
    )
    _ov_existing: dict[str, str] = {}
    _ov_code_to_exchange: dict[str, str] = {}
    if not _ov_stocks_df.empty:
        for _, row in _ov_stocks_df.iterrows():
            _ov_existing[row["stock_code"]] = row.get("stock_name", "")
            _ov_code_to_exchange[row["stock_code"]] = row.get("exchange", "")

    # 드롭다운에서 종목 선택 시 text_input을 동기화하기 위해
    # selectbox on_change 콜백으로 session_state를 직접 업데이트
    if _ov_existing:
        _ov_options = [f"{n} ({c})" if n else c for c, n in _ov_existing.items()]
        _ov_options.sort()
        _ov_code_map = {}
        for c, n in _ov_existing.items():
            label = f"{n} ({c})" if n else c
            _ov_code_map[label] = c

        def _cb_ov_stock_select_changed():
            """해외 종목 드롭다운 변경 시 text_input 동기화."""
            sel = st.session_state.get("sidebar_ov_stock_select", "직접 입력")
            if sel != "직접 입력":
                resolved_code = _ov_code_map.get(sel, "")
                if resolved_code:
                    st.session_state["sidebar_ov_stock_text"] = resolved_code
                    st.session_state["overseas_stock_code"] = resolved_code
                    # 거래소 자동 설정
                    if resolved_code in _ov_code_to_exchange:
                        st.session_state["overseas_exchange"] = _ov_code_to_exchange[resolved_code]

        _ov_sel = st.sidebar.selectbox(
            "저장된 종목 선택", ["직접 입력"] + _ov_options,
            key="sidebar_ov_stock_select",
            on_change=_cb_ov_stock_select_changed,
        )
    else:
        _ov_sel = "직접 입력"

    _ov_input = st.sidebar.text_input(
        "종목코드 입력 (예: AAPL, 7203, 0700)",
        placeholder="종목코드를 입력하세요",
        key="sidebar_ov_stock_text",
    ).strip()

    stock_code = _ov_input if _ov_input else ""
    st.session_state["overseas_stock_code"] = stock_code
    _current_stock_name = _ov_existing.get(stock_code, stock_code)

    # 선택된 종목의 실제 거래소코드를 자동 설정
    if stock_code and stock_code in _ov_code_to_exchange:
        _resolved_exch = _ov_code_to_exchange[stock_code]
        st.session_state["overseas_exchange"] = _resolved_exch
        _ov_exch = _resolved_exch
    elif stock_code and not _ov_exch:
        # DB에 없는 종목을 직접 입력한 경우, 국가별 기본 거래소 설정
        _default_exchanges = {"미국": "NAS", "일본": "TSE", "중국": "SHS", "홍콩": "HKS", "브라질": "B3"}
        _fallback_exch = _default_exchanges.get(selected_country, "")
        if _fallback_exch:
            st.session_state["overseas_exchange"] = _fallback_exch
            _ov_exch = _fallback_exch

    logger.debug("사이드바(해외) 국가=%s 종목=%s 거래소=%s 종목명=%s", selected_country, stock_code, _ov_exch, _current_stock_name)

# ---- 국내: 기존 드롭다운 + 직접 입력 ---- #
else:
    # 최근 조회 종목 표시 (세로 버튼 배치)
    _recent_codes = st.session_state.get("recent_stocks", [])
    if _recent_codes:
        st.sidebar.caption("최근 조회 종목:")
        for rc in _recent_codes[:5]:
            rname = _name_map.get(rc, rc)
            st.sidebar.button(
                f"{rname} ({rc})",
                key=f"recent_{rc}",
                on_click=lambda c=rc: st.session_state.update({"_selected_stock_code": c}),
                use_container_width=True,
            )

    # ── 종목 선택 (드롭다운) ──
    _pre_selected = st.session_state.get("_selected_stock_code", None)
    if _pre_selected:
        _pre_label = _stock_label(_pre_selected)
        _default_idx = _select_options.index(_pre_label) if _pre_label in _select_options else 0
    else:
        _default_label = "삼성전자 (005930)"
        _default_idx = _select_options.index(_default_label) if _default_label in _select_options else 0

    stock_input = st.sidebar.selectbox(
        "종목 선택",
        _select_options if _select_options else ["005930"],
        index=_default_idx,
        key="sidebar_stock_select",
    )
    stock_code = _select_to_code.get(stock_input, "005930")

    # 선택된 종목코드 저장 & 최근 조회 목록 업데이트
    st.session_state["_selected_stock_code"] = stock_code
    _recent = st.session_state.get("recent_stocks", [])
    if stock_code in _recent:
        _recent.remove(stock_code)
    _recent.insert(0, stock_code)
    st.session_state["recent_stocks"] = _recent[:5]
    _current_stock_name = _name_map.get(stock_code, stock_code)

    logger.debug("사이드바(국내) 종목=%s 종목명=%s", stock_code, _current_stock_name)

# 기간 선택
col1, col2 = st.sidebar.columns(2)
with col1:
    start_date = st.date_input("시작일", value=datetime.now() - timedelta(days=90), key="sidebar_start")
with col2:
    end_date = st.date_input("종료일", value=datetime.now(), key="sidebar_end")

# 시장 선택 (국내 전용)
if not _is_overseas_mode:
    market = st.sidebar.selectbox("시장", ["전체", "KOSPI", "KOSDAQ"], key="sidebar_market")
else:
    market = "전체"

st.sidebar.markdown("---")

# ---- 데이터 현황 (컴팩트) ---- #
data_status = _db_get_data_status()
_ov_status = _db_get_overseas_data_status()

_status_rows: list[str] = []

# 국내
_kr_total = data_status.get("total_stocks", 0) if data_status else 0
_kr_price = data_status.get("total_price_stocks", 0) if data_status else 0
_kr_fin = data_status.get("total_financial_stocks", 0) if data_status else 0
_kr_date = ""
if data_status:
    _lp = data_status.get("last_price_update")
    if _lp:
        _kr_date = str(_lp)[5:10] if len(str(_lp)) >= 10 else str(_lp)
if _kr_total > 0:
    _kr_detail = f"{_kr_total:,}"
    if _kr_fin:
        _kr_detail += f" (재무{_kr_fin})"
    if _kr_date:
        _kr_detail += f" {_kr_date}"
    _status_rows.append(f"**KR** {_kr_detail}")
else:
    _status_rows.append("**KR** -")

# 해외 국가별
for _cc in ("US", "JP", "CN", "HK", "BR"):
    _info = _ov_status.get(_cc, {})
    _s_cnt = _info.get("stocks", 0)
    _f_cnt = _info.get("financial", 0)
    _f_dt = _info.get("last_fin_date")
    if _s_cnt > 0:
        _detail = f"{_s_cnt:,}"
        if _f_cnt:
            _detail += f" (재무{_f_cnt})"
        if _f_dt:
            _detail += f" {_f_dt}"
        _status_rows.append(f"**{_cc}** {_detail}")
    else:
        _status_rows.append(f"**{_cc}** -")

with st.sidebar.expander("데이터 현황", expanded=True):
    st.markdown(
        "<br>".join(
            f"<span style='font-size:0.82em;'>{r}</span>"
            for r in _status_rows
        ),
        unsafe_allow_html=True,
    )

_has_any_data = (
    (data_status and data_status.get("total_stocks", 0) > 0)
    or any(_ov_status.get(c, {}).get("stocks", 0) > 0 for c in ("US", "JP", "CN", "HK", "BR"))
)
if not _has_any_data:
    st.sidebar.warning("DB가 비어 있습니다.")

# ---- KIS 연결 상태 표시 ---- #
_init_kis_status()

if _is_kis_available():
    st.sidebar.success("KIS API: 연결됨", icon=None)
else:
    _kis_err = st.session_state.get("kis_error_msg", "")
    if st.session_state.get("kis_connected") is None:
        st.sidebar.info("KIS 서버 응답 지연 — 자동 재시도 중...")
    else:
        st.sidebar.error(
            f"KIS 연결 실패 — DB 저장 데이터만 표시 중.\n\n"
            f"{_kis_err[:100] if _kis_err else '알 수 없는 오류'}"
        )
    st.sidebar.button(
        "KIS 재연결 시도",
        on_click=_retry_kis_connection,
        key="sidebar_kis_retry_btn",
    )

st.sidebar.markdown("---")

# 전체 새로고침
st.sidebar.button(
    "전체 데이터 새로고침",
    help="캐시를 지우고 DB에서 다시 불러옵니다",
    on_click=_cb_sidebar_refresh,
    key="sidebar_refresh_btn",
)

st.sidebar.markdown("---")
if _is_overseas_mode:
    _ov_exch_display = _get_current_exchange() or "전체"
    _ov_name = _current_stock_name if _current_stock_name != stock_code else ""
    _ov_label = f"{_ov_name} ({stock_code})" if _ov_name else stock_code
    st.sidebar.info(f"선택: **{_ov_label}** [{_ov_exch_display}]")
else:
    st.sidebar.info(f"선택 종목: **{_stock_label(stock_code)}**")


# ================================================================== #
#  탭 구성
# ================================================================== #

tab1, tab2, tab3, tab4, tab5 = st.tabs(["📈 종목 시세", "📊 재무제표", "🏆 종목 순위", "🔍 스크리닝", "⭐ 찜목록"])

# ================================================================== #
#  탭 1: 종목 시세 (DB 우선)
# ================================================================== #

with tab1:
    # ================================================================ #
    #  해외주식 시세
    # ================================================================ #
    if _is_overseas_mode:
        _ov_exch = _get_current_exchange()
        _ov_label = _overseas_stock_label(stock_code, _ov_exch, _current_stock_name)
        st.header(f"종목 시세 — {_ov_label}")

        logger.debug("탭1(해외) stock_code=%s exchange=%s", stock_code, _ov_exch)

        if not stock_code:
            st.info("사이드바에서 종목코드를 입력하세요.")
        else:
            _cur_sym = _EXCHANGE_CURRENCY_SYMBOL.get(_ov_exch, "")

            # DB 캐시된 재무지표 (현재가 포함 가능)
            _ov_cached = _db_get_overseas_financial_cached(stock_code, _ov_exch)

            # API 조회 결과 (session_state)
            _ov_price = st.session_state.get("overseas_price_result")

            # 표시할 데이터 결정
            _display_data = _ov_price if _ov_price and _ov_price.get("종목코드") == stock_code else None

            logger.debug("탭1(해외) cached=%s api_price=%s", bool(_ov_cached), bool(_display_data))

            if _display_data:
                _src = _display_data.get("데이터소스", "")
                _delay = _display_data.get("시세지연", "")
                st.caption(f"데이터소스: {_src} | {_delay}")

                m1, m2, m3, m4 = st.columns(4)
                _cur = _display_data.get("현재가")
                _chg = _display_data.get("전일대비")
                _rate = _display_data.get("등락률")
                _vol = _display_data.get("거래량")
                _currency = _display_data.get("통화", "")

                m1.metric("현재가", f"{_cur_sym}{_cur:,.2f}" if _cur else "-",
                          delta=f"{_rate}%" if _rate else None)
                m2.metric("전일대비", f"{_cur_sym}{_chg:,.2f}" if _chg else "-")
                m3.metric("거래량", f"{_vol:,.0f}" if _vol else "-")
                m4.metric("통화", _currency)

                # 추가 재무지표 표시
                _per = _display_data.get("PER")
                _pbr = _display_data.get("PBR")
                _roe = _display_data.get("ROE")
                _mcap = _display_data.get("시가총액")
                if any(v is not None for v in [_per, _pbr, _roe, _mcap]):
                    f1, f2, f3, f4 = st.columns(4)
                    f1.metric("PER", f"{_per:.2f}" if _per else "-")
                    f2.metric("PBR", f"{_pbr:.2f}" if _pbr else "-")
                    f3.metric("ROE", f"{_roe:.1f}%" if _roe else "-")
                    f4.metric("시가총액", f"{_mcap:,.0f}" if _mcap else "-")
            elif _ov_cached:
                st.caption("DB 캐시 데이터 (오늘 조회분)")
                f1, f2, f3, f4 = st.columns(4)
                f1.metric("PER", f"{_ov_cached.get('PER'):.2f}" if _ov_cached.get("PER") else "-")
                f2.metric("PBR", f"{_ov_cached.get('PBR'):.2f}" if _ov_cached.get("PBR") else "-")
                f3.metric("ROE", f"{_ov_cached.get('ROE'):.1f}%" if _ov_cached.get("ROE") else "-")
                f4.metric("EPS", f"{_ov_cached.get('EPS')}" if _ov_cached.get("EPS") else "-")
            else:
                st.info("데이터가 없습니다. 아래 버튼을 눌러 시세를 조회하세요.")

            # 찜하기
            with st.expander("찜하기"):
                _wl_render_add_form(stock_code, "tab1_ov")

            # API 새로고침 버튼
            st.button(
                "해외 시세 조회 (KIS + yfinance)",
                key="tab1_ov_refresh_btn",
                help="KIS 시세 + yfinance 재무지표를 조회합니다",
                on_click=_cb_overseas_refresh,
            )

            if st.session_state["overseas_fetching"]:
                st.session_state["overseas_fetching"] = False
                with st.spinner(f"{stock_code}({_ov_exch}) 해외 시세 조회 중..."):
                    try:
                        result = _api_fetch_overseas_price(stock_code, _ov_exch)
                        if result:
                            st.session_state["overseas_price_result"] = result
                            _db_get_overseas_financial_cached.clear()
                            _db_get_overseas_stocks.clear()
                            st.success("해외 시세 조회 완료!")
                            st.rerun()
                    except Exception as e:
                        st.error(f"해외 시세 조회 실패: {e}")

                # 일봉 데이터도 함께 수집
                with st.spinner("해외 일봉 차트 데이터 수집 중..."):
                    try:
                        _api_fetch_overseas_history(stock_code, _ov_exch)
                        _db_get_overseas_daily_prices.clear()
                        st.success("일봉 데이터 DB 저장 완료!")
                    except Exception as e:
                        st.warning(f"일봉 데이터 수집 실패: {e}")

            # 해외 캔들차트 (DB)
            _ov_df = _db_get_overseas_daily_prices(stock_code, _ov_exch)
            if not _ov_df.empty:
                import plotly.graph_objects as go
                from plotly.subplots import make_subplots

                _ov_chart_df = _ov_df.copy()
                _ov_chart_df["trade_date"] = pd.to_datetime(_ov_chart_df["trade_date"])
                _ov_chart_df = _ov_chart_df.sort_values("trade_date")

                fig = make_subplots(
                    rows=2, cols=1, shared_xaxes=True,
                    vertical_spacing=0.03, row_heights=[0.7, 0.3],
                )
                fig.add_trace(
                    go.Candlestick(
                        x=_ov_chart_df["trade_date"],
                        open=_ov_chart_df["open_price"], high=_ov_chart_df["high_price"],
                        low=_ov_chart_df["low_price"], close=_ov_chart_df["close_price"],
                        name="OHLC",
                        increasing_line_color="red", decreasing_line_color="blue",
                    ),
                    row=1, col=1,
                )
                if "volume" in _ov_chart_df.columns:
                    fig.add_trace(
                        go.Bar(x=_ov_chart_df["trade_date"], y=_ov_chart_df["volume"],
                               name="거래량", opacity=0.5),
                        row=2, col=1,
                    )
                fig.update_layout(
                    title=f"{_ov_label} 일봉 차트",
                    xaxis_rangeslider_visible=False, height=600, showlegend=True,
                )
                fig.update_yaxes(title_text=f"가격 ({_cur_sym})", row=1, col=1)
                fig.update_yaxes(title_text="거래량", row=2, col=1)
                st.plotly_chart(fig, width="stretch")
            else:
                st.warning("일봉 차트 데이터가 없습니다. '해외 시세 조회' 버튼을 눌러주세요.")

    # ================================================================ #
    #  국내주식 시세 (기존 로직)
    # ================================================================ #
    else:
        st.header(f"종목 시세 — {_stock_label(stock_code)}")

        logger.debug("탭1(국내) stock_code=%s", stock_code)

        # ---- 현재가 카드 (DB) ---- #
        price_data = _db_get_latest_price(stock_code)

        logger.debug("탭1(국내) price_data=%s", bool(price_data))

        if price_data:
            from_db_tag = " (DB 저장 데이터)" if price_data.get("_from_db") else ""
            trade_date = price_data.get("거래일", "")
            if trade_date:
                st.caption(f"기준일: {trade_date}{from_db_tag}")

            m1, m2, m3, m4 = st.columns(4)
            current = price_data.get("현재가", 0)
            change = price_data.get("전일대비", 0)
            change_rate = price_data.get("등락률", 0)
            volume = price_data.get("누적거래량", 0)

            m1.metric("현재가", f"{current:,}" if current else "-",
                      delta=f"{change_rate}%" if change_rate else None)
            m2.metric("전일대비", f"{change:,}" if change else "-")
            m3.metric("거래량", f"{volume:,}" if volume else "-")
            m4.metric("시가총액", f"{price_data.get('시가총액', 0):,}" if price_data.get("시가총액") else "-")
        else:
            st.info("DB에 시세 데이터가 없습니다. 아래 버튼을 눌러 최신 데이터를 가져오세요.")

        # ---- 찜하기 ---- #
        with st.expander("찜하기"):
            _wl_render_add_form(stock_code, "tab1")

        # ---- API 새로고침 버튼 (on_click 콜백) ---- #
        st.button(
            "최신 데이터 가져오기",
            key="tab1_refresh_btn",
            help="API 호출됨 (KIS 초당 20건 제한)",
            on_click=_cb_tab1_refresh,
        )

        # ---- 콜백에서 설정된 플래그 확인 후 실행 ---- #
        if st.session_state["tab1_fetching"]:
            st.session_state["tab1_fetching"] = False

            if not _is_kis_available():
                st.warning(
                    "KIS 연결 실패 — DB 저장 데이터만 표시 중. "
                    "사이드바에서 [KIS 재연결 시도] 버튼을 눌러주세요."
                )
            else:
                with st.spinner("API에서 현재가 조회 중..."):
                    try:
                        api_price = _api_fetch_current_price(stock_code)
                        if api_price:
                            st.session_state["tab1_api_result"] = api_price
                    except KISUnavailableError:
                        st.warning("KIS 연결 실패 — 사이드바에서 재연결을 시도해주세요.")
                    except Exception as e:
                        st.error(f"현재가 API 조회 실패: {e}")

                with st.spinner("API에서 일봉 데이터 수집 → DB 저장 중..."):
                    try:
                        start_str = start_date.strftime("%Y%m%d")
                        end_str = end_date.strftime("%Y%m%d")
                        _api_fetch_price_history(stock_code, start_str, end_str)
                        _db_get_daily_prices.clear()
                        _db_get_latest_price.clear()
                        _db_get_stock_date_range.clear()
                        _db_get_data_status.clear()
                        st.success("시세 데이터가 DB에 저장되었습니다.")
                    except KISUnavailableError:
                        st.warning("KIS 연결 실패 — 사이드바에서 재연결을 시도해주세요.")
                    except Exception as e:
                        st.error(f"일봉 API 조회 실패: {e}")

        # API 실시간 결과 표시
        api_result = st.session_state.get("tab1_api_result")
        if api_result:
            st.caption("API 실시간 조회 결과:")
            a1, a2, a3, a4 = st.columns(4)
            a1.metric("현재가", f"{api_result.get('현재가', 0):,}")
            a2.metric("전일대비", f"{api_result.get('전일대비', 0):,}")
            a3.metric("거래량", f"{api_result.get('누적거래량', 0):,}")
            a4.metric("시가총액", f"{api_result.get('시가총액', 0):,}" if api_result.get("시가총액") else "-")

        # ---- 캔들차트 (DB) ---- #
        _date_min, _date_max, _date_cnt = _db_get_stock_date_range(stock_code)

        if _date_cnt > 0:
            st.caption(f"DB 일봉 데이터: {_date_min} ~ {_date_max} ({_date_cnt}건)")

            start_str = start_date.strftime("%Y%m%d")
            end_str = end_date.strftime("%Y%m%d")
            _db_start = _date_min.replace("-", "") if _date_min else start_str
            _db_end = _date_max.replace("-", "") if _date_max else end_str

            if start_str > _db_end or end_str < _db_start:
                st.info(
                    f"선택한 기간({start_date.strftime('%Y-%m-%d')} ~ {end_date.strftime('%Y-%m-%d')})에 "
                    f"데이터가 없어 DB 전체 범위로 표시합니다."
                )
                start_str = _db_start
                end_str = _db_end

            df = _db_get_daily_prices(stock_code, start_str, end_str)
        else:
            df = pd.DataFrame()

        if not df.empty:
            import plotly.graph_objects as go
            from plotly.subplots import make_subplots

            fig = make_subplots(
                rows=2, cols=1, shared_xaxes=True,
                vertical_spacing=0.03, row_heights=[0.7, 0.3],
            )
            fig.add_trace(
                go.Candlestick(
                    x=df["날짜"], open=df["시가"], high=df["고가"],
                    low=df["저가"], close=df["종가"], name="OHLC",
                    increasing_line_color="red", decreasing_line_color="blue",
                ),
                row=1, col=1,
            )

            ma_options = st.multiselect("이동평균선", [5, 20, 60], default=[5, 20], key="tab1_ma")
            colors = {5: "orange", 20: "green", 60: "purple"}
            for window in ma_options:
                if len(df) >= window:
                    ma = df["종가"].rolling(window=window).mean()
                    fig.add_trace(
                        go.Scatter(x=df["날짜"], y=ma, name=f"MA{window}",
                                   line=dict(color=colors.get(window, "gray"), width=1)),
                        row=1, col=1,
                    )

            colors_vol = ["red" if (df["종가"].iloc[i] >= df["시가"].iloc[i]) else "blue"
                          for i in range(len(df))]
            fig.add_trace(
                go.Bar(x=df["날짜"], y=df["거래량"], name="거래량",
                       marker_color=colors_vol, opacity=0.5),
                row=2, col=1,
            )
            fig.update_layout(
                title=f"{_stock_label(stock_code)} 일봉 차트",
                xaxis_rangeslider_visible=False, height=600, showlegend=True,
            )
            fig.update_yaxes(title_text="가격", row=1, col=1)
            fig.update_yaxes(title_text="거래량", row=2, col=1)
            st.plotly_chart(fig, width="stretch")
        elif _date_cnt == 0:
            st.warning(
                f"**{_stock_label(stock_code)}**의 일봉 데이터가 DB에 없습니다. "
                "'최신 데이터 가져오기' 버튼을 눌러 데이터를 수집해주세요."
            )
        else:
            st.warning(
                f"선택한 기간({start_date.strftime('%Y-%m-%d')} ~ {end_date.strftime('%Y-%m-%d')})에 "
                f"데이터가 없습니다. DB 보유 기간: {_date_min} ~ {_date_max}"
            )


# ================================================================== #
#  탭 2: 재무제표 (DB 우선)
# ================================================================== #

with tab2:
    # ================================================================ #
    #  해외주식 재무제표 (yfinance)
    # ================================================================ #
    if _is_overseas_mode:
        _ov_exch = _get_current_exchange()
        _ov_label = _overseas_stock_label(stock_code, _ov_exch, _current_stock_name)
        st.header(f"재무제표 — {_ov_label}")

        logger.debug("탭2(해외) stock_code=%s exchange=%s", stock_code, _ov_exch)

        if not stock_code:
            st.info("사이드바에서 종목코드를 입력하세요.")
        else:
            from src.utils.ticker_mapper import TickerMapper
            _mapper = TickerMapper()
            _yf_ticker = _mapper.kis_to_yfinance(stock_code, _ov_exch)

            logger.debug("탭2(해외) yf_ticker=%s", _yf_ticker)

            with st.expander("찜하기"):
                _wl_render_add_form(stock_code, "tab2_ov")

            # DB 캐시 확인
            _ov_fin_cached = _db_get_overseas_financial_cached(stock_code, _ov_exch)

            # 재무지표 표시
            _ov_fin_data = st.session_state.get("overseas_fin_result")
            _display_fin = _ov_fin_data if (_ov_fin_data and _ov_fin_data.get("티커") == _yf_ticker) else _ov_fin_cached

            logger.debug("탭2(해외) cached=%s api_fin=%s display=%s", bool(_ov_fin_cached), bool(_ov_fin_data), bool(_display_fin))

            if _display_fin:
                c1, c2, c3, c4 = st.columns(4)
                c1.metric("PER", f"{_display_fin.get('PER'):.2f}" if _display_fin.get("PER") else "-")
                c2.metric("PBR", f"{_display_fin.get('PBR'):.2f}" if _display_fin.get("PBR") else "-")
                c3.metric("ROE", f"{_display_fin.get('ROE'):.1f}%" if _display_fin.get("ROE") else "-")
                c4.metric("ROA", f"{_display_fin.get('ROA'):.1f}%" if _display_fin.get("ROA") else "-")

                d1, d2, d3, d4 = st.columns(4)
                d1.metric("EPS", f"{_display_fin.get('EPS')}" if _display_fin.get("EPS") else "-")
                d2.metric("BPS", f"{_display_fin.get('BPS')}" if _display_fin.get("BPS") else "-")
                d3.metric("영업이익률", f"{_display_fin.get('영업이익률'):.1f}%" if _display_fin.get("영업이익률") else "-")
                d4.metric("배당수익률", f"{_display_fin.get('배당수익률'):.1f}%" if _display_fin.get("배당수익률") else "-")
            else:
                st.info("재무지표 데이터가 없습니다. 아래 버튼으로 yfinance에서 수집하세요.")

            st.button(
                f"yfinance 재무지표 업데이트 ({_yf_ticker})",
                key="tab2_ov_fin_btn",
                help="yfinance에서 PER, PBR, ROE 등 재무지표를 수집합니다",
                on_click=_cb_overseas_fin_refresh,
            )

            if st.session_state["overseas_fin_fetching"]:
                st.session_state["overseas_fin_fetching"] = False
                with st.spinner(f"yfinance에서 {_yf_ticker} 재무지표 수집 중..."):
                    try:
                        yf_info = _api_fetch_overseas_yf_financials(_yf_ticker)
                        if yf_info:
                            st.session_state["overseas_fin_result"] = yf_info
                            # DB 저장
                            _get_db().save_overseas_financial_metrics(
                                stock_code, _ov_exch, {
                                    "fiscal_year": str(datetime.now().year),
                                    "PER": yf_info.get("PER"),
                                    "PBR": yf_info.get("PBR"),
                                    "EPS": yf_info.get("EPS"),
                                    "BPS": yf_info.get("BPS"),
                                    "ROE": yf_info.get("ROE"),
                                    "ROA": yf_info.get("ROA"),
                                    "영업이익률": yf_info.get("영업이익률"),
                                    "부채비율": yf_info.get("부채비율"),
                                    "시가총액": yf_info.get("시가총액"),
                                    "배당수익률": yf_info.get("배당수익률"),
                                    "데이터소스": "yfinance",
                                },
                            )
                            _db_get_overseas_financial_cached.clear()
                            st.success("yfinance 재무지표 업데이트 완료!")
                            st.rerun()
                        else:
                            st.warning("yfinance에서 재무지표를 조회할 수 없습니다.")
                    except Exception as e:
                        st.error(f"yfinance 재무지표 조회 실패: {e}")

            # 재무제표 3종 (yfinance)
            st.divider()
            st.subheader("재무제표 상세 (yfinance)")
            st.caption("yfinance에서 최근 3~4년치 대차대조표, 손익계산서, 현금흐름표를 조회합니다.")

            _ov_fs_tab = st.radio(
                "재무제표 유형", ["대차대조표", "손익계산서", "현금흐름표"],
                horizontal=True, key="tab2_ov_fs_type",
            )

            if st.button(f"재무제표 조회 ({_yf_ticker})", key="tab2_ov_stmt_btn"):
                with st.spinner(f"yfinance에서 {_yf_ticker} 재무제표 수집 중..."):
                    try:
                        stmts = _api_fetch_overseas_yf_statements(_yf_ticker)
                        _stmt_map = {
                            "대차대조표": "balance_sheet",
                            "손익계산서": "income_stmt",
                            "현금흐름표": "cashflow",
                        }
                        _key = _stmt_map.get(_ov_fs_tab, "balance_sheet")
                        _stmt_df = stmts.get(_key, pd.DataFrame())
                        if not _stmt_df.empty:
                            st.success(f"{_ov_fs_tab} 조회 완료 ({len(_stmt_df.columns)}기)")
                            st.dataframe(_stmt_df, width="stretch", height=500)
                        else:
                            st.warning(f"{_yf_ticker}의 {_ov_fs_tab} 데이터가 없습니다.")
                    except Exception as e:
                        st.error(f"재무제표 조회 실패: {e}")

    # ================================================================ #
    #  국내주식 재무제표 (기존 로직)
    # ================================================================ #
    else:
        st.header(f"재무제표 — {_stock_label(stock_code)}")

        logger.debug("탭2(국내) stock_code=%s", stock_code)

        with st.expander("찜하기"):
            _wl_render_add_form(stock_code, "tab2")

        current_year = datetime.now().year
        current_month = datetime.now().month
        _latest_avail = current_year - 2 if current_month <= 5 else current_year - 1
        selected_years = st.slider(
            "조회 연도 범위", current_year - 5, current_year - 1,
            (_latest_avail - 2, _latest_avail),
            key="tab2_year_range",
        )
        years = [str(y) for y in range(selected_years[0], selected_years[1] + 1)]

        if current_month <= 5:
            st.caption(
                f"참고: {current_year - 1}년 사업보고서는 아직 공시되지 않았을 수 있습니다. "
                f"기본값은 {_latest_avail}년까지입니다."
            )

        # ---- DB에서 재무지표 로드 ---- #
        metrics_list = []
        missing_years = []
        for year in years:
            m = _db_get_key_metrics(stock_code, year)
            if m and (m.get("ROE") is not None or m.get("매출액") is not None):
                metrics_list.append(m)
            else:
                missing_years.append(year)

        if missing_years:
            st.caption(f"재무지표 DB에 없는 연도: {', '.join(missing_years)}")

        # ---- 재무지표 업데이트 버튼 ---- #
        st.button(
            "재무지표 업데이트 (ROE, PER 등)",
            key="tab2_refresh_btn",
            help="DART API에서 재무비율 지표를 수집합니다 (일일 한도: 10,000건)",
            on_click=_cb_tab2_refresh,
        )

        if st.session_state["tab2_fetching"]:
            st.session_state["tab2_fetching"] = False

            with st.spinner("DART API에서 재무지표 수집 → DB 저장 중..."):
                api_metrics = []
                api_failed = []
                for year in years:
                    try:
                        m = _api_fetch_key_metrics(stock_code, year)
                        if m and (m.get("매출액") is not None or m.get("ROE") is not None):
                            api_metrics.append(m)
                        else:
                            api_failed.append((year, "데이터 없음"))
                    except Exception as e:
                        api_failed.append((year, str(e)))

                if api_metrics:
                    metrics_list = api_metrics
                    st.session_state["tab2_api_metrics"] = api_metrics
                    _db_get_key_metrics.clear()
                    _db_get_data_status.clear()
                    st.success(f"{len(api_metrics)}개 연도 재무지표 업데이트 완료")
                if api_failed:
                    st.session_state["tab2_api_failed"] = api_failed

        if st.session_state.get("tab2_api_metrics"):
            metrics_list = st.session_state["tab2_api_metrics"]

        if st.session_state.get("tab2_api_failed"):
            failed = st.session_state["tab2_api_failed"]
            with st.expander(f"{len(failed)}개 연도 업데이트 실패"):
                for yr, reason in failed:
                    short_reason = reason[:120] + "..." if len(reason) > 120 else reason
                    st.caption(f"{yr}년: {short_reason}")

        # ---- 지표 표시 ---- #
        if metrics_list:
            latest = metrics_list[-1]
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("ROE", f"{latest.get('ROE', 0):.2f}%" if latest.get("ROE") is not None else "-")
            c2.metric("ROA", f"{latest.get('ROA', 0):.2f}%" if latest.get("ROA") is not None else "-")
            c3.metric("부채비율", f"{latest.get('부채비율', 0):.1f}%" if latest.get("부채비율") is not None else "-")
            c4.metric("영업이익률", f"{latest.get('영업이익률', 0):.1f}%" if latest.get("영업이익률") is not None else "-")

            import plotly.graph_objects as go

            chart_data = {"연도": [], "매출액": [], "영업이익": [], "당기순이익": []}
            for m in metrics_list:
                chart_data["연도"].append(m.get("연도", ""))
                chart_data["매출액"].append(m.get("매출액"))
                chart_data["영업이익"].append(m.get("영업이익"))
                chart_data["당기순이익"].append(m.get("당기순이익"))

            if any(v is not None for v in chart_data["매출액"]):
                fig_bar = go.Figure()
                for name in ("매출액", "영업이익", "당기순이익"):
                    fig_bar.add_trace(go.Bar(
                        x=chart_data["연도"], y=chart_data[name], name=name,
                    ))
                fig_bar.update_layout(title="매출/영업이익/순이익 추이", barmode="group", height=400)
                st.plotly_chart(fig_bar, width="stretch")

            ratio_data = {"연도": [], "ROE": [], "ROA": [], "영업이익률": []}
            for m in metrics_list:
                ratio_data["연도"].append(m.get("연도", ""))
                ratio_data["ROE"].append(m.get("ROE"))
                ratio_data["ROA"].append(m.get("ROA"))
                ratio_data["영업이익률"].append(m.get("영업이익률"))

            fig_line = go.Figure()
            for name in ("ROE", "ROA", "영업이익률"):
                fig_line.add_trace(go.Scatter(
                    x=ratio_data["연도"], y=ratio_data[name], name=name, mode="lines+markers",
                ))
            fig_line.update_layout(title="재무비율 추이 (%)", height=400, yaxis_title="%")
            st.plotly_chart(fig_line, width="stretch")

            st.subheader("재무지표 상세")
            metrics_df = pd.DataFrame(metrics_list)
            display_cols = [c for c in metrics_df.columns if c not in ("종목코드", "_from_db")]
            st.dataframe(metrics_df[display_cols], width="stretch")
        else:
            st.warning(
                "DB에 재무지표 데이터가 없습니다. "
                "위의 '재무지표 업데이트' 버튼을 눌러 DART에서 데이터를 수집해주세요."
            )

        # ---- 재무제표 상세 ---- #
        st.divider()
        st.subheader("재무제표 상세")
        st.caption(
            "재무제표 상세(재무상태표·손익계산서·현금흐름표)는 종목별로 개별 수집이 필요합니다. "
            "종목순위 탭의 '전체 재무지표 업데이트'는 비율 지표(ROE, PER 등)만 수집합니다."
        )

        fs_tab = st.radio(
            "재무제표 유형", ["재무상태표", "손익계산서", "현금흐름표"],
            horizontal=True, key="tab2_fs_type",
        )
        sj_map = {"재무상태표": "BS", "손익계산서": "IS", "현금흐름표": "CF"}
        sj_div = sj_map.get(fs_tab)
        detail_year = st.selectbox("연도", years, index=len(years) - 1, key="tab2_detail_year")

        _has_stmts = _get_db().has_financial_statements(stock_code, detail_year)
        fs_df = _db_get_financial_statements(stock_code, detail_year, sj_div) if _has_stmts else pd.DataFrame()

        if not fs_df.empty:
            st.success(f"{_stock_label(stock_code)} {detail_year}년 {fs_tab} — {len(fs_df)}건")
            display_cols = [c for c in ("계정명", "당기금액", "재무제표구분") if c in fs_df.columns]
            if display_cols:
                st.dataframe(fs_df[display_cols], width="stretch", height=400)
        else:
            if _has_stmts:
                st.info(f"{detail_year}년 {fs_tab} 데이터가 DB에 없습니다 (다른 유형은 있을 수 있습니다).")
            else:
                st.info(
                    f"{_stock_label(stock_code)}의 {detail_year}년 재무제표 상세가 DB에 없습니다. "
                    f"아래 버튼을 눌러 DART에서 수집해주세요."
                )

        st.button(
            f"{_stock_label(stock_code)} 재무제표 가져오기 ({detail_year}년)",
            key="tab2_stmt_fetch_btn",
            help="DART API에서 재무상태표+손익계산서+현금흐름표를 수집합니다 (연도 자동 폴백)",
            on_click=_cb_tab2_stmt_fetch,
        )

        if st.session_state["tab2_stmt_fetching"]:
            st.session_state["tab2_stmt_fetching"] = False

            with st.spinner(f"DART API에서 {_stock_label(stock_code)} {detail_year}년 재무제표 수집 중..."):
                try:
                    stmt_df = _api_fetch_statements_with_fallback(stock_code, detail_year)
                    if not stmt_df.empty:
                        _db_get_financial_statements.clear()
                        st.session_state["tab2_stmt_result"] = len(stmt_df)
                        st.success(f"재무제표 수집 완료: {len(stmt_df)}건 저장")
                        fs_df = _db_get_financial_statements(stock_code, detail_year, sj_div)
                        if not fs_df.empty:
                            display_cols = [c for c in ("계정명", "당기금액", "재무제표구분") if c in fs_df.columns]
                            if display_cols:
                                st.dataframe(fs_df[display_cols], width="stretch", height=400)
                    else:
                        st.warning(
                            f"DART에서 {_stock_label(stock_code)}의 재무제표를 찾을 수 없습니다. "
                            f"사업보고서/반기/분기 보고서 모두 확인했으나 데이터가 없습니다."
                        )
                except Exception as e:
                    st.error(f"재무제표 수집 실패: {e}")


# ================================================================== #
#  탭 3: 종목 순위 (DB 우선)
# ================================================================== #

with tab3:
    st.header("종목 순위")

    if _is_overseas_mode:
        # ============================================================ #
        #  해외 모드: 종목 리스트 / 벌크 재무지표 / 재무지표 순위
        # ============================================================ #

        _ov_country_code = _COUNTRY_FLAG.get(selected_country, "")
        _ov_country_name = selected_country

        ov_sub_list, ov_sub_bulk, ov_sub_rank = st.tabs([
            "종목 리스트 가져오기", "재무지표 일괄 수집", "해외 재무지표 순위",
        ])

        # ------------------------------------------------------------ #
        #  서브섹션 A: 종목 리스트 가져오기
        # ------------------------------------------------------------ #
        with ov_sub_list:
            st.caption(
                f"{_ov_country_name} 상장 종목 리스트를 공개 데이터소스에서 수집합니다. "
                "수집 완료 후 DB에 저장됩니다."
            )

            def _cb_ov_list_fetch():
                st.session_state["ov_list_fetching"] = True
                st.session_state["ov_list_result"] = None
                st.session_state["ov_list_page"] = 0

            st.button(
                f"{_ov_country_name} 종목 리스트 가져오기",
                key="ov_list_fetch_btn",
                on_click=_cb_ov_list_fetch,
            )

            if st.session_state["ov_list_fetching"]:
                st.session_state["ov_list_fetching"] = False
                from src.collectors.stock_list_fetcher import StockListFetcher

                fetcher = StockListFetcher()
                _progress_bar = st.progress(0)
                _status_text = st.empty()

                def _list_progress(cur, total, msg):
                    if total > 0:
                        _progress_bar.progress(min(cur / total, 1.0))
                    _status_text.text(msg)

                with st.spinner(f"{_ov_country_name} 종목 수집 중..."):
                    result_stocks = fetcher.fetch_stocks_for_country(
                        _ov_country_code,
                        progress_callback=_list_progress,
                    )

                if result_stocks:
                    # DB 저장
                    db = _get_db()
                    saved = db.save_overseas_stocks_bulk(result_stocks)
                    _db_get_overseas_stocks.clear()
                    st.success(f"{_ov_country_name} 종목 {len(result_stocks)}개 수집 완료 (DB 저장: {saved}건)")
                    st.session_state["ov_list_result"] = len(result_stocks)
                else:
                    st.warning("수집된 종목이 없습니다.")
                _progress_bar.empty()
                _status_text.empty()

            # 종목 테이블 표시 (검색/필터/페이지네이션)
            _ov_stocks_for_list = _db_get_overseas_stocks(country=_ov_country_code or None)
            if not _ov_stocks_for_list.empty:
                _ov_list_filtered = _ov_stocks_for_list

                st.subheader(f"DB 종목 목록 ({len(_ov_list_filtered)}개)")

                # 검색 + 거래소 필터
                _lc1, _lc2 = st.columns(2)
                with _lc1:
                    _ov_search = st.text_input(
                        "종목 검색 (코드/이름)",
                        key="ov_list_search",
                        placeholder="예: AAPL, Apple",
                    )
                with _lc2:
                    _exch_opts = ["전체"] + sorted(_ov_list_filtered["exchange"].unique().tolist())
                    _ov_exch_filter = st.selectbox("거래소 필터", _exch_opts, key="ov_list_exch_filter")

                # 필터 적용
                if _ov_search:
                    _search_upper = _ov_search.upper()
                    _ov_list_filtered = _ov_list_filtered[
                        _ov_list_filtered["stock_code"].str.upper().str.contains(_search_upper, na=False)
                        | _ov_list_filtered["stock_name"].str.upper().str.contains(_search_upper, na=False)
                    ]
                if _ov_exch_filter != "전체":
                    _ov_list_filtered = _ov_list_filtered[_ov_list_filtered["exchange"] == _ov_exch_filter]

                # 페이지네이션
                _page_size = 50
                _total_pages = max(1, (len(_ov_list_filtered) + _page_size - 1) // _page_size)
                _cur_page = st.session_state.get("ov_list_page", 0)
                _cur_page = min(_cur_page, _total_pages - 1)

                _start_idx = _cur_page * _page_size
                _end_idx = min(_start_idx + _page_size, len(_ov_list_filtered))
                _page_df = _ov_list_filtered.iloc[_start_idx:_end_idx]

                _disp_cols = [c for c in ("stock_code", "exchange", "stock_name", "country", "currency") if c in _page_df.columns]
                _ov_col_rename = {"stock_code": "종목코드", "exchange": "거래소", "stock_name": "종목명", "country": "국가", "currency": "통화"}
                st.dataframe(
                    _page_df[_disp_cols].rename(columns=_ov_col_rename).reset_index(drop=True),
                    width="stretch",
                    height=min(35 * len(_page_df) + 38, 600),
                )

                # 페이지 네비게이션
                _pc1, _pc2, _pc3 = st.columns([1, 2, 1])
                with _pc1:
                    if st.button("이전", key="ov_list_prev", disabled=_cur_page <= 0):
                        st.session_state["ov_list_page"] = max(0, _cur_page - 1)
                        st.rerun()
                with _pc2:
                    st.caption(f"페이지 {_cur_page + 1} / {_total_pages} (총 {len(_ov_list_filtered)}개)")
                with _pc3:
                    if st.button("다음", key="ov_list_next", disabled=_cur_page >= _total_pages - 1):
                        st.session_state["ov_list_page"] = min(_total_pages - 1, _cur_page + 1)
                        st.rerun()
            else:
                st.info("DB에 저장된 해외종목이 없습니다. 위 버튼으로 종목을 수집하세요.")

        # ------------------------------------------------------------ #
        #  서브섹션 B: 재무지표 일괄 수집
        # ------------------------------------------------------------ #
        with ov_sub_bulk:
            st.caption(
                "DB에 저장된 해외 종목의 재무지표를 yfinance로 일괄 수집합니다. "
                "오늘 이미 수집한 종목은 자동으로 건너뜁니다."
            )

            _bc1, _bc2 = st.columns(2)
            with _bc1:
                _ov_top_n = st.number_input(
                    "시가총액 상위 N개만 (0=전체)",
                    min_value=0, max_value=10000, value=500, step=100,
                    key="ov_bulk_top_n",
                )
            with _bc2:
                _ov_country_stocks = _db_get_overseas_stocks(country=_ov_country_code or None)
                _ov_bulk_exchange = st.selectbox(
                    "대상 거래소",
                    ["전체"] + sorted(
                        _ov_country_stocks["exchange"].unique().tolist()
                        if not _ov_country_stocks.empty else []
                    ),
                    key="ov_bulk_exchange",
                )

            def _cb_ov_bulk_start():
                st.session_state["ov_bulk_fin_running"] = True
                st.session_state["ov_bulk_fin_stop"] = False
                st.session_state["ov_bulk_fin_result"] = None

            def _cb_ov_bulk_stop():
                st.session_state["ov_bulk_fin_stop"] = True

            _bb1, _bb2 = st.columns(2)
            with _bb1:
                st.button(
                    "재무지표 수집 시작",
                    key="ov_bulk_start_btn",
                    on_click=_cb_ov_bulk_start,
                )
            with _bb2:
                st.button(
                    "수집 중지",
                    key="ov_bulk_stop_btn",
                    on_click=_cb_ov_bulk_stop,
                    disabled=not st.session_state.get("ov_bulk_fin_running", False),
                )

            if st.session_state["ov_bulk_fin_running"]:
                st.session_state["ov_bulk_fin_running"] = False

                # 대상 종목 조회 (현재 국가 내에서만)
                _exch_filter = None if _ov_bulk_exchange == "전체" else _ov_bulk_exchange
                _ov_target_df = _db_get_overseas_stocks(_exch_filter, country=_ov_country_code or None)

                if _ov_target_df.empty:
                    st.warning("DB에 대상 종목이 없습니다. 먼저 종목 리스트를 수집하세요.")
                else:
                    _target_list = _ov_target_df.to_dict("records")

                    from src.collectors.yf_financial import YFinanceCollector
                    from src.processors.overseas_bulk import OverseasBulkProcessor

                    yf_col = YFinanceCollector()
                    db = _get_db()
                    processor = OverseasBulkProcessor(yf_col, db)

                    _bulk_progress_bar = st.progress(0)
                    _bulk_status = st.empty()

                    def _bulk_progress(cur, total, code, elapsed, eta):
                        if total > 0:
                            _bulk_progress_bar.progress(min(cur / total, 1.0))
                        eta_str = f"(ETA: {eta:.0f}초)" if eta else ""
                        _bulk_status.text(
                            f"수집 중: {code} ({cur}/{total}) "
                            f"경과: {elapsed:.0f}초 {eta_str}"
                        )

                    def _bulk_stop_check():
                        return st.session_state.get("ov_bulk_fin_stop", False)

                    with st.spinner("재무지표 일괄 수집 중..."):
                        bulk_result = processor.collect_financial_metrics(
                            _target_list,
                            progress_callback=_bulk_progress,
                            stop_flag_fn=_bulk_stop_check,
                            top_n_by_cap=_ov_top_n,
                        )

                    _bulk_progress_bar.empty()
                    _bulk_status.empty()
                    st.session_state["ov_bulk_fin_result"] = bulk_result
                    _db_get_overseas_financial_ranking.clear()
                    _db_get_overseas_screening_data.clear()
                    _db_get_overseas_financial_cached.clear()
                    _db_get_overseas_stocks.clear()

            # 결과 표시
            _bulk_res = st.session_state.get("ov_bulk_fin_result")
            if _bulk_res:
                st.success(
                    f"수집 결과: 전체 {_bulk_res['total']}개 | "
                    f"성공 {_bulk_res['success']}개 | "
                    f"건너뜀 {_bulk_res['skipped']}개 | "
                    f"실패 {_bulk_res['failed']}개"
                )

        # ------------------------------------------------------------ #
        #  서브섹션 C: 해외 재무지표 순위
        # ------------------------------------------------------------ #
        with ov_sub_rank:
            _OV_METRICS = [
                "PER", "PBR", "ROE", "ROA", "시가총액",
                "배당수익률", "부채비율", "영업이익률",
            ]
            _OV_METRIC_TO_COL = {
                "PER": "per", "PBR": "pbr", "ROE": "roe", "ROA": "roa",
                "배당수익률": "dividend_yield", "부채비율": "debt_ratio",
                "영업이익률": "operating_margin", "시가총액": "market_cap",
                "EPS": "eps", "BPS": "bps",
            }

            # 사이드바 국가/거래소 선택 표시
            _rank_exch_label = _ov_exch if _ov_exch else "전체"
            st.caption(f"국가: {_ov_country_name} ({_ov_country_code}) | 거래소: {_rank_exch_label}")

            _orc1, _orc2 = st.columns(2)
            with _orc1:
                _ov_sort_label = st.selectbox("정렬 기준", _OV_METRICS, index=0, key="ov_rank_sort")
            with _orc2:
                _ov_sort_dir = st.radio("정렬 방향", ["높은 순", "낮은 순"], index=1, horizontal=True, key="ov_rank_dir")

            _ov_rank_n = st.slider("표시 종목 수", 10, 100, 30, key="ov_rank_n")

            with st.expander("이상치 제거 옵션"):
                _oof1, _oof2, _oof3 = st.columns(3)
                with _oof1:
                    _ov_filter_per = st.checkbox("PER: 마이너스 및 100 이상 제외", value=True, key="ov_rank_outlier_per")
                with _oof2:
                    _ov_filter_roe = st.checkbox("ROE: 마이너스 제외", value=False, key="ov_rank_outlier_roe")
                with _oof3:
                    _ov_filter_debt = st.checkbox("부채비율: 500% 이상 제외", value=False, key="ov_rank_outlier_debt")

            _ov_sort_col = _OV_METRIC_TO_COL[_ov_sort_label]

            try:
                _ov_fin_df = _db_get_overseas_financial_ranking(
                    _ov_exch or None, _ov_country_code or None,
                )

                if not _ov_fin_df.empty:
                    _ov_result_df = _ov_fin_df.copy()
                    _before = len(_ov_result_df)

                    if _ov_filter_per and "per" in _ov_result_df.columns:
                        _ov_result_df = _ov_result_df[
                            ~(((_ov_result_df["per"] < 0) | (_ov_result_df["per"] >= 100)) & _ov_result_df["per"].notna())
                        ]
                    if _ov_filter_roe and "roe" in _ov_result_df.columns:
                        _ov_result_df = _ov_result_df[
                            ~((_ov_result_df["roe"] < 0) & _ov_result_df["roe"].notna())
                        ]
                    if _ov_filter_debt and "debt_ratio" in _ov_result_df.columns:
                        _ov_result_df = _ov_result_df[
                            ~((_ov_result_df["debt_ratio"] >= 500) & _ov_result_df["debt_ratio"].notna())
                        ]

                    _after_outlier = len(_ov_result_df)
                    _ov_result_df = _ov_result_df.dropna(subset=[_ov_sort_col])
                    _after_dropna = len(_ov_result_df)

                    if _after_dropna == 0:
                        st.warning(f"'{_ov_sort_label}' 지표에 데이터가 있는 종목이 없습니다.")
                    else:
                        _ascending = _ov_sort_dir == "낮은 순"
                        _ov_result_df = (
                            _ov_result_df.sort_values(_ov_sort_col, ascending=_ascending)
                            .head(_ov_rank_n)
                            .reset_index(drop=True)
                        )

                        _OV_COL_RENAME = {
                            "stock_code": "종목코드", "stock_name": "종목명",
                            "exchange": "거래소", "country": "국가",
                            "currency": "통화", "fiscal_year": "기준연도",
                            "per": "PER", "pbr": "PBR", "roe": "ROE", "roa": "ROA",
                            "eps": "EPS", "bps": "BPS",
                            "dividend_yield": "배당수익률", "debt_ratio": "부채비율",
                            "operating_margin": "영업이익률", "market_cap": "시가총액",
                        }
                        _ov_result_df = _ov_result_df.rename(columns=_OV_COL_RENAME)
                        _ov_result_df.insert(0, "순위", range(1, len(_ov_result_df) + 1))

                        _ov_base_cols = ["순위", "종목명", "종목코드", "거래소", "국가"]
                        _ov_primary = [_ov_sort_label]
                        _ov_others = [m for m in _OV_METRICS if m != _ov_sort_label]
                        _ov_tail = ["기준연도"]
                        _ov_display_order = [
                            c for c in _ov_base_cols + _ov_primary + _ov_others + _ov_tail
                            if c in _ov_result_df.columns
                        ]
                        _ov_result_df = _ov_result_df[_ov_display_order]

                        st.caption(
                            f"전체 {_before}건 → 이상치 제거 {_after_outlier}건 → "
                            f"{_ov_sort_label} 기준 {_after_dropna}건 → 상위 {len(_ov_result_df)}건 표시"
                        )

                        st.dataframe(
                            _ov_result_df,
                            width="stretch",
                            height=min(35 * len(_ov_result_df) + 38, 700),
                        )

                        _ov_csv = _ov_result_df.to_csv(index=False).encode("utf-8-sig")
                        st.download_button(
                            label="CSV 다운로드",
                            data=_ov_csv,
                            file_name=f"overseas_ranking_{_ov_sort_label}_{datetime.now().strftime('%Y%m%d')}.csv",
                            mime="text/csv",
                            key="ov_rank_csv",
                        )
                else:
                    st.info(
                        "해외 재무지표 데이터가 없습니다. "
                        "'재무지표 일괄 수집' 탭에서 데이터를 수집하세요."
                    )
            except Exception as e:
                st.error(f"해외 재무지표 순위 조회 실패: {e}")

    if not _is_overseas_mode:
        sub_tab_price, sub_tab_fin = st.tabs(["시세 순위", "재무지표 순위"])

        # ================================================================ #
        #  서브탭 1: 시세 순위 (KIS API 실시간 조회)
        # ================================================================ #
        with sub_tab_price:
            st.caption("KIS API에서 실시간 순위를 조회합니다 (1분 캐싱)")

            c1, c2, c3 = st.columns(3)
            with c1:
                rank_type = st.radio(
                    "순위 유형", ["시가총액", "거래량", "상승률", "하락률"],
                    horizontal=True, key="tab3_price_rank_type",
                )
            with c2:
                top_n = st.slider("상위 N개", 10, 100, 30, key="tab3_price_top_n")
            with c3:
                rank_market = st.selectbox(
                    "시장", ["전체", "KOSPI", "KOSDAQ"], key="tab3_price_market",
                )

            # 새로고침 버튼
            def _cb_rank_refresh():
                st.session_state["tab3_price_api_result"] = None

            st.button(
                "새로고침",
                key="tab3_price_refresh_btn",
                help="최신 데이터를 다시 가져옵니다",
                on_click=_cb_rank_refresh,
            )

            # ---- API 순위 조회 (캐싱 제거 — 실패 결과가 캐시되는 문제 방지) ---- #
            _api_market = "ALL" if rank_market == "전체" else rank_market
            rank_df = pd.DataFrame()
            _api_error = None

            if _is_kis_available():
                with st.spinner(f"KIS API에서 {rank_type} 순위 조회 중..."):
                    try:
                        rank_df = _api_fetch_ranking(rank_type, _api_market, top_n)
                    except KISUnavailableError:
                        _api_error = "KIS 연결 실패"
                    except Exception as e:
                        _api_error = str(e)
            else:
                _api_error = "KIS 미연결"

            if _api_error:
                # 모의투자 서버 제한 또는 기타 에러
                if "모의" in _api_error or "OPSW" in _api_error or "VTS" in _api_error:
                    st.warning(
                        "모의투자 서버에서는 순위 조회가 제한됩니다. "
                        "실전투자로 전환하면 전체 순위를 조회할 수 있습니다."
                    )
                elif "KIS" in _api_error:
                    st.info(
                        "KIS 연결 실패 — DB 저장 데이터만 표시 중. "
                        "사이드바에서 [KIS 재연결 시도] 버튼을 눌러주세요."
                    )
                else:
                    st.error(f"순위 API 조회 실패: {_api_error}")

                # 대안: DB 데이터라도 표시
                st.caption("DB에 저장된 데이터 기준으로 표시합니다")
                market_filter = None if rank_market == "전체" else rank_market
                rank_df = _db_get_price_ranking(rank_type, market_filter, top_n)

            if not rank_df.empty:
                # 컬럼 순서 통일
                _col_order = [
                    "순위", "종목명", "종목코드", "현재가", "전일대비",
                    "등락률", "거래량", "거래대금", "시가총액", "시장", "거래일",
                ]
                _display = [c for c in _col_order if c in rank_df.columns]
                _display += [c for c in rank_df.columns if c not in _display]

                # 체크박스 선택 + 일괄 찜하기
                if "종목코드" in rank_df.columns:
                    _rank_codes = rank_df["종목코드"].tolist()
                    _sel_rank = st.multiselect(
                        "찜할 종목 선택", _rank_codes,
                        format_func=lambda c: _stock_label(c),
                        key="tab3_price_rank_sel",
                    )
                    if _sel_rank:
                        _wl_render_bulk_add(_sel_rank, "tab3_price_rank")

                st.dataframe(
                    rank_df[_display],
                    width="stretch",
                    height=min(35 * len(rank_df) + 38, 700),
                )
            else:
                st.info(
                    "순위 데이터가 없습니다. KIS API 연결 상태를 확인해주세요.\n\n"
                    "모의투자 서버에서는 순위 조회가 제한될 수 있습니다."
                )

        # ================================================================ #
        #  서브탭 2: 재무지표 순위
        # ================================================================ #
        with sub_tab_fin:
            _update_info = _get_db().get_financial_metrics_update_info()

            if _update_info["last_updated"]:
                _last_dt = _update_info["last_updated"]
                _display_dt = (
                    _last_dt.strftime("%Y-%m-%d %H:%M")
                    if hasattr(_last_dt, "strftime")
                    else str(_last_dt)[:16]
                )
                st.info(f"마지막 업데이트: {_display_dt} | 총 {_update_info['total_stocks']}개 종목")
            else:
                st.warning(
                    "아직 재무지표 데이터가 없습니다. "
                    "아래 버튼으로 전체 종목 재무지표를 업데이트해 주세요."
                )

            st.caption(
                "1단계: KIS API에서 PER·PBR·EPS·BPS·배당수익률 수집 → "
                "2단계: DART API에서 ROE·ROA·부채비율·영업이익률 수집. "
                "재무제표 상세(재무상태표, 손익계산서 등)는 재무제표 탭에서 종목별로 수집하세요."
            )

            # 전체 업데이트 버튼 (on_click 콜백)
            st.button(
                "전체 종목 재무지표 업데이트",
                key="tab3_fin_bulk_update_btn",
                help="API 호출됨 (DART 일일 한도: 10,000건)",
                on_click=_cb_tab3_bulk_update,
            )

            if st.session_state["tab3_bulk_running"]:
                st.session_state["tab3_bulk_running"] = False
                _run_bulk_financial_update()
                _db_get_financial_ranking.clear()
                _db_get_data_status.clear()

            st.divider()

            _ALL_METRICS = [
                "ROE", "ROA", "부채비율", "영업이익률", "순이익률",
                "PER", "PBR", "EPS", "BPS", "배당수익률",
            ]
            _METRIC_TO_COL = {
                "PER": "per", "PBR": "pbr", "ROE": "roe", "ROA": "roa",
                "배당수익률": "dividend_yield", "부채비율": "debt_ratio",
                "영업이익률": "operating_margin", "순이익률": "net_margin",
                "EPS": "eps", "BPS": "bps",
            }

            # DB에서 데이터를 미리 로드하여 어떤 지표에 실제 값이 있는지 확인
            _preview_df = _db_get_financial_ranking(None)
            _available_metrics = []
            _empty_metrics = []
            if not _preview_df.empty:
                for label, col in _METRIC_TO_COL.items():
                    if col in _preview_df.columns and _preview_df[col].notna().sum() > 0:
                        _available_metrics.append(label)
                    else:
                        _empty_metrics.append(label)

            if _empty_metrics:
                st.caption(
                    f"현재 DB에 데이터가 없는 지표: {', '.join(_empty_metrics)} — "
                    f"'전체 종목 재무지표 업데이트'를 실행하면 KIS(PER·PBR·EPS·BPS) + DART(ROE·ROA·비율) 데이터를 수집합니다."
                )

            # 정렬 기준: 데이터가 있는 지표 우선 표시
            _sort_options = [m for m in _ALL_METRICS if m in _available_metrics]
            _sort_options += [m for m in _ALL_METRICS if m not in _available_metrics]

            col_sort, col_dir = st.columns(2)
            with col_sort:
                sort_label = st.selectbox("정렬 기준", _sort_options, index=0, key="tab3_fin_sort")
            with col_dir:
                sort_dir = st.radio("정렬 방향", ["높은 순", "낮은 순"], index=1, horizontal=True, key="tab3_fin_dir")

            col_mkt, col_n = st.columns(2)
            with col_mkt:
                fin_market = st.selectbox("시장 필터", ["전체", "KOSPI", "KOSDAQ"], key="tab3_fin_market")
            with col_n:
                display_n = st.slider("표시 종목 수", 10, 100, 30, key="tab3_fin_n")

            with st.expander("이상치 제거 옵션"):
                oc1, oc2, oc3 = st.columns(3)
                with oc1:
                    filter_per = st.checkbox("PER: 마이너스 및 100 이상 제외", value=True, key="tab3_fin_outlier_per")
                with oc2:
                    filter_roe = st.checkbox("ROE: 마이너스 제외", value=False, key="tab3_fin_outlier_roe")
                with oc3:
                    filter_debt = st.checkbox("부채비율: 500% 이상 제외", value=False, key="tab3_fin_outlier_debt")

            market_filter = None if fin_market == "전체" else fin_market
            sort_col = _METRIC_TO_COL[sort_label]

            try:
                fin_df = _db_get_financial_ranking(market_filter)

                if not fin_df.empty:
                    result_df = fin_df.copy()
                    before_filter = len(result_df)

                    if filter_per and "per" in result_df.columns:
                        result_df = result_df[
                            ~((result_df["per"] < 0) | (result_df["per"] >= 100)) | result_df["per"].isna()
                        ]
                    if filter_roe and "roe" in result_df.columns:
                        result_df = result_df[~(result_df["roe"] < 0) | result_df["roe"].isna()]
                    if filter_debt and "debt_ratio" in result_df.columns:
                        result_df = result_df[~(result_df["debt_ratio"] >= 500) | result_df["debt_ratio"].isna()]

                    after_outlier = len(result_df)
                    result_df = result_df.dropna(subset=[sort_col])
                    after_dropna = len(result_df)

                    if after_dropna == 0:
                        # 정렬 기준 지표에 데이터가 전혀 없는 경우
                        if after_outlier == 0:
                            st.warning(
                                f"이상치 제거 필터로 전체 {before_filter}건이 모두 제거되었습니다. "
                                f"필터 조건을 완화해보세요."
                            )
                        else:
                            st.warning(
                                f"'{sort_label}' 지표에 데이터가 있는 종목이 없습니다 "
                                f"(전체 {before_filter}건 중 {sort_label} 값이 있는 건: 0건). "
                                f"데이터가 있는 다른 지표(ROE, ROA, 부채비율 등)로 정렬해보세요."
                            )
                    else:
                        ascending = sort_dir == "낮은 순"
                        result_df = (
                            result_df.sort_values(sort_col, ascending=ascending)
                            .head(display_n)
                            .reset_index(drop=True)
                        )

                        _COL_RENAME = {
                            "stock_code": "종목코드", "stock_name": "종목명",
                            "market": "시장", "close_price": "현재가",
                            "change_rate": "등락률", "fiscal_year": "기준연도",
                            "per": "PER", "pbr": "PBR", "roe": "ROE", "roa": "ROA",
                            "eps": "EPS", "bps": "BPS",
                            "dividend_yield": "배당수익률", "debt_ratio": "부채비율",
                            "operating_margin": "영업이익률", "net_margin": "순이익률",
                        }
                        result_df = result_df.rename(columns=_COL_RENAME)
                        result_df.insert(0, "순위", range(1, len(result_df) + 1))

                        base_cols = ["순위", "종목명", "종목코드", "시장", "현재가"]
                        primary = [sort_label]
                        # 데이터가 있는 지표만 표시
                        others = [m for m in _available_metrics if m != sort_label]
                        tail_cols = ["등락률", "기준연도"]
                        display_cols = [
                            c for c in base_cols + primary + others + tail_cols
                            if c in result_df.columns
                        ]
                        result_df = result_df[display_cols]

                        st.caption(f"전체 {before_filter}건 → 이상치 제거 {after_outlier}건 → {sort_label} 기준 {after_dropna}건 → 상위 {len(result_df)}건 표시")

                        # 체크박스 선택 + 일괄 찜하기
                        if "종목코드" in result_df.columns:
                            _fin_codes = result_df["종목코드"].tolist()
                            _sel_fin = st.multiselect(
                                "찜할 종목 선택", _fin_codes,
                                format_func=lambda c: _stock_label(c),
                                key="tab3_fin_rank_sel",
                            )
                            if _sel_fin:
                                _wl_render_bulk_add(_sel_fin, "tab3_fin_rank")

                        st.dataframe(
                            result_df,
                            width="stretch",
                            height=min(35 * len(result_df) + 38, 700),
                        )

                        csv_data = result_df.to_csv(index=False).encode("utf-8-sig")
                        st.download_button(
                            label="CSV 다운로드",
                            data=csv_data,
                            file_name=f"financial_ranking_{sort_label}_{datetime.now().strftime('%Y%m%d')}.csv",
                            mime="text/csv",
                            key="tab3_fin_csv",
                        )
                else:
                    st.info("재무지표 데이터가 없습니다. '전체 종목 재무지표 업데이트' 버튼을 눌러주세요.")
            except Exception as e:
                st.error(f"재무지표 순위 조회 실패: {e}")


# ================================================================== #
#  탭 4: 스크리닝 (DB 데이터만 사용, st.form 활용)
# ================================================================== #

with tab4:
    st.header("종목 스크리닝")

    if _is_overseas_mode:
        st.caption("해외주식: DB에 저장된 해외 재무지표를 기반으로 필터링합니다")

        # 해외 국가/거래소 필터
        _scr_ov_c1, _scr_ov_c2 = st.columns(2)
        with _scr_ov_c1:
            _scr_country_opts = ["전체 국가"] + ["US", "JP", "CN", "HK", "BR"]
            _scr_ov_country = st.selectbox("국가", _scr_country_opts, key="tab4_ov_country")
        with _scr_ov_c2:
            _scr_exch_opts = ["전체 거래소"]
            if _scr_ov_country != "전체 국가":
                _scr_exch_opts += {
                    "US": ["NYS", "NAS", "AMS"],
                    "JP": ["TSE"],
                    "CN": ["SHS", "SZS"],
                    "HK": ["HKS"],
                    "BR": ["B3"],
                }.get(_scr_ov_country, [])
            _scr_ov_exchange = st.selectbox("거래소", _scr_exch_opts, key="tab4_ov_exchange")
    else:
        st.caption("DB에 저장된 데이터를 기반으로 필터링합니다 (API 호출 없음)")

    screen_mode = st.radio("모드", ["프리셋 전략", "커스텀 조건"], horizontal=True, key="tab4_mode")

    if screen_mode == "프리셋 전략":
        # ---- 프리셋 폼 ---- #
        with st.form("preset_screening_form"):
            preset = st.selectbox("전략 선택", ["가치주", "성장주", "배당주"], key="tab4_preset")
            screen_top_n = st.slider("조회 종목 수", 10, 100, 50, key="tab4_preset_top")
            submitted = st.form_submit_button("필터링 실행")

        if submitted:
            with st.spinner(f"DB에서 {preset} 필터링 중..."):
                try:
                    from src.processors.screening import ScreeningCondition, screen_from_db, screen_overseas_from_db

                    preset_conditions = {
                        "가치주": [
                            ScreeningCondition("PER", ">", 0, label="PER > 0 (흑자)"),
                            ScreeningCondition("PER", "<", 10, label="PER < 10"),
                            ScreeningCondition("PBR", "<", 1, label="PBR < 1"),
                            ScreeningCondition("ROE", ">", 10, label="ROE > 10%"),
                            ScreeningCondition("부채비율", "<", 100, label="부채비율 < 100%"),
                        ],
                        "성장주": [
                            ScreeningCondition("영업이익률", ">", 15, label="영업이익률 > 15%"),
                            ScreeningCondition("ROE", ">", 10, label="ROE > 10%"),
                        ],
                        "배당주": [
                            ScreeningCondition("ROE", ">", 5, label="ROE > 5%"),
                            ScreeningCondition("부채비율", "<", 150, label="부채비율 < 150%"),
                        ],
                    }

                    if _is_overseas_mode:
                        _ov_scr_country = None if _scr_ov_country == "전체 국가" else _scr_ov_country
                        _ov_scr_exchange = None if _scr_ov_exchange == "전체 거래소" else _scr_ov_exchange
                        result = screen_overseas_from_db(
                            exchange=_ov_scr_exchange,
                            country=_ov_scr_country,
                            conditions=preset_conditions[preset],
                            top_n=screen_top_n,
                            strategy_name=preset,
                        )
                    else:
                        result = screen_from_db(
                            market="ALL" if market == "전체" else market,
                            conditions=preset_conditions[preset],
                            top_n=screen_top_n,
                            strategy_name=preset,
                        )
                    st.session_state["tab4_preset_result"] = result
                except Exception as e:
                    st.session_state["tab4_preset_result"] = None
                    st.error(f"필터링 실패: {e}")

        # 결과 표시 (session_state에 저장되어 리렌더링 후에도 유지)
        preset_result = st.session_state.get("tab4_preset_result")
        if preset_result is not None and not isinstance(preset_result, str):
            if not preset_result.empty:
                st.success(f"필터링 결과: {len(preset_result)}건")
                # 컬럼 순서 통일
                if _is_overseas_mode:
                    _scr_col_order = ["종목명", "종목코드", "거래소", "국가", "통화",
                                      "PER", "PBR", "ROE", "ROA", "EPS", "BPS",
                                      "부채비율", "영업이익률", "배당수익률", "시가총액"]
                else:
                    _scr_col_order = ["종목명", "종목코드", "시장", "현재가", "등락률", "거래량",
                                      "PER", "PBR", "ROE", "ROA", "EPS", "BPS",
                                      "부채비율", "영업이익률", "순이익률", "배당수익률"]
                _scr_display = [c for c in _scr_col_order if c in preset_result.columns]
                _scr_display += [c for c in preset_result.columns if c not in _scr_display]

                # 체크박스 선택 + 일괄 찜하기 (국내만)
                if not _is_overseas_mode and "종목코드" in preset_result.columns:
                    _psc = preset_result["종목코드"].tolist()
                    _sel_ps = st.multiselect(
                        "찜할 종목 선택", _psc,
                        format_func=lambda c: _stock_label(c),
                        key="tab4_preset_sel",
                    )
                    if _sel_ps:
                        _wl_render_bulk_add(_sel_ps, "tab4_preset")

                st.dataframe(preset_result[_scr_display], width="stretch")

                csv = preset_result.to_csv(index=False).encode("utf-8-sig")
                st.download_button(
                    label="CSV 다운로드",
                    data=csv,
                    file_name=f"screening_preset_{datetime.now().strftime('%Y%m%d')}.csv",
                    mime="text/csv",
                    key="tab4_preset_csv",
                )
            else:
                st.warning("조건을 만족하는 종목이 없습니다. DB에 데이터가 충분한지 확인해주세요.")

    else:  # 커스텀 조건
        # ---- 커스텀 폼 ---- #
        with st.form("custom_screening_form"):
            st.subheader("조건 입력")
            if _is_overseas_mode:
                available_cols = [
                    "PER", "PBR", "ROE", "ROA", "부채비율", "영업이익률",
                    "EPS", "BPS", "배당수익률", "시가총액",
                ]
            else:
                available_cols = [
                    "PER", "PBR", "ROE", "ROA", "부채비율", "영업이익률", "순이익률",
                    "현재가", "거래량", "등락률", "EPS", "BPS", "배당수익률",
                ]
            available_ops = [">", ">=", "<", "<=", "==", "!="]

            num_conditions = st.number_input("조건 수", min_value=1, max_value=10, value=2, key="tab4_num_cond")

            form_conditions = []
            for i in range(int(num_conditions)):
                c1, c2, c3 = st.columns(3)
                with c1:
                    col = st.selectbox(f"항목 {i+1}", available_cols, key=f"tab4_col_{i}")
                with c2:
                    op = st.selectbox(f"연산자 {i+1}", available_ops, key=f"tab4_op_{i}")
                with c3:
                    val = st.number_input(f"값 {i+1}", value=0.0, key=f"tab4_val_{i}")
                form_conditions.append((col, op, val))

            screen_top_n_custom = st.slider("조회 종목 수", 10, 100, 50, key="tab4_custom_top")
            submitted = st.form_submit_button("커스텀 필터링 실행")

        if submitted:
            with st.spinner("DB에서 필터링 중..."):
                try:
                    from src.processors.screening import ScreeningCondition, screen_from_db, screen_overseas_from_db

                    conditions = [
                        ScreeningCondition(column=col, operator=op, value=val)
                        for col, op, val in form_conditions
                    ]

                    if _is_overseas_mode:
                        _ov_scr_country2 = None if _scr_ov_country == "전체 국가" else _scr_ov_country
                        _ov_scr_exchange2 = None if _scr_ov_exchange == "전체 거래소" else _scr_ov_exchange
                        result = screen_overseas_from_db(
                            exchange=_ov_scr_exchange2,
                            country=_ov_scr_country2,
                            conditions=conditions,
                            top_n=screen_top_n_custom,
                            strategy_name="dashboard_custom",
                        )
                    else:
                        result = screen_from_db(
                            market="ALL" if market == "전체" else market,
                            conditions=conditions,
                            top_n=screen_top_n_custom,
                            strategy_name="dashboard_custom",
                        )
                    st.session_state["tab4_custom_result"] = result
                except Exception as e:
                    st.session_state["tab4_custom_result"] = None
                    st.error(f"필터링 실패: {e}")

        # 결과 표시
        custom_result = st.session_state.get("tab4_custom_result")
        if custom_result is not None and not isinstance(custom_result, str):
            if not custom_result.empty:
                st.success(f"필터링 결과: {len(custom_result)}건")
                # 컬럼 순서 통일
                if _is_overseas_mode:
                    _scr2_col_order = ["종목명", "종목코드", "거래소", "국가", "통화",
                                       "PER", "PBR", "ROE", "ROA", "EPS", "BPS",
                                       "부채비율", "영업이익률", "배당수익률", "시가총액"]
                else:
                    _scr2_col_order = ["종목명", "종목코드", "시장", "현재가", "등락률", "거래량",
                                       "PER", "PBR", "ROE", "ROA", "EPS", "BPS",
                                       "부채비율", "영업이익률", "순이익률", "배당수익률"]
                _scr2_display = [c for c in _scr2_col_order if c in custom_result.columns]
                _scr2_display += [c for c in custom_result.columns if c not in _scr2_display]

                # 체크박스 선택 + 일괄 찜하기 (국내만)
                if not _is_overseas_mode and "종목코드" in custom_result.columns:
                    _csc = custom_result["종목코드"].tolist()
                    _sel_cs = st.multiselect(
                        "찜할 종목 선택", _csc,
                        format_func=lambda c: _stock_label(c),
                        key="tab4_custom_sel",
                    )
                    if _sel_cs:
                        _wl_render_bulk_add(_sel_cs, "tab4_custom")

                st.dataframe(custom_result[_scr2_display], width="stretch")

                csv = custom_result.to_csv(index=False).encode("utf-8-sig")
                st.download_button(
                    label="CSV 다운로드",
                    data=csv,
                    file_name=f"screening_custom_{datetime.now().strftime('%Y%m%d')}.csv",
                    mime="text/csv",
                    key="tab4_custom_csv",
                )
            else:
                st.warning("조건을 만족하는 종목이 없습니다. DB에 데이터가 충분한지 확인해주세요.")


# ================================================================== #
#  탭 5: 찜목록
# ================================================================== #

with tab5:
    st.header("찜목록")

    db = _get_db()
    wl_groups = _wl_get_groups()

    # ================================================================ #
    #  그룹 관리 영역
    # ================================================================ #
    with st.expander("그룹 관리", expanded=False):
        # 현재 그룹 목록 표시
        if wl_groups:
            for g in wl_groups:
                _c = g["color"] or "#4A90D9"
                st.markdown(
                    f'<span style="color:{_c}; font-size:1.2em;">&#9679;</span> '
                    f'**{g["group_name"]}** ({g["item_count"]}종목)'
                    f' — {g["description"] or ""}',
                    unsafe_allow_html=True,
                )
        else:
            st.info("찜목록 그룹이 없습니다.")

        st.divider()

        # 새 그룹 만들기
        st.subheader("새 그룹 만들기")
        gc1, gc2, gc3 = st.columns([3, 3, 1])
        with gc1:
            new_gname = st.text_input("그룹명", key="tab5_new_gname", placeholder="예: 배당주 후보")
        with gc2:
            new_gdesc = st.text_input("설명 (선택)", key="tab5_new_gdesc", placeholder="예: 배당 안정적인 종목")
        with gc3:
            new_gcolor = st.color_picker("색상", value="#4A90D9", key="tab5_new_gcolor")

        if st.button("그룹 생성", key="tab5_create_group_btn"):
            if new_gname.strip():
                gid = db.create_watchlist_group(new_gname.strip(), new_gdesc.strip(), new_gcolor)
                if gid:
                    st.success(f"'{new_gname}' 그룹을 생성했습니다.")
                    st.rerun()
                else:
                    st.warning("이미 같은 이름의 그룹이 있습니다.")
            else:
                st.warning("그룹명을 입력해주세요.")

        # 그룹 수정/삭제
        if wl_groups:
            st.divider()
            st.subheader("그룹 수정/삭제")
            edit_g = st.selectbox(
                "수정할 그룹",
                [g["group_name"] for g in wl_groups],
                key="tab5_edit_group_sel",
            )
            edit_gid = next((g["id"] for g in wl_groups if g["group_name"] == edit_g), None)

            if edit_gid:
                edit_g_data = next((g for g in wl_groups if g["id"] == edit_gid), None)
                ec1, ec2, ec3 = st.columns([3, 3, 1])
                with ec1:
                    edit_name = st.text_input("그룹명 변경", value=edit_g, key="tab5_edit_gname")
                with ec2:
                    edit_desc = st.text_input(
                        "설명 변경",
                        value=edit_g_data["description"] or "" if edit_g_data else "",
                        key="tab5_edit_gdesc",
                    )
                with ec3:
                    edit_color = st.color_picker(
                        "색상 변경",
                        value=edit_g_data["color"] or "#4A90D9" if edit_g_data else "#4A90D9",
                        key="tab5_edit_gcolor",
                    )

                btn_c1, btn_c2 = st.columns(2)
                with btn_c1:
                    if st.button("수정 저장", key="tab5_update_group_btn"):
                        db.update_watchlist_group(edit_gid, edit_name.strip(), edit_desc.strip(), edit_color)
                        st.success("그룹 정보를 수정했습니다.")
                        st.rerun()
                with btn_c2:
                    if st.button("그룹 삭제", key="tab5_delete_group_btn", type="secondary"):
                        st.session_state["_wl_confirm_delete"] = edit_gid

                # 삭제 확인
                if st.session_state.get("_wl_confirm_delete") == edit_gid:
                    st.warning(f"'{edit_g}' 그룹과 소속 종목을 모두 삭제합니다. 정말 삭제하시겠습니까?")
                    dc1, dc2 = st.columns(2)
                    with dc1:
                        if st.button("삭제 확인", key="tab5_confirm_del_btn", type="primary"):
                            db.delete_watchlist_group(edit_gid)
                            st.session_state.pop("_wl_confirm_delete", None)
                            st.success("그룹을 삭제했습니다.")
                            st.rerun()
                    with dc2:
                        if st.button("취소", key="tab5_cancel_del_btn"):
                            st.session_state.pop("_wl_confirm_delete", None)
                            st.rerun()

    # ================================================================ #
    #  그룹 선택 + 통계
    # ================================================================ #
    wl_groups = _wl_get_groups()  # 그룹 관리 후 재조회

    group_select_options = ["전체 보기"] + [g["group_name"] for g in wl_groups]
    group_select_map = {g["group_name"]: g["id"] for g in wl_groups}

    selected_group_label = st.selectbox(
        "그룹 선택",
        group_select_options,
        key="tab5_group_select",
    )

    sel_group_id = group_select_map.get(selected_group_label)  # None이면 전체

    # 통계 카드
    stats = db.get_watchlist_group_stats(sel_group_id)
    if stats.get("total", 0) > 0:
        sc1, sc2, sc3, sc4, sc5 = st.columns(5)
        sc1.metric("종목 수", stats["total"])
        sc2.metric(
            "평균 PER",
            f"{stats['avg_per']:.1f}" if stats.get("avg_per") is not None else "-",
        )
        sc3.metric(
            "평균 PBR",
            f"{stats['avg_pbr']:.2f}" if stats.get("avg_pbr") is not None else "-",
        )
        sc4.metric(
            "평균 ROE",
            f"{stats['avg_roe']:.1f}%" if stats.get("avg_roe") is not None else "-",
        )
        _avg_ret = stats.get("avg_return")
        sc5.metric(
            "평균 수익률",
            f"{_avg_ret:+.1f}%" if _avg_ret is not None else "-",
            delta=f"상승 {stats.get('up_count', 0)} / 하락 {stats.get('down_count', 0)}",
        )

    # ================================================================ #
    #  찜목록 메인 테이블
    # ================================================================ #
    items_df = db.get_watchlist_items(sel_group_id)

    if items_df.empty:
        st.info(
            "찜한 종목이 없습니다. 다른 탭에서 종목을 조회한 후 '찜하기' 버튼으로 추가하세요."
        )
    else:
        # 현재가, 등락률, 재무지표 병합 (국내 + 해외 모두 지원)
        # 해외 종목 목록 캐시
        _ov_stock_set: set[str] = set()
        _ov_stock_info: dict[str, dict] = {}
        _ov_stocks_all = _db_get_overseas_stocks()
        if not _ov_stocks_all.empty:
            for _, orow in _ov_stocks_all.iterrows():
                _ov_stock_set.add(orow["stock_code"])
                _ov_stock_info[orow["stock_code"]] = {
                    "exchange": orow.get("exchange", ""),
                    "stock_name": orow.get("stock_name", ""),
                    "country": orow.get("country", ""),
                    "currency": orow.get("currency", ""),
                }

        _enriched_rows = []
        for _, row in items_df.iterrows():
            code = row["stock_code"]
            _is_ov = code in _ov_stock_set

            if _is_ov:
                # 해외 종목
                ov_info = _ov_stock_info.get(code, {})
                _exch = ov_info.get("exchange", "")
                _country = ov_info.get("country", "")
                _currency = ov_info.get("currency", "")
                _sym = _EXCHANGE_CURRENCY_SYMBOL.get(_exch, "")
                ov_cached = _db_get_overseas_financial_cached(code, _exch)

                current_price = None
                change_rate = None
                per = ov_cached.get("PER") if ov_cached else None
                pbr = ov_cached.get("PBR") if ov_cached else None
                roe = ov_cached.get("ROE") if ov_cached else None
                stock_name = ov_info.get("stock_name") or row.get("stock_name", code)
                _market_tag = f"[{_country}]" if _country else "[해외]"
            else:
                # 국내 종목
                price_info = _db_get_latest_price(code)
                metrics_info = _db_get_key_metrics(code, str(datetime.now().year - 1))
                current_price = price_info.get("현재가") if price_info else None
                change_rate = price_info.get("등락률") if price_info else None
                per = metrics_info.get("PER") if metrics_info else None
                pbr = metrics_info.get("PBR") if metrics_info else None
                roe = metrics_info.get("ROE") if metrics_info else None
                stock_name = row.get("stock_name", code)
                _market_tag = "[KR]"
                _currency = "KRW"
                _sym = ""

            added_price = row.get("added_price")
            return_rate = None
            if current_price and added_price and added_price > 0:
                return_rate = (current_price - added_price) / added_price * 100

            _enriched_rows.append({
                "그룹": row.get("group_name", ""),
                "색상": row.get("color", "#4A90D9"),
                "시장": _market_tag,
                "종목명": stock_name,
                "종목코드": code,
                "통화": _currency,
                "현재가": int(current_price) if (current_price and not _is_ov) else (round(current_price, 2) if current_price else None),
                "등락률": round(change_rate, 2) if change_rate is not None else None,
                "찜한 가격": round(added_price, 2) if added_price else None,
                "수익률(%)": round(return_rate, 2) if return_rate is not None else None,
                "PER": per,
                "PBR": pbr,
                "ROE": roe,
                "메모": row.get("memo", ""),
                "찜한 날짜": str(row.get("added_at", ""))[:10],
                "_group_id": row.get("group_id"),
            })

        display_df = pd.DataFrame(_enriched_rows)

        # 전체 보기 모드: 그룹별로 접기/펼치기
        if sel_group_id is None and len(wl_groups) > 1:
            for g in wl_groups:
                g_df = display_df[display_df["그룹"] == g["group_name"]]
                if g_df.empty:
                    continue
                with st.expander(
                    f'{g["group_name"]} ({len(g_df)}종목)',
                    expanded=True,
                ):
                    _show_cols = [c for c in g_df.columns if c not in ("색상", "_group_id", "그룹")]
                    st.dataframe(
                        g_df[_show_cols].reset_index(drop=True),
                        width="stretch",
                        height=min(35 * len(g_df) + 38, 500),
                    )
        else:
            _show_cols = [c for c in display_df.columns if c not in ("색상", "_group_id")]
            if sel_group_id is not None:
                _show_cols = [c for c in _show_cols if c != "그룹"]
            st.dataframe(
                display_df[_show_cols].reset_index(drop=True),
                width="stretch",
                height=min(35 * len(display_df) + 38, 700),
            )

        # ---- 메모 편집 ---- #
        st.divider()
        st.subheader("메모 편집")

        memo_stock_options = {
            f'{r["종목명"]} ({r["종목코드"]})': (r["_group_id"], r["종목코드"])
            for r in _enriched_rows
        }
        memo_sel = st.selectbox("종목 선택", list(memo_stock_options.keys()), key="tab5_memo_sel")
        if memo_sel:
            _mgid, _mcode = memo_stock_options[memo_sel]
            _cur_memo = next(
                (r["메모"] for r in _enriched_rows
                 if r["종목코드"] == _mcode and r["_group_id"] == _mgid),
                "",
            )
            new_memo = st.text_area("메모 내용", value=_cur_memo or "", key="tab5_memo_area", height=100)
            mc1, mc2 = st.columns(2)
            with mc1:
                if st.button("메모 저장", key="tab5_memo_save_btn"):
                    dated_memo = f"[{datetime.now().strftime('%Y-%m-%d')}] {new_memo}" if new_memo and not new_memo.startswith("[") else new_memo
                    db.update_watchlist_memo(_mgid, _mcode, dated_memo)
                    st.success("메모를 저장했습니다.")
                    st.rerun()
            with mc2:
                if st.button("메모 삭제", key="tab5_memo_del_btn"):
                    db.update_watchlist_memo(_mgid, _mcode, "")
                    st.success("메모를 삭제했습니다.")
                    st.rerun()

        # ---- 종목 이동 ---- #
        st.divider()
        st.subheader("종목 이동 / 삭제")

        move_stock_options = {
            f'{r["종목명"]} ({r["종목코드"]}) [{r["그룹"]}]': (r["_group_id"], r["종목코드"], r["그룹"])
            for r in _enriched_rows
        }
        move_sel = st.selectbox("이동할 종목", list(move_stock_options.keys()), key="tab5_move_sel")
        if move_sel:
            _from_gid, _move_code, _from_gname = move_stock_options[move_sel]
            _other_groups = [g for g in wl_groups if g["id"] != _from_gid]

            mv1, mv2 = st.columns(2)
            with mv1:
                if _other_groups:
                    target_group = st.selectbox(
                        "이동할 그룹",
                        [g["group_name"] for g in _other_groups],
                        key="tab5_move_target",
                    )
                    if st.button("이동", key="tab5_move_btn"):
                        tgid = next(g["id"] for g in _other_groups if g["group_name"] == target_group)
                        ok = db.move_watchlist_item(_move_code, _from_gid, tgid)
                        if ok:
                            st.success(f"'{target_group}'으로 이동했습니다.")
                            st.rerun()
                        else:
                            st.warning("이동 실패 (이미 대상 그룹에 있을 수 있습니다).")
                else:
                    st.info("이동할 다른 그룹이 없습니다.")

            with mv2:
                if st.button("찜 해제 (삭제)", key="tab5_remove_btn", type="secondary"):
                    db.remove_watchlist_item(_from_gid, _move_code)
                    st.success("찜을 해제했습니다.")
                    st.rerun()

        # ---- 엑셀 내보내기 ---- #
        st.divider()
        _export_cols = [c for c in display_df.columns if c not in ("색상", "_group_id")]
        export_csv = display_df[_export_cols].to_csv(index=False).encode("utf-8-sig")
        export_label = f"찜목록_{selected_group_label}" if sel_group_id else "찜목록_전체"
        st.download_button(
            label="Excel(CSV) 내보내기",
            data=export_csv,
            file_name=f"{export_label}_{datetime.now().strftime('%Y%m%d')}.csv",
            mime="text/csv",
            key="tab5_export_csv",
        )
