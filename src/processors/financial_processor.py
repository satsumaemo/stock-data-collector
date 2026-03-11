"""재무제표 데이터 가공 모듈.

DART에서 수집한 재무 데이터를 정제하고 주요 재무 비율을 계산한다.
"""

from __future__ import annotations

import pandas as pd

from src.utils.logger import get_logger

logger = get_logger(__name__)


def calc_debt_ratio(total_liabilities: float | None, total_equity: float | None) -> float | None:
    """부채비율을 계산한다 (부채총계 / 자본총계 × 100)."""
    if not total_equity or total_equity == 0 or total_liabilities is None:
        return None
    return round(total_liabilities / total_equity * 100, 2)


def calc_operating_margin(operating_income: float | None, revenue: float | None) -> float | None:
    """영업이익률을 계산한다 (영업이익 / 매출액 × 100)."""
    if not revenue or revenue == 0 or operating_income is None:
        return None
    return round(operating_income / revenue * 100, 2)


def calc_net_margin(net_income: float | None, revenue: float | None) -> float | None:
    """순이익률을 계산한다 (당기순이익 / 매출액 × 100)."""
    if not revenue or revenue == 0 or net_income is None:
        return None
    return round(net_income / revenue * 100, 2)


def calc_roe(net_income: float | None, total_equity: float | None) -> float | None:
    """ROE를 계산한다 (당기순이익 / 자본총계 × 100)."""
    if not total_equity or total_equity == 0 or net_income is None:
        return None
    return round(net_income / total_equity * 100, 2)


def calc_roa(net_income: float | None, total_assets: float | None) -> float | None:
    """ROA를 계산한다 (당기순이익 / 자산총계 × 100)."""
    if not total_assets or total_assets == 0 or net_income is None:
        return None
    return round(net_income / total_assets * 100, 2)


def calculate_financial_ratios(metrics: dict) -> dict:
    """주요 재무지표 딕셔너리에 비율을 추가한다.

    Args:
        metrics: ``get_key_metrics`` 등에서 반환된 재무 데이터 딕셔너리.
            필요 키: ``매출액``, ``영업이익``, ``당기순이익``, ``자산총계``,
            ``부채총계``, ``자본총계``

    Returns:
        비율 지표가 추가된 딕셔너리.
    """
    revenue = metrics.get("매출액")
    operating_income = metrics.get("영업이익")
    net_income = metrics.get("당기순이익")
    total_assets = metrics.get("자산총계")
    total_liabilities = metrics.get("부채총계")
    total_equity = metrics.get("자본총계")

    result = dict(metrics)
    result["부채비율"] = calc_debt_ratio(total_liabilities, total_equity)
    result["영업이익률"] = calc_operating_margin(operating_income, revenue)
    result["순이익률"] = calc_net_margin(net_income, revenue)
    result["ROE"] = calc_roe(net_income, total_equity)
    result["ROA"] = calc_roa(net_income, total_assets)

    logger.info(
        "재무비율 계산 완료: 부채비율=%s, ROE=%s, ROA=%s",
        result.get("부채비율"), result.get("ROE"), result.get("ROA"),
    )
    return result


def calculate_growth_rates(history_df: pd.DataFrame) -> pd.DataFrame:
    """다중 연도 재무 데이터에서 전년 대비 성장률을 계산한다.

    Args:
        history_df: ``get_financial_history`` 에서 반환된 피벗 DataFrame.
            계정명(행) × 연도(컬럼) 구조.

    Returns:
        성장률 컬럼이 추가된 DataFrame.
    """
    if history_df.empty or "계정명" not in history_df.columns:
        logger.warning("성장률 계산 실패: 데이터 부족")
        return history_df

    result = history_df.copy()
    year_cols = [c for c in result.columns if c != "계정명" and str(c).isdigit()]
    year_cols = sorted(year_cols)

    for i in range(1, len(year_cols)):
        prev_year = year_cols[i - 1]
        curr_year = year_cols[i]
        growth_col = f"{curr_year}_성장률"
        result[growth_col] = None

        for idx in result.index:
            prev_val = result.at[idx, prev_year]
            curr_val = result.at[idx, curr_year]
            if pd.notna(prev_val) and pd.notna(curr_val) and prev_val != 0:
                result.at[idx, growth_col] = round((curr_val - prev_val) / abs(prev_val) * 100, 2)

    logger.info("성장률 계산 완료: %d개 연도 비교", len(year_cols) - 1 if len(year_cols) > 1 else 0)
    return result


def process_financial_data(metrics: dict, history_df: pd.DataFrame | None = None) -> dict:
    """재무 데이터를 종합 가공한다.

    Args:
        metrics: 주요 재무지표 딕셔너리.
        history_df: 다중 연도 재무 DataFrame (선택).

    Returns:
        가공된 결과 딕셔너리 (``ratios``, ``history`` 키 포함).
    """
    ratios = calculate_financial_ratios(metrics)

    result = {"ratios": ratios}
    if history_df is not None and not history_df.empty:
        result["history"] = calculate_growth_rates(history_df)

    logger.info("재무 데이터 가공 완료")
    return result
