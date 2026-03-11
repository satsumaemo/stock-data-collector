"""시세 데이터 가공 모듈.

수집된 주가 데이터를 정제하고 이동평균, 수익률 등 기술적 지표를 계산한다.
"""

from __future__ import annotations

import pandas as pd

from src.utils.logger import get_logger

logger = get_logger(__name__)


def add_moving_averages(
    df: pd.DataFrame,
    column: str = "종가",
    windows: list[int] | None = None,
) -> pd.DataFrame:
    """이동평균선을 추가한다.

    Args:
        df: 시세 DataFrame (``날짜``, ``종가`` 등 포함).
        column: 이동평균 계산 대상 컬럼명.
        windows: 이동평균 기간 리스트. 기본값 ``[5, 20, 60, 120]``.

    Returns:
        이동평균 컬럼이 추가된 DataFrame.
    """
    if windows is None:
        windows = [5, 20, 60, 120]

    if column not in df.columns:
        logger.warning("이동평균 계산 실패: '%s' 컬럼 없음", column)
        return df

    result = df.copy()
    for w in windows:
        col_name = f"MA{w}"
        result[col_name] = result[column].rolling(window=w, min_periods=1).mean().round(2)
        logger.debug("이동평균 추가: %s (기간=%d)", col_name, w)

    logger.info("이동평균선 추가 완료: %s", [f"MA{w}" for w in windows])
    return result


def add_daily_returns(
    df: pd.DataFrame,
    column: str = "종가",
) -> pd.DataFrame:
    """일별 수익률을 추가한다.

    Args:
        df: 시세 DataFrame.
        column: 수익률 계산 대상 컬럼명.

    Returns:
        ``일별수익률`` 컬럼이 추가된 DataFrame.
    """
    if column not in df.columns:
        logger.warning("수익률 계산 실패: '%s' 컬럼 없음", column)
        return df

    result = df.copy()
    result["일별수익률"] = result[column].pct_change() * 100
    result["일별수익률"] = result["일별수익률"].round(4)
    logger.info("일별수익률 추가 완료")
    return result


def add_cumulative_returns(
    df: pd.DataFrame,
    column: str = "종가",
) -> pd.DataFrame:
    """누적 수익률을 추가한다.

    Args:
        df: 시세 DataFrame.
        column: 수익률 계산 대상 컬럼명.

    Returns:
        ``누적수익률`` 컬럼이 추가된 DataFrame.
    """
    if column not in df.columns:
        logger.warning("누적수익률 계산 실패: '%s' 컬럼 없음", column)
        return df

    result = df.copy()
    first_val = result[column].iloc[0]
    if first_val and first_val != 0:
        result["누적수익률"] = ((result[column] / first_val) - 1) * 100
        result["누적수익률"] = result["누적수익률"].round(4)
    else:
        result["누적수익률"] = 0.0

    logger.info("누적수익률 추가 완료")
    return result


def normalize_prices(
    df: pd.DataFrame,
    column: str = "종가",
    base: float = 100.0,
) -> pd.DataFrame:
    """가격을 정규화한다 (첫 값 기준 base로 스케일링).

    Args:
        df: 시세 DataFrame.
        column: 정규화 대상 컬럼명.
        base: 기준값. 기본값 100.

    Returns:
        ``정규화가격`` 컬럼이 추가된 DataFrame.
    """
    if column not in df.columns:
        logger.warning("정규화 실패: '%s' 컬럼 없음", column)
        return df

    result = df.copy()
    first_val = result[column].iloc[0]
    if first_val and first_val != 0:
        result["정규화가격"] = (result[column] / first_val * base).round(2)
    else:
        result["정규화가격"] = base

    logger.info("가격 정규화 완료 (base=%s)", base)
    return result


def process_price_data(
    df: pd.DataFrame,
    ma_windows: list[int] | None = None,
) -> pd.DataFrame:
    """시세 데이터에 모든 기술적 지표를 일괄 추가한다.

    Args:
        df: 시세 DataFrame (``날짜``, ``종가`` 등 포함).
        ma_windows: 이동평균 기간 리스트.

    Returns:
        모든 지표가 추가된 DataFrame.
    """
    if df.empty:
        logger.warning("빈 DataFrame: 가공 건너뜀")
        return df

    result = add_moving_averages(df, windows=ma_windows)
    result = add_daily_returns(result)
    result = add_cumulative_returns(result)
    result = normalize_prices(result)

    logger.info("시세 데이터 가공 완료: %d행 × %d열", len(result), len(result.columns))
    return result
