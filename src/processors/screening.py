"""종목 스크리닝(필터링) 모듈.

사용자 정의 조건에 따라 종목을 필터링하고 순위를 매긴다.
ConditionGroup으로 AND/OR 복합 조건을 지원하고,
KIS 시세 + DART 재무 데이터를 병합한 통합 필터링을 제공한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

import pandas as pd

from src.utils.logger import get_logger

logger = get_logger(__name__)


@dataclass
class ScreeningCondition:
    """스크리닝 조건을 정의한다.

    Args:
        column: 대상 컬럼명.
        operator: 비교 연산자 (``">"``, ``"<"``, ``">="``, ``"<="``, ``"=="``, ``"!="``, ``"between"``).
        value: 비교 값. ``between``일 때 ``(min, max)`` 튜플.
        label: 조건 설명 (로깅용).
    """

    column: str
    operator: str
    value: float | int | tuple[float, float] | str
    label: str = ""

    def __post_init__(self) -> None:
        if not self.label:
            self.label = f"{self.column} {self.operator} {self.value}"


class Screener:
    """조건 기반 종목 스크리닝 엔진.

    조건을 하나씩 추가한 뒤 ``apply()``로 DataFrame을 필터링한다.

    Example::

        screener = Screener()
        screener.add_condition("ROE", ">=", 10)
        screener.add_condition("부채비율", "<=", 200)
        result = screener.apply(df)
    """

    def __init__(self) -> None:
        self.conditions: list[ScreeningCondition] = []

    def add_condition(
        self,
        column: str,
        operator: str,
        value: float | int | tuple[float, float] | str,
        label: str = "",
    ) -> Screener:
        """스크리닝 조건을 추가한다.

        Args:
            column: 대상 컬럼명.
            operator: 비교 연산자.
            value: 비교 값.
            label: 조건 설명.

        Returns:
            self (체이닝 지원).
        """
        cond = ScreeningCondition(column=column, operator=operator, value=value, label=label)
        self.conditions.append(cond)
        logger.debug("스크리닝 조건 추가: %s", cond.label)
        return self

    def clear(self) -> None:
        """모든 조건을 제거한다."""
        self.conditions.clear()
        logger.debug("스크리닝 조건 초기화")

    def apply(self, df: pd.DataFrame) -> pd.DataFrame:
        """DataFrame에 모든 조건을 순차적으로 적용한다.

        Args:
            df: 필터링 대상 DataFrame.

        Returns:
            조건을 만족하는 행만 포함된 DataFrame.
        """
        if df.empty:
            logger.warning("빈 DataFrame: 스크리닝 건너뜀")
            return df

        result = df.copy()
        initial_count = len(result)

        for cond in self.conditions:
            if cond.column not in result.columns:
                logger.warning("스크리닝 건너뜀: '%s' 컬럼 없음", cond.column)
                continue

            before = len(result)
            mask = _apply_condition(result, cond)
            if mask is not None:
                result = result[mask].reset_index(drop=True)
                logger.info(
                    "조건 적용 [%s]: %d → %d건",
                    cond.label, before, len(result),
                )

        logger.info("스크리닝 완료: %d → %d건 (%d개 조건)", initial_count, len(result), len(self.conditions))
        return result


def _apply_condition(df: pd.DataFrame, cond: ScreeningCondition) -> pd.Series | None:
    """단일 조건에 대한 불리언 마스크를 반환한다."""
    col = df[cond.column]
    op = cond.operator
    val = cond.value

    if op == ">":
        return col > val
    elif op == ">=":
        return col >= val
    elif op == "<":
        return col < val
    elif op == "<=":
        return col <= val
    elif op == "==":
        return col == val
    elif op == "!=":
        return col != val
    elif op == "between":
        if isinstance(val, (list, tuple)) and len(val) == 2:
            return (col >= val[0]) & (col <= val[1])
        logger.warning("between 연산자에 (min, max) 튜플이 필요합니다: %s", val)
        return None
    else:
        logger.warning("지원하지 않는 연산자: %s", op)
        return None


# ------------------------------------------------------------------ #
#  프리셋 조건
# ------------------------------------------------------------------ #

def preset_low_per(max_per: float = 10.0) -> Screener:
    """저PER 종목 스크리닝 프리셋.

    Args:
        max_per: PER 상한값.

    Returns:
        조건이 설정된 Screener 인스턴스.
    """
    s = Screener()
    s.add_condition("PER", ">", 0, label=f"PER > 0 (흑자)")
    s.add_condition("PER", "<=", max_per, label=f"PER ≤ {max_per}")
    logger.info("프리셋 적용: 저PER (≤ %s)", max_per)
    return s


def preset_high_roe(min_roe: float = 15.0) -> Screener:
    """고ROE 종목 스크리닝 프리셋.

    Args:
        min_roe: ROE 하한값.

    Returns:
        조건이 설정된 Screener 인스턴스.
    """
    s = Screener()
    s.add_condition("ROE", ">=", min_roe, label=f"ROE ≥ {min_roe}%")
    logger.info("프리셋 적용: 고ROE (≥ %s%%)", min_roe)
    return s


def preset_market_cap_range(
    min_cap: float | None = None,
    max_cap: float | None = None,
) -> Screener:
    """시가총액 범위 스크리닝 프리셋.

    Args:
        min_cap: 시가총액 하한 (원).
        max_cap: 시가총액 상한 (원).

    Returns:
        조건이 설정된 Screener 인스턴스.
    """
    s = Screener()
    if min_cap is not None:
        s.add_condition("시가총액", ">=", min_cap, label=f"시가총액 ≥ {min_cap:,.0f}")
    if max_cap is not None:
        s.add_condition("시가총액", "<=", max_cap, label=f"시가총액 ≤ {max_cap:,.0f}")
    logger.info("프리셋 적용: 시가총액 범위 (%s ~ %s)", min_cap, max_cap)
    return s


def preset_volume_minimum(min_volume: int = 100_000) -> Screener:
    """최소 거래량 스크리닝 프리셋.

    Args:
        min_volume: 최소 거래량.

    Returns:
        조건이 설정된 Screener 인스턴스.
    """
    s = Screener()
    s.add_condition("거래량", ">=", min_volume, label=f"거래량 ≥ {min_volume:,}")
    logger.info("프리셋 적용: 최소 거래량 (≥ %s)", f"{min_volume:,}")
    return s


# ================================================================== #
#  복합 조건 (AND/OR) — ConditionGroup
# ================================================================== #

@dataclass
class ConditionGroup:
    """AND/OR 논리 연산자로 묶인 조건 그룹.

    조건 또는 하위 그룹을 중첩할 수 있다.

    Example::

        group = ConditionGroup("AND", [
            ScreeningCondition("PER", "<", 10),
            ConditionGroup("OR", [
                ScreeningCondition("ROE", ">=", 15),
                ScreeningCondition("ROA", ">=", 10),
            ]),
        ])
        result = group.apply(df)

    Args:
        logic: ``"AND"`` 또는 ``"OR"``.
        children: ScreeningCondition 또는 ConditionGroup 리스트.
    """

    logic: str  # "AND" or "OR"
    children: list[ScreeningCondition | "ConditionGroup"] = field(default_factory=list)

    def add(self, child: ScreeningCondition | "ConditionGroup") -> "ConditionGroup":
        """조건/그룹을 추가한다."""
        self.children.append(child)
        return self

    def apply(self, df: pd.DataFrame) -> pd.DataFrame:
        """DataFrame에 복합 조건을 적용한다.

        Returns:
            조건을 만족하는 행만 포함된 DataFrame.
        """
        if df.empty or not self.children:
            return df

        masks: list[pd.Series] = []
        for child in self.children:
            if isinstance(child, ConditionGroup):
                # 하위 그룹 → 재귀적으로 마스크 생성
                child_mask = child._get_mask(df)
            else:
                # 단일 조건
                child_mask = _apply_condition(df, child)

            if child_mask is not None:
                masks.append(child_mask)

        if not masks:
            return df

        combined = masks[0]
        for m in masks[1:]:
            if self.logic.upper() == "AND":
                combined = combined & m
            else:
                combined = combined | m

        result = df[combined].reset_index(drop=True)
        logger.info("ConditionGroup(%s) 적용: %d → %d건",
                     self.logic, len(df), len(result))
        return result

    def _get_mask(self, df: pd.DataFrame) -> pd.Series | None:
        """내부용: 조건 그룹의 불리언 마스크를 반환한다."""
        masks: list[pd.Series] = []
        for child in self.children:
            if isinstance(child, ConditionGroup):
                child_mask = child._get_mask(df)
            else:
                if child.column not in df.columns:
                    continue
                child_mask = _apply_condition(df, child)

            if child_mask is not None:
                masks.append(child_mask)

        if not masks:
            return None

        combined = masks[0]
        for m in masks[1:]:
            if self.logic.upper() == "AND":
                combined = combined & m
            else:
                combined = combined | m
        return combined


# ================================================================== #
#  데이터 소스 통합 필터링
# ================================================================== #

def screen_from_db(
    market: str = "ALL",
    conditions: list[ScreeningCondition] | ConditionGroup | None = None,
    top_n: int = 50,
    strategy_name: str = "custom",
) -> pd.DataFrame:
    """DB 데이터만으로 스크리닝한다 (API 호출 없음).

    Args:
        market: 시장 구분 (``"ALL"``, ``"KOSPI"``, ``"KOSDAQ"``).
        conditions: 필터링 조건 리스트 또는 ConditionGroup.
        top_n: 결과 최대 건수.
        strategy_name: 전략명.

    Returns:
        필터링 결과 DataFrame.
    """
    from src.storage.database import DatabaseManager

    db = DatabaseManager()
    market_filter = None if market.upper() == "ALL" else market
    merged = db.get_screening_data(market=market_filter)

    if merged.empty:
        logger.warning("DB에 스크리닝 대상 데이터가 없습니다.")
        return pd.DataFrame()

    # 필터링 적용
    if conditions is not None:
        if isinstance(conditions, ConditionGroup):
            result = conditions.apply(merged)
        else:
            screener = Screener()
            screener.conditions = list(conditions)
            result = screener.apply(merged)
    else:
        result = merged

    result = result.head(top_n).reset_index(drop=True)
    logger.info("DB 스크리닝 완료: %d → %d건 (전략=%s)", len(merged), len(result), strategy_name)
    return result


def screen_overseas_from_db(
    exchange: str | None = None,
    country: str | None = None,
    conditions: list[ScreeningCondition] | ConditionGroup | None = None,
    top_n: int = 50,
    strategy_name: str = "custom",
) -> pd.DataFrame:
    """해외주식 DB 데이터로 스크리닝한다 (API 호출 없음).

    Args:
        exchange: 거래소 필터 (``"NAS"``, ``"NYS"`` 등). None이면 전체.
        country: 국가 필터 (``"US"``, ``"JP"`` 등). None이면 전체.
        conditions: 필터링 조건 리스트 또는 ConditionGroup.
        top_n: 결과 최대 건수.
        strategy_name: 전략명.

    Returns:
        필터링 결과 DataFrame.
    """
    from src.storage.database import DatabaseManager

    db = DatabaseManager()
    merged = db.get_overseas_screening_data(exchange=exchange, country=country)

    if merged.empty:
        logger.warning("해외 DB에 스크리닝 대상 데이터가 없습니다.")
        return pd.DataFrame()

    # 필터링 적용
    if conditions is not None:
        if isinstance(conditions, ConditionGroup):
            result = conditions.apply(merged)
        else:
            screener = Screener()
            screener.conditions = list(conditions)
            result = screener.apply(merged)
    else:
        result = merged

    result = result.head(top_n).reset_index(drop=True)
    logger.info(
        "해외 DB 스크리닝 완료: %d → %d건 (전략=%s)",
        len(merged), len(result), strategy_name,
    )
    return result


def screen_with_financials(
    market: str = "ALL",
    conditions: list[ScreeningCondition] | ConditionGroup | None = None,
    year: str | None = None,
    top_n: int = 50,
    save_to_db: bool = False,
    save_to_excel: bool = False,
    strategy_name: str = "custom",
) -> pd.DataFrame:
    """KIS 시세 + DART 재무 데이터를 병합하여 필터링한다.

    1. KIS에서 시가총액 상위 종목 수집
    2. DART에서 재무지표 수집
    3. 두 데이터를 종목코드로 병합
    4. 조건 필터링 적용
    5. 결과 DataFrame 반환

    Args:
        market: 시장 구분 (``"ALL"``, ``"KOSPI"``, ``"KOSDAQ"``).
        conditions: 필터링 조건 리스트 또는 ConditionGroup. None이면 필터 없음.
        year: 재무제표 연도. None이면 전년도.
        top_n: 시가총액 상위 종목 수.
        save_to_db: True이면 결과를 screening_results 테이블에 저장.
        save_to_excel: True이면 결과를 Excel로 내보내기.
        strategy_name: 전략명 (DB/파일명에 사용).

    Returns:
        필터링 결과 DataFrame.
    """
    from src.collectors.kis_search import KISSearchCollector
    from src.collectors.dart_financial import DARTFinancialCollector

    if year is None:
        year = str(datetime.now().year - 1)

    search = KISSearchCollector()
    dart = DARTFinancialCollector()

    # 1. KIS 시가총액 상위 종목 수집
    logger.info("통합 필터링: 시가총액 상위 %d종목 수집 (시장=%s)", top_n, market)
    price_df = search.get_market_cap_ranking(market=market, top_n=top_n)
    if price_df.empty:
        logger.warning("시가총액 데이터 없음")
        return pd.DataFrame()

    # 2. DART 재무지표 수집
    stock_codes = price_df["종목코드"].tolist()
    logger.info("통합 필터링: %d종목 DART 재무지표 수집 (연도=%s)", len(stock_codes), year)

    fin_rows: list[dict] = []
    for i, code in enumerate(stock_codes):
        try:
            metrics = dart.get_key_metrics(code, year)
            fin_rows.append(metrics)
        except Exception as e:
            logger.debug("종목 %s 재무지표 실패 (건너뜀): %s", code, e)

        # 진행률 로그 (10개마다)
        if (i + 1) % 10 == 0:
            logger.info("재무지표 수집 진행: %d/%d", i + 1, len(stock_codes))

    fin_df = pd.DataFrame(fin_rows) if fin_rows else pd.DataFrame()
    logger.info("재무지표 수집 완료: %d/%d 성공", len(fin_rows), len(stock_codes))

    # 3. 병합
    if not fin_df.empty:
        merged = price_df.merge(fin_df, on="종목코드", how="left", suffixes=("", "_재무"))
    else:
        merged = price_df.copy()

    # 4. 필터링 적용
    if conditions is not None:
        if isinstance(conditions, ConditionGroup):
            result = conditions.apply(merged)
        else:
            screener = Screener()
            screener.conditions = list(conditions)
            result = screener.apply(merged)
    else:
        result = merged

    logger.info("통합 필터링 완료: %d → %d건", len(merged), len(result))

    # 5. 결과 저장
    if save_to_db and not result.empty:
        try:
            from src.storage.database import DatabaseManager
            db = DatabaseManager()
            db.save_screening_results(strategy_name, result)
        except Exception as e:
            logger.error("스크리닝 결과 DB 저장 실패: %s", e)

    if save_to_excel and not result.empty:
        try:
            from src.storage.exporter import export_screening_result
            desc = f"전략: {strategy_name}, 시장: {market}, 연도: {year}"
            export_screening_result(result, desc)
        except Exception as e:
            logger.error("스크리닝 결과 Excel 저장 실패: %s", e)

    return result


# ================================================================== #
#  프리셋 스크리닝 전략
# ================================================================== #

def preset_value_stocks(
    market: str = "ALL",
    top_n: int = 50,
    year: str | None = None,
    save_to_db: bool = False,
    save_to_excel: bool = False,
) -> pd.DataFrame:
    """가치주 필터: PER < 10, PBR < 1, ROE > 10%, 부채비율 < 100%.

    Args:
        market: 시장 구분.
        top_n: 조회 종목 수.
        year: 재무제표 연도.
        save_to_db: DB 저장 여부.
        save_to_excel: Excel 저장 여부.

    Returns:
        가치주 필터링 결과.
    """
    conditions = [
        ScreeningCondition("PER", ">", 0, label="PER > 0 (흑자)"),
        ScreeningCondition("PER", "<", 10, label="PER < 10"),
        ScreeningCondition("PBR", "<", 1, label="PBR < 1"),
        ScreeningCondition("ROE", ">", 10, label="ROE > 10%"),
        ScreeningCondition("부채비율", "<", 100, label="부채비율 < 100%"),
    ]
    logger.info("프리셋 실행: 가치주 (value_stocks)")
    return screen_with_financials(
        market=market, conditions=conditions, year=year,
        top_n=top_n, save_to_db=save_to_db, save_to_excel=save_to_excel,
        strategy_name="value_stocks",
    )


def preset_growth_stocks(
    market: str = "ALL",
    top_n: int = 50,
    year: str | None = None,
    save_to_db: bool = False,
    save_to_excel: bool = False,
) -> pd.DataFrame:
    """성장주 필터: 영업이익률 > 15%.

    매출/영업이익 성장률은 다중 연도 데이터가 필요하므로,
    현재는 영업이익률 기준으로 필터링한다.

    Args:
        market: 시장 구분.
        top_n: 조회 종목 수.
        year: 재무제표 연도.
        save_to_db: DB 저장 여부.
        save_to_excel: Excel 저장 여부.

    Returns:
        성장주 필터링 결과.
    """
    conditions = [
        ScreeningCondition("영업이익률", ">", 15, label="영업이익률 > 15%"),
        ScreeningCondition("ROE", ">", 10, label="ROE > 10%"),
    ]
    logger.info("프리셋 실행: 성장주 (growth_stocks)")
    return screen_with_financials(
        market=market, conditions=conditions, year=year,
        top_n=top_n, save_to_db=save_to_db, save_to_excel=save_to_excel,
        strategy_name="growth_stocks",
    )


def preset_dividend_stocks(
    market: str = "ALL",
    top_n: int = 50,
    year: str | None = None,
    save_to_db: bool = False,
    save_to_excel: bool = False,
) -> pd.DataFrame:
    """배당주 필터: 배당수익률 > 3%.

    Args:
        market: 시장 구분.
        top_n: 조회 종목 수.
        year: 재무제표 연도.
        save_to_db: DB 저장 여부.
        save_to_excel: Excel 저장 여부.

    Returns:
        배당주 필터링 결과.
    """
    # 배당수익률은 DART API에서 직접 제공하지 않을 수 있으므로
    # ROE와 부채비율 중심으로 안정적 배당 후보를 추출
    conditions = [
        ScreeningCondition("ROE", ">", 5, label="ROE > 5%"),
        ScreeningCondition("부채비율", "<", 150, label="부채비율 < 150%"),
    ]
    logger.info("프리셋 실행: 배당주 (dividend_stocks)")
    return screen_with_financials(
        market=market, conditions=conditions, year=year,
        top_n=top_n, save_to_db=save_to_db, save_to_excel=save_to_excel,
        strategy_name="dividend_stocks",
    )


def preset_high_volume(
    market: str = "ALL",
    top_n: int = 50,
    min_change_rate: float = 3.0,
    save_to_db: bool = False,
    save_to_excel: bool = False,
) -> pd.DataFrame:
    """거래 활발 종목: 시가총액 상위 종목 중 등락률 절대값 > N%.

    Args:
        market: 시장 구분.
        top_n: 조회 종목 수.
        min_change_rate: 최소 등락률 (절대값, %).
        save_to_db: DB 저장 여부.
        save_to_excel: Excel 저장 여부.

    Returns:
        거래 활발 종목 필터링 결과.
    """
    from src.collectors.kis_search import KISSearchCollector

    search = KISSearchCollector()
    logger.info("프리셋 실행: 거래 활발 종목 (high_volume)")
    df = search.get_market_cap_ranking(market=market, top_n=top_n)

    if df.empty:
        return df

    # 등락률 컬럼이 있으면 절대값 필터
    if "등락률" in df.columns:
        df["등락률_abs"] = df["등락률"].abs()
        result = df[df["등락률_abs"] >= min_change_rate].reset_index(drop=True)
        result = result.drop(columns=["등락률_abs"])
    else:
        result = df

    logger.info("거래 활발 종목: %d → %d건", len(df), len(result))

    if save_to_db and not result.empty:
        try:
            from src.storage.database import DatabaseManager
            db = DatabaseManager()
            db.save_screening_results("high_volume", result)
        except Exception as e:
            logger.error("스크리닝 결과 DB 저장 실패: %s", e)

    if save_to_excel and not result.empty:
        try:
            from src.storage.exporter import export_screening_result
            export_screening_result(result, f"거래 활발 (등락률 > {min_change_rate}%)")
        except Exception as e:
            logger.error("스크리닝 결과 Excel 저장 실패: %s", e)

    return result
