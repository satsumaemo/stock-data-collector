"""SQLAlchemy 기반 데이터베이스 관리 모듈.

SQLite 데이터베이스에 수집 데이터를 저장하고 조회하는 기능을 제공한다.
ORM 모델 정의, 세션 관리, upsert 저장, 조회를 포함한다.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Generator

import pandas as pd
from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    Text,
    UniqueConstraint,
    create_engine,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from src import PROJECT_ROOT, settings
from src.utils.logger import get_logger

logger = get_logger(__name__)

# DB 파일 경로
_DB_PATH = PROJECT_ROOT / settings.get("storage", {}).get("database_path", "data/stock_data.db")


# ================================================================== #
#  ORM 모델 정의
# ================================================================== #

class Base(DeclarativeBase):
    """SQLAlchemy ORM 기반 클래스."""
    pass


class Stock(Base):
    """종목 마스터 테이블."""

    __tablename__ = "stocks"

    stock_code = Column(Text, primary_key=True, comment="종목코드 6자리")
    stock_name = Column(Text, nullable=False, comment="종목명")
    market = Column(Text, comment="시장 (KOSPI/KOSDAQ)")
    sector = Column(Text, comment="업종")
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class DailyPrice(Base):
    """일봉 시세 테이블."""

    __tablename__ = "daily_prices"

    id = Column(Integer, primary_key=True, autoincrement=True)
    stock_code = Column(Text, ForeignKey("stocks.stock_code"), nullable=False)
    trade_date = Column(Text, nullable=False, comment="거래일 (YYYY-MM-DD)")
    open_price = Column(Integer, comment="시가")
    high_price = Column(Integer, comment="고가")
    low_price = Column(Integer, comment="저가")
    close_price = Column(Integer, comment="종가")
    volume = Column(BigInteger, comment="거래량")
    change_rate = Column(Float, comment="등락률")
    created_at = Column(DateTime, default=datetime.now)

    __table_args__ = (
        UniqueConstraint("stock_code", "trade_date", name="uq_daily_price"),
    )


class FinancialStatement(Base):
    """재무제표 테이블."""

    __tablename__ = "financial_statements"

    id = Column(Integer, primary_key=True, autoincrement=True)
    stock_code = Column(Text, ForeignKey("stocks.stock_code"), nullable=False)
    fiscal_year = Column(Text, nullable=False, comment="사업연도")
    report_type = Column(Text, comment="보고서코드 (11011=사업보고서)")
    fs_div = Column(Text, comment="연결/개별 (CFS/OFS)")
    sj_div = Column(Text, comment="재무제표유형 (BS/IS/CF/CIS)")
    account_name = Column(Text, comment="계정과목명")
    amount = Column(BigInteger, comment="금액 (원)")
    created_at = Column(DateTime, default=datetime.now)

    __table_args__ = (
        UniqueConstraint(
            "stock_code", "fiscal_year", "report_type", "fs_div",
            "sj_div", "account_name",
            name="uq_financial_stmt_v2",
        ),
    )


class FinancialMetric(Base):
    """재무지표 테이블."""

    __tablename__ = "financial_metrics"

    id = Column(Integer, primary_key=True, autoincrement=True)
    stock_code = Column(Text, ForeignKey("stocks.stock_code"), nullable=False)
    fiscal_year = Column(Text, nullable=False)
    per = Column(Float)
    pbr = Column(Float)
    roe = Column(Float)
    eps = Column(Float)
    bps = Column(Float)
    dividend_yield = Column(Float)
    debt_ratio = Column(Float, comment="부채비율")
    operating_margin = Column(Float, comment="영업이익률")
    net_margin = Column(Float, comment="순이익률")
    roa = Column(Float)
    created_at = Column(DateTime, default=datetime.now)

    __table_args__ = (
        UniqueConstraint("stock_code", "fiscal_year", name="uq_financial_metric"),
    )


class ScreeningResult(Base):
    """스크리닝 결과 테이블."""

    __tablename__ = "screening_results"

    id = Column(Integer, primary_key=True, autoincrement=True)
    strategy_name = Column(Text, nullable=False, comment="전략명")
    run_date = Column(Text, nullable=False, comment="실행일 (YYYY-MM-DD)")
    stock_code = Column(Text, nullable=False, comment="종목코드")
    stock_name = Column(Text, comment="종목명")
    current_price = Column(Integer, comment="현재가")
    market_cap = Column(BigInteger, comment="시가총액")
    per = Column(Float)
    pbr = Column(Float)
    roe = Column(Float)
    volume = Column(BigInteger, comment="거래량")
    change_rate = Column(Float, comment="등락률")
    debt_ratio = Column(Float, comment="부채비율")
    operating_margin = Column(Float, comment="영업이익률")
    created_at = Column(DateTime, default=datetime.now)


class OverseasStock(Base):
    """해외 종목 마스터 테이블."""

    __tablename__ = "overseas_stocks"

    stock_code = Column(Text, nullable=False, comment="거래소 내 종목코드")
    exchange = Column(Text, nullable=False, comment="거래소코드 (NAS/NYS/TSE/SHS/SZS/HKS/B3)")
    stock_name = Column(Text, comment="종목명")
    yfinance_ticker = Column(Text, comment="yfinance용 티커 (예: AAPL, 7203.T)")
    country = Column(Text, comment="국가코드 (US/JP/CN/HK/BR)")
    currency = Column(Text, comment="통화코드 (USD/JPY/CNY/HKD/BRL)")
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    __table_args__ = (
        UniqueConstraint("stock_code", "exchange", name="uq_overseas_stock"),
        {"sqlite_autoincrement": False},
    )
    # 복합 PK를 SQLite에서 사용하기 위해 id 추가
    id = Column(Integer, primary_key=True, autoincrement=True)


class OverseasDailyPrice(Base):
    """해외 일봉 시세 테이블."""

    __tablename__ = "overseas_daily_prices"

    id = Column(Integer, primary_key=True, autoincrement=True)
    stock_code = Column(Text, nullable=False, comment="종목코드")
    exchange = Column(Text, nullable=False, comment="거래소코드")
    trade_date = Column(Text, nullable=False, comment="거래일 (YYYY-MM-DD)")
    open_price = Column(Float, comment="시가")
    high_price = Column(Float, comment="고가")
    low_price = Column(Float, comment="저가")
    close_price = Column(Float, comment="종가")
    volume = Column(BigInteger, comment="거래량")
    created_at = Column(DateTime, default=datetime.now)

    __table_args__ = (
        UniqueConstraint("stock_code", "exchange", "trade_date", name="uq_overseas_daily"),
    )


class OverseasFinancialMetric(Base):
    """해외 재무지표 테이블."""

    __tablename__ = "overseas_financial_metrics"

    id = Column(Integer, primary_key=True, autoincrement=True)
    stock_code = Column(Text, nullable=False, comment="종목코드")
    exchange = Column(Text, nullable=False, comment="거래소코드")
    fiscal_year = Column(Text, nullable=False, comment="회계연도")
    per = Column(Float)
    pbr = Column(Float)
    eps = Column(Float)
    bps = Column(Float)
    roe = Column(Float)
    roa = Column(Float)
    operating_margin = Column(Float, comment="영업이익률")
    debt_ratio = Column(Float, comment="부채비율")
    market_cap = Column(BigInteger, comment="시가총액")
    dividend_yield = Column(Float, comment="배당수익률")
    data_source = Column(Text, comment="데이터 소스 (yfinance/kis)")
    created_at = Column(DateTime, default=datetime.now)

    __table_args__ = (
        UniqueConstraint(
            "stock_code", "exchange", "fiscal_year",
            name="uq_overseas_financial",
        ),
    )


class WatchlistGroup(Base):
    """찜목록 그룹 테이블."""

    __tablename__ = "watchlist_groups"

    id = Column(Integer, primary_key=True, autoincrement=True)
    group_name = Column(Text, nullable=False, unique=True, comment="그룹명")
    description = Column(Text, comment="그룹 설명")
    color = Column(Text, comment="그룹 구분 색상 (hex)")
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class WatchlistItem(Base):
    """찜목록 종목 테이블."""

    __tablename__ = "watchlist_items"

    id = Column(Integer, primary_key=True, autoincrement=True)
    group_id = Column(Integer, ForeignKey("watchlist_groups.id"), nullable=False)
    stock_code = Column(Text, nullable=False, comment="종목코드")
    memo = Column(Text, comment="종목별 메모")
    added_price = Column(Float, comment="찜한 시점의 주가")
    added_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    __table_args__ = (
        UniqueConstraint("group_id", "stock_code", name="uq_watchlist_item"),
    )


# ================================================================== #
#  DatabaseManager
# ================================================================== #

class DatabaseManager:
    """SQLite 데이터베이스 관리자.

    앱 시작 시 테이블 자동 생성, 세션 관리, 데이터 저장/조회를 담당한다.

    Args:
        db_path: SQLite 파일 경로. None이면 설정 파일의 기본값 사용.
    """

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path else _DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

        self.engine = create_engine(
            f"sqlite:///{self.db_path}",
            echo=False,
            connect_args={"check_same_thread": False},
        )
        self._SessionFactory = sessionmaker(bind=self.engine)

        # 스키마 마이그레이션 (기존 DB 호환)
        self._migrate_schema()

        # 테이블 자동 생성
        Base.metadata.create_all(self.engine)

        # 찜목록 기본 그룹 생성
        self.create_default_watchlist_groups()

        # 해외주식 인덱스 생성
        self._create_overseas_indexes()

        logger.info("DB 초기화 완료: %s", self.db_path)

    def _create_overseas_indexes(self) -> None:
        """해외주식 관련 인덱스를 생성한다."""
        indexes = [
            "CREATE INDEX IF NOT EXISTS idx_ov_stock_exchange ON overseas_stocks(exchange)",
            "CREATE INDEX IF NOT EXISTS idx_ov_stock_country ON overseas_stocks(country)",
            "CREATE INDEX IF NOT EXISTS idx_ov_fin_exchange ON overseas_financial_metrics(exchange)",
            "CREATE INDEX IF NOT EXISTS idx_ov_fin_created ON overseas_financial_metrics(created_at)",
        ]
        with self.engine.connect() as conn:
            for idx_sql in indexes:
                try:
                    conn.execute(text(idx_sql))
                except Exception:
                    pass
            conn.commit()

    def _migrate_schema(self) -> None:
        """기존 DB 스키마를 최신 모델에 맞게 마이그레이션한다."""
        with self.engine.connect() as conn:
            # financial_statements 테이블 존재 여부 확인
            tbl = conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table' AND name='financial_statements'")
            ).fetchone()
            if not tbl:
                return  # 테이블 없으면 create_all에서 생성됨

            result = conn.execute(text("PRAGMA table_info(financial_statements)"))
            columns = [row[1] for row in result]

            if "sj_div" not in columns:
                logger.info("financial_statements 마이그레이션: sj_div 컬럼 추가 + 제약조건 갱신")
                conn.execute(text(
                    "CREATE TABLE IF NOT EXISTS _fs_new ("
                    "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
                    "  stock_code TEXT NOT NULL REFERENCES stocks(stock_code),"
                    "  fiscal_year TEXT NOT NULL,"
                    "  report_type TEXT,"
                    "  fs_div TEXT,"
                    "  sj_div TEXT,"
                    "  account_name TEXT,"
                    "  amount BIGINT,"
                    "  created_at DATETIME,"
                    "  UNIQUE(stock_code, fiscal_year, report_type, fs_div, sj_div, account_name)"
                    ")"
                ))
                conn.execute(text(
                    "INSERT OR IGNORE INTO _fs_new"
                    "  (id, stock_code, fiscal_year, report_type, fs_div, sj_div,"
                    "   account_name, amount, created_at) "
                    "SELECT id, stock_code, fiscal_year, report_type, fs_div, NULL,"
                    "  account_name, amount, created_at "
                    "FROM financial_statements"
                ))
                conn.execute(text("DROP TABLE financial_statements"))
                conn.execute(text("ALTER TABLE _fs_new RENAME TO financial_statements"))
                conn.commit()
                logger.info("financial_statements 마이그레이션 완료")

    @contextmanager
    def get_session(self) -> Generator[Session, None, None]:
        """세션 컨텍스트 매니저.

        Example::

            with db.get_session() as session:
                session.add(record)
        """
        session = self._SessionFactory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    # ------------------------------------------------------------------ #
    #  저장 함수
    # ------------------------------------------------------------------ #

    def save_stock_info(self, df: pd.DataFrame) -> int:
        """종목 마스터 정보를 저장한다 (upsert).

        Args:
            df: ``종목코드``, ``종목명`` 컬럼이 필요하다.
                선택 컬럼: ``시장``, ``업종``.

        Returns:
            저장된 건수.
        """
        if df.empty:
            return 0

        count = 0
        with self.get_session() as session:
            for _, row in df.iterrows():
                code = str(row.get("종목코드", "")).strip()
                name = str(row.get("종목명", "")).strip()
                if not code or not name:
                    continue

                existing = session.get(Stock, code)
                if existing:
                    existing.stock_name = name
                    existing.market = row.get("시장") or existing.market
                    existing.sector = row.get("업종") or existing.sector
                    existing.updated_at = datetime.now()
                else:
                    session.add(Stock(
                        stock_code=code,
                        stock_name=name,
                        market=row.get("시장"),
                        sector=row.get("업종"),
                    ))
                count += 1

        logger.info("종목 마스터 저장: %d건", count)
        return count

    def save_daily_prices(self, stock_code: str, df: pd.DataFrame) -> int:
        """일봉 시세를 저장한다 (upsert).

        Args:
            stock_code: 종목코드.
            df: ``날짜``, ``시가``, ``고가``, ``저가``, ``종가``, ``거래량`` 컬럼 DataFrame.

        Returns:
            저장된 건수.
        """
        if df.empty:
            return 0

        self._ensure_stock_exists(stock_code)

        rows_data = []
        for _, row in df.iterrows():
            date_val = row.get("날짜")
            if date_val is None:
                continue
            if hasattr(date_val, "strftime"):
                date_str = date_val.strftime("%Y-%m-%d")
            else:
                date_str = str(date_val)[:10]

            rows_data.append({
                "stock_code": stock_code,
                "trade_date": date_str,
                "open_price": _to_int(row.get("시가")),
                "high_price": _to_int(row.get("고가")),
                "low_price": _to_int(row.get("저가")),
                "close_price": _to_int(row.get("종가")),
                "volume": _to_int(row.get("거래량")),
                "change_rate": _to_float(row.get("등락률")),
            })

        count = self._upsert_daily_prices(rows_data)
        logger.info("일봉 저장: %s %d건", stock_code, count)
        return count

    def _upsert_daily_prices(self, rows: list[dict]) -> int:
        """일봉 데이터를 배치 upsert 한다."""
        if not rows:
            return 0

        with self.get_session() as session:
            for batch_start in range(0, len(rows), 1000):
                batch = rows[batch_start:batch_start + 1000]
                for row in batch:
                    session.execute(
                        text(
                            "INSERT INTO daily_prices "
                            "(stock_code, trade_date, open_price, high_price, low_price, "
                            "close_price, volume, change_rate, created_at) "
                            "VALUES (:stock_code, :trade_date, :open_price, :high_price, "
                            ":low_price, :close_price, :volume, :change_rate, :created_at) "
                            "ON CONFLICT(stock_code, trade_date) DO UPDATE SET "
                            "open_price=excluded.open_price, high_price=excluded.high_price, "
                            "low_price=excluded.low_price, close_price=excluded.close_price, "
                            "volume=excluded.volume, change_rate=excluded.change_rate"
                        ),
                        {**row, "created_at": datetime.now()},
                    )
        return len(rows)

    def save_financial_statements(self, stock_code: str, df: pd.DataFrame) -> int:
        """재무제표를 저장한다 (upsert).

        Args:
            stock_code: 종목코드.
            df: ``get_financial_statement`` 반환 DataFrame.
                필요 컬럼: ``계정명``, ``당기금액``.
                선택 컬럼: ``재무제표구분``, ``fiscal_year``, ``report_type``, ``fs_div``.

        Returns:
            저장된 건수.
        """
        if df.empty:
            return 0

        self._ensure_stock_exists(stock_code)

        rows_data = []
        for _, row in df.iterrows():
            account_name = row.get("계정명", "")
            if not account_name:
                continue

            amount = row.get("당기금액")
            if pd.isna(amount) if amount is not None else True:
                amount = None
            else:
                amount = int(amount)

            # sj_div: 재무제표유형 (BS/IS/CF/CIS)
            # DART API 응답에서 sj_div → 재무제표구분으로 rename 된 컬럼
            sj_div = row.get("sj_div", row.get("재무제표구분", ""))
            # fs_div: 연결/개별 (CFS/OFS) — 명시적으로 설정된 값 우선
            fs_div = row.get("fs_div", "CFS")
            # fs_div에 BS/IS 등이 잘못 들어온 경우 보정
            if fs_div in ("BS", "IS", "CF", "CIS") and not sj_div:
                sj_div = fs_div
                fs_div = "CFS"

            rows_data.append({
                "stock_code": stock_code,
                "fiscal_year": str(row.get("fiscal_year", row.get("bsns_year", ""))),
                "report_type": str(row.get("report_type", row.get("reprt_code", "11011"))),
                "fs_div": str(fs_div),
                "sj_div": str(sj_div) if sj_div else None,
                "account_name": account_name,
                "amount": amount,
            })

        count = self._upsert_financial_statements(rows_data)
        logger.info("재무제표 저장: %s %d건", stock_code, count)
        return count

    def _upsert_financial_statements(self, rows: list[dict]) -> int:
        """재무제표를 배치 upsert 한다."""
        if not rows:
            return 0

        with self.get_session() as session:
            for batch_start in range(0, len(rows), 1000):
                batch = rows[batch_start:batch_start + 1000]
                for row in batch:
                    session.execute(
                        text(
                            "INSERT INTO financial_statements "
                            "(stock_code, fiscal_year, report_type, fs_div, sj_div, "
                            "account_name, amount, created_at) "
                            "VALUES (:stock_code, :fiscal_year, :report_type, :fs_div, "
                            ":sj_div, :account_name, :amount, :created_at) "
                            "ON CONFLICT(stock_code, fiscal_year, report_type, fs_div, "
                            "sj_div, account_name) DO UPDATE SET amount=excluded.amount"
                        ),
                        {**row, "created_at": datetime.now()},
                    )
        return len(rows)

    def save_financial_metrics(self, stock_code: str, metrics: dict) -> int:
        """재무지표를 저장한다 (upsert).

        Args:
            stock_code: 종목코드.
            metrics: ``get_key_metrics`` 에서 반환된 딕셔너리.

        Returns:
            저장된 건수 (0 또는 1).
        """
        fiscal_year = str(metrics.get("연도", ""))
        if not fiscal_year:
            return 0

        self._ensure_stock_exists(stock_code)

        with self.get_session() as session:
            session.execute(
                text(
                    "INSERT INTO financial_metrics "
                    "(stock_code, fiscal_year, per, pbr, roe, eps, bps, "
                    "dividend_yield, debt_ratio, operating_margin, net_margin, roa, "
                    "created_at) "
                    "VALUES (:stock_code, :fiscal_year, :per, :pbr, :roe, :eps, :bps, "
                    ":dividend_yield, :debt_ratio, :operating_margin, :net_margin, :roa, "
                    ":created_at) "
                    "ON CONFLICT(stock_code, fiscal_year) DO UPDATE SET "
                    "per=excluded.per, pbr=excluded.pbr, roe=excluded.roe, "
                    "eps=excluded.eps, bps=excluded.bps, "
                    "dividend_yield=excluded.dividend_yield, "
                    "debt_ratio=excluded.debt_ratio, "
                    "operating_margin=excluded.operating_margin, "
                    "net_margin=excluded.net_margin, roa=excluded.roa"
                ),
                {
                    "stock_code": stock_code,
                    "fiscal_year": fiscal_year,
                    "per": _to_float(metrics.get("PER")),
                    "pbr": _to_float(metrics.get("PBR")),
                    "roe": _to_float(metrics.get("ROE")),
                    "eps": _to_float(metrics.get("EPS")),
                    "bps": _to_float(metrics.get("BPS")),
                    "dividend_yield": _to_float(metrics.get("배당수익률")),
                    "debt_ratio": _to_float(metrics.get("부채비율")),
                    "operating_margin": _to_float(metrics.get("영업이익률")),
                    "net_margin": _to_float(metrics.get("순이익률")),
                    "roa": _to_float(metrics.get("ROA")),
                    "created_at": datetime.now(),
                },
            )

        logger.info("재무지표 저장: %s %s", stock_code, fiscal_year)
        return 1

    def update_kis_metrics(
        self, stock_code: str, fiscal_year: str, metrics: dict,
    ) -> int:
        """KIS API에서 가져온 시세 기반 지표만 업데이트한다.

        PER, PBR, EPS, BPS, 배당수익률만 갱신하며,
        DART에서 수집한 ROE, ROA, 부채비율, 영업이익률, 순이익률은
        기존 값을 보존한다.

        financial_metrics 행이 없으면 INSERT 한다.

        Args:
            stock_code: 종목코드.
            fiscal_year: 사업연도.
            metrics: ``get_price_metrics`` 반환 딕셔너리.

        Returns:
            저장된 건수 (0 또는 1).
        """
        per = _to_float(metrics.get("PER"))
        pbr = _to_float(metrics.get("PBR"))
        eps = _to_float(metrics.get("EPS"))
        bps = _to_float(metrics.get("BPS"))
        dividend_yield = _to_float(metrics.get("배당수익률"))

        # 유효한 값이 하나도 없으면 저장하지 않는다
        if all(v is None for v in (per, pbr, eps, bps, dividend_yield)):
            return 0

        self._ensure_stock_exists(stock_code)

        # 종목명이 있으면 stocks 테이블도 업데이트
        stock_name = metrics.get("종목명", "")
        if stock_name:
            with self.get_session() as session:
                session.execute(
                    text(
                        "UPDATE stocks SET stock_name = :name, updated_at = :now "
                        "WHERE stock_code = :code AND (stock_name LIKE '종목_%' OR stock_name = '')"
                    ),
                    {"name": stock_name, "code": stock_code, "now": datetime.now()},
                )

        with self.get_session() as session:
            session.execute(
                text(
                    "INSERT INTO financial_metrics "
                    "(stock_code, fiscal_year, per, pbr, eps, bps, dividend_yield, created_at) "
                    "VALUES (:stock_code, :fiscal_year, :per, :pbr, :eps, :bps, "
                    ":dividend_yield, :created_at) "
                    "ON CONFLICT(stock_code, fiscal_year) DO UPDATE SET "
                    "per = COALESCE(excluded.per, financial_metrics.per), "
                    "pbr = COALESCE(excluded.pbr, financial_metrics.pbr), "
                    "eps = COALESCE(excluded.eps, financial_metrics.eps), "
                    "bps = COALESCE(excluded.bps, financial_metrics.bps), "
                    "dividend_yield = COALESCE(excluded.dividend_yield, financial_metrics.dividend_yield)"
                ),
                {
                    "stock_code": stock_code,
                    "fiscal_year": fiscal_year,
                    "per": per,
                    "pbr": pbr,
                    "eps": eps,
                    "bps": bps,
                    "dividend_yield": dividend_yield,
                    "created_at": datetime.now(),
                },
            )

        logger.debug("KIS 시세지표 저장: %s %s", stock_code, fiscal_year)
        return 1

    # ------------------------------------------------------------------ #
    #  조회 함수
    # ------------------------------------------------------------------ #

    def get_all_stocks(self) -> pd.DataFrame:
        """전체 종목 리스트를 조회한다."""
        df = pd.read_sql("SELECT * FROM stocks ORDER BY stock_code", self.engine)
        logger.info("종목 조회: %d건", len(df))
        return df

    def get_daily_prices(
        self,
        stock_code: str,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> pd.DataFrame:
        """일봉 시세를 조회한다.

        Args:
            stock_code: 종목코드.
            start_date: 시작일 (``"YYYY-MM-DD"``). None이면 전체.
            end_date: 종료일. None이면 전체.

        Returns:
            일봉 시세 DataFrame.
        """
        query = "SELECT * FROM daily_prices WHERE stock_code = :code"
        params: dict = {"code": stock_code}

        if start_date:
            query += " AND trade_date >= :start"
            params["start"] = start_date
        if end_date:
            query += " AND trade_date <= :end"
            params["end"] = end_date

        query += " ORDER BY trade_date"
        df = pd.read_sql(text(query), self.engine, params=params)
        logger.info("일봉 조회: %s %d건", stock_code, len(df))
        return df

    def get_financial_statements(
        self,
        stock_code: str,
        fiscal_year: str | None = None,
    ) -> pd.DataFrame:
        """재무제표를 조회한다.

        Args:
            stock_code: 종목코드.
            fiscal_year: 사업연도. None이면 전체.

        Returns:
            재무제표 DataFrame.
        """
        query = "SELECT * FROM financial_statements WHERE stock_code = :code"
        params: dict = {"code": stock_code}

        if fiscal_year:
            query += " AND fiscal_year = :year"
            params["year"] = fiscal_year

        query += " ORDER BY fiscal_year, account_name"
        df = pd.read_sql(text(query), self.engine, params=params)
        logger.info("재무제표 조회: %s %d건", stock_code, len(df))
        return df

    def get_financial_metrics(self, stock_code: str) -> pd.DataFrame:
        """재무지표를 조회한다.

        Args:
            stock_code: 종목코드.

        Returns:
            재무지표 DataFrame.
        """
        query = "SELECT * FROM financial_metrics WHERE stock_code = :code ORDER BY fiscal_year"
        df = pd.read_sql(text(query), self.engine, params={"code": stock_code})
        logger.info("재무지표 조회: %s %d건", stock_code, len(df))
        return df

    def get_batch_financial_metrics(
        self,
        stock_codes: list[str],
        fiscal_year: str | None = None,
    ) -> pd.DataFrame:
        """복수 종목의 재무지표를 한 번의 SQL로 조회한다.

        Args:
            stock_codes: 종목코드 리스트.
            fiscal_year: 사업연도. None이면 종목별 최신 연도 데이터를 반환한다.

        Returns:
            재무지표 DataFrame (stock_code, fiscal_year, per, pbr, roe, roa, ...).
        """
        if not stock_codes:
            return pd.DataFrame()

        # 바인드 파라미터를 동적으로 생성
        placeholders = ", ".join(f":code_{i}" for i in range(len(stock_codes)))
        params: dict = {f"code_{i}": code for i, code in enumerate(stock_codes)}

        if fiscal_year:
            query = (
                f"SELECT * FROM financial_metrics "
                f"WHERE stock_code IN ({placeholders}) "
                f"AND fiscal_year = :year "
                f"ORDER BY stock_code"
            )
            params["year"] = fiscal_year
        else:
            # 종목별 최신 연도 데이터만 반환
            query = (
                f"SELECT fm.* FROM financial_metrics fm "
                f"INNER JOIN ("
                f"  SELECT stock_code, MAX(fiscal_year) AS max_year "
                f"  FROM financial_metrics "
                f"  WHERE stock_code IN ({placeholders}) "
                f"  GROUP BY stock_code"
                f") latest ON fm.stock_code = latest.stock_code "
                f"AND fm.fiscal_year = latest.max_year "
                f"ORDER BY fm.stock_code"
            )

        df = pd.read_sql(text(query), self.engine, params=params)
        logger.info("배치 재무지표 조회: %d/%d건", len(df), len(stock_codes))
        return df

    def get_all_latest_financial_metrics(
        self, market: str | None = None,
    ) -> pd.DataFrame:
        """전체 종목의 최신 재무지표를 종목·시세 정보와 함께 조회한다.

        Args:
            market: 시장 필터 (``"KOSPI"``, ``"KOSDAQ"``). None이면 전체.

        Returns:
            재무지표 + 종목정보 + 최신 종가 DataFrame.
        """
        query = (
            "SELECT fm.stock_code, fm.fiscal_year, "
            "fm.per, fm.pbr, fm.roe, fm.roa, fm.eps, fm.bps, "
            "fm.dividend_yield, fm.debt_ratio, fm.operating_margin, fm.net_margin, "
            "s.stock_name, s.market, "
            "dp.close_price, dp.change_rate "
            "FROM financial_metrics fm "
            "INNER JOIN ("
            "  SELECT stock_code, MAX(fiscal_year) AS max_year "
            "  FROM financial_metrics GROUP BY stock_code"
            ") latest ON fm.stock_code = latest.stock_code "
            "AND fm.fiscal_year = latest.max_year "
            "LEFT JOIN stocks s ON fm.stock_code = s.stock_code "
            "LEFT JOIN ("
            "  SELECT dp2.stock_code, dp2.close_price, dp2.change_rate "
            "  FROM daily_prices dp2 "
            "  INNER JOIN ("
            "    SELECT stock_code, MAX(trade_date) AS max_date "
            "    FROM daily_prices GROUP BY stock_code"
            "  ) ldp ON dp2.stock_code = ldp.stock_code "
            "  AND dp2.trade_date = ldp.max_date"
            ") dp ON fm.stock_code = dp.stock_code"
        )
        params: dict = {}
        if market and market.upper() not in ("ALL", ""):
            query += " WHERE s.market = :market"
            params["market"] = market.upper()
        query += " ORDER BY fm.stock_code"

        df = pd.read_sql(text(query), self.engine, params=params)
        logger.info("전체 최신 재무지표 조회: %d건 (market=%s)", len(df), market)
        return df

    def get_financial_metrics_update_info(self) -> dict:
        """재무지표 테이블의 마지막 업데이트 정보를 반환한다.

        Returns:
            ``total_stocks``, ``last_updated`` 키를 포함하는 딕셔너리.
        """
        with self.get_session() as session:
            count = session.execute(
                text("SELECT COUNT(DISTINCT stock_code) FROM financial_metrics")
            ).scalar() or 0
            last_updated = session.execute(
                text("SELECT MAX(created_at) FROM financial_metrics")
            ).scalar()
        return {"total_stocks": count, "last_updated": last_updated}

    def get_stocks_with_metrics(self, fiscal_year: str) -> set[str]:
        """특정 연도의 재무지표가 있는 종목코드 집합을 반환한다."""
        df = pd.read_sql(
            text("SELECT DISTINCT stock_code FROM financial_metrics WHERE fiscal_year = :year"),
            self.engine, params={"year": fiscal_year},
        )
        return set(df["stock_code"].tolist()) if not df.empty else set()

    def get_all_stock_codes(self) -> set[str]:
        """stocks 테이블의 전체 종목코드 집합을 반환한다."""
        df = pd.read_sql(text("SELECT stock_code FROM stocks"), self.engine)
        return set(df["stock_code"].tolist()) if not df.empty else set()

    # ------------------------------------------------------------------ #
    #  스크리닝 결과
    # ------------------------------------------------------------------ #

    def save_screening_results(
        self, strategy_name: str, df: pd.DataFrame,
    ) -> int:
        """스크리닝 결과를 저장한다.

        Args:
            strategy_name: 전략명 (예: ``"value_stocks"``).
            df: 필터링 결과 DataFrame.
                필요 컬럼: ``종목코드``.
                선택 컬럼: ``종목명``, ``현재가``, ``시가총액``, ``PER``, ``PBR``,
                ``ROE``, ``거래량``, ``등락률``, ``부채비율``, ``영업이익률``.

        Returns:
            저장된 건수.
        """
        if df.empty:
            return 0

        run_date = datetime.now().strftime("%Y-%m-%d")
        count = 0

        with self.get_session() as session:
            for _, row in df.iterrows():
                code = str(row.get("종목코드", "")).strip()
                if not code:
                    continue
                session.add(ScreeningResult(
                    strategy_name=strategy_name,
                    run_date=run_date,
                    stock_code=code,
                    stock_name=row.get("종목명"),
                    current_price=_to_int(row.get("현재가")),
                    market_cap=_to_int(row.get("시가총액")),
                    per=_to_float(row.get("PER")),
                    pbr=_to_float(row.get("PBR")),
                    roe=_to_float(row.get("ROE")),
                    volume=_to_int(row.get("거래량")),
                    change_rate=_to_float(row.get("등락률")),
                    debt_ratio=_to_float(row.get("부채비율")),
                    operating_margin=_to_float(row.get("영업이익률")),
                ))
                count += 1

        logger.info("스크리닝 결과 저장: %s %d건", strategy_name, count)
        return count

    def get_screening_results(
        self,
        strategy_name: str | None = None,
        run_date: str | None = None,
    ) -> pd.DataFrame:
        """스크리닝 결과를 조회한다.

        Args:
            strategy_name: 전략명 필터. None이면 전체.
            run_date: 실행일 필터 (``"YYYY-MM-DD"``). None이면 전체.

        Returns:
            스크리닝 결과 DataFrame.
        """
        query = "SELECT * FROM screening_results WHERE 1=1"
        params: dict = {}

        if strategy_name:
            query += " AND strategy_name = :name"
            params["name"] = strategy_name
        if run_date:
            query += " AND run_date = :date"
            params["date"] = run_date

        query += " ORDER BY run_date DESC, strategy_name, stock_code"
        df = pd.read_sql(text(query), self.engine, params=params)
        logger.info("스크리닝 결과 조회: %d건", len(df))
        return df

    def get_table_count(self, table_name: str) -> int:
        """테이블의 레코드 수를 반환한다."""
        with self.get_session() as session:
            result = session.execute(text(f"SELECT COUNT(*) FROM {table_name}"))
            return result.scalar() or 0

    # ------------------------------------------------------------------ #
    #  대시보드 전용 조회 함수 (DB-first)
    # ------------------------------------------------------------------ #

    def get_daily_prices_for_chart(
        self,
        stock_code: str,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> pd.DataFrame:
        """대시보드 차트용 일봉 데이터를 조회한다.

        반환 컬럼: 날짜, 시가, 고가, 저가, 종가, 거래량, 등락률
        """
        query = "SELECT trade_date, open_price, high_price, low_price, close_price, volume, change_rate FROM daily_prices WHERE stock_code = :code"
        params: dict = {"code": stock_code}

        if start_date:
            # YYYYMMDD → YYYY-MM-DD 변환
            sd = start_date if "-" in start_date else f"{start_date[:4]}-{start_date[4:6]}-{start_date[6:]}"
            query += " AND trade_date >= :start"
            params["start"] = sd
        if end_date:
            ed = end_date if "-" in end_date else f"{end_date[:4]}-{end_date[4:6]}-{end_date[6:]}"
            query += " AND trade_date <= :end"
            params["end"] = ed

        query += " ORDER BY trade_date"
        df = pd.read_sql(text(query), self.engine, params=params)

        if not df.empty:
            df = df.rename(columns={
                "trade_date": "날짜",
                "open_price": "시가",
                "high_price": "고가",
                "low_price": "저가",
                "close_price": "종가",
                "volume": "거래량",
                "change_rate": "등락률",
            })

        return df

    def get_latest_price_info(self, stock_code: str) -> dict:
        """DB에서 가장 최근 시세 정보를 조회한다.

        Returns:
            현재가, 전일대비, 등락률, 누적거래량, 시가총액 등의 딕셔너리.
            데이터가 없으면 빈 딕셔너리.
        """
        query = text(
            "SELECT dp.trade_date, dp.open_price, dp.high_price, dp.low_price, "
            "dp.close_price, dp.volume, dp.change_rate "
            "FROM daily_prices dp "
            "WHERE dp.stock_code = :code "
            "ORDER BY dp.trade_date DESC LIMIT 2"
        )
        df = pd.read_sql(query, self.engine, params={"code": stock_code})
        if df.empty:
            return {}

        latest = df.iloc[0]
        prev_close = int(df.iloc[1]["close_price"]) if len(df) > 1 else 0
        current = int(latest["close_price"])
        change = current - prev_close if prev_close else 0

        return {
            "현재가": current,
            "전일대비": change,
            "등락률": float(latest.get("change_rate", 0) or 0),
            "누적거래량": int(latest.get("volume", 0) or 0),
            "시가총액": 0,  # DB에 시가총액 데이터는 없음
            "시가": int(latest.get("open_price", 0) or 0),
            "고가": int(latest.get("high_price", 0) or 0),
            "저가": int(latest.get("low_price", 0) or 0),
            "거래일": str(latest.get("trade_date", "")),
            "_from_db": True,
        }

    def get_financial_metrics_as_dict(
        self, stock_code: str, fiscal_year: str,
    ) -> dict:
        """DB에서 재무지표를 DART API 반환 형식의 딕셔너리로 조회한다.

        Returns:
            get_key_metrics() 호환 딕셔너리. 데이터 없으면 빈 딕셔너리.
        """
        query = text(
            "SELECT * FROM financial_metrics "
            "WHERE stock_code = :code AND fiscal_year = :year"
        )
        df = pd.read_sql(query, self.engine, params={"code": stock_code, "year": fiscal_year})
        if df.empty:
            return {}

        row = df.iloc[0]
        return {
            "종목코드": stock_code,
            "연도": fiscal_year,
            "PER": row.get("per"),
            "PBR": row.get("pbr"),
            "ROE": row.get("roe"),
            "ROA": row.get("roa"),
            "EPS": row.get("eps"),
            "BPS": row.get("bps"),
            "배당수익률": row.get("dividend_yield"),
            "부채비율": row.get("debt_ratio"),
            "영업이익률": row.get("operating_margin"),
            "순이익률": row.get("net_margin"),
            # 매출/영업이익/순이익은 financial_statements에서 조회
            "매출액": None,
            "영업이익": None,
            "당기순이익": None,
            "_from_db": True,
        }

    def get_financial_metrics_as_dict_full(
        self, stock_code: str, fiscal_year: str,
    ) -> dict:
        """DB에서 재무지표 + 재무제표 금액을 합쳐 DART API 호환 딕셔너리로 반환한다."""
        result = self.get_financial_metrics_as_dict(stock_code, fiscal_year)
        if not result:
            return {}

        # 재무제표에서 매출액, 영업이익, 당기순이익 조회
        query = text(
            "SELECT account_name, amount FROM financial_statements "
            "WHERE stock_code = :code AND fiscal_year = :year "
            "AND fs_div = 'CFS' AND report_type = '11011'"
        )
        df = pd.read_sql(query, self.engine, params={"code": stock_code, "year": fiscal_year})

        if not df.empty:
            for _, row in df.iterrows():
                name = str(row.get("account_name", "")).strip()
                amount = row.get("amount")
                # 정확한 계정명 매칭 (겹침 방지)
                if name == "매출액":
                    result["매출액"] = amount
                elif name == "영업이익":
                    result["영업이익"] = amount
                elif name == "당기순이익":
                    result["당기순이익"] = amount

        return result

    def get_financial_statements_for_display(
        self, stock_code: str, fiscal_year: str, sj_div: str | None = None,
    ) -> pd.DataFrame:
        """대시보드 표시용 재무제표를 조회한다.

        Args:
            stock_code: 종목코드.
            fiscal_year: 사업연도.
            sj_div: 재무제표유형 (BS/IS/CF/CIS). None이면 전체.

        Returns:
            계정명, 당기금액 등의 컬럼을 가진 DataFrame.
        """
        query = (
            "SELECT account_name, amount, sj_div, fs_div "
            "FROM financial_statements "
            "WHERE stock_code = :code AND fiscal_year = :year"
        )
        params: dict = {"code": stock_code, "year": fiscal_year}

        if sj_div:
            query += " AND sj_div = :sj_div"
            params["sj_div"] = sj_div

        query += " ORDER BY id"
        df = pd.read_sql(text(query), self.engine, params=params)

        if not df.empty:
            df = df.rename(columns={
                "account_name": "계정명",
                "amount": "당기금액",
                "sj_div": "재무제표유형",
                "fs_div": "재무제표구분",
            })

        return df

    def has_financial_statements(self, stock_code: str, fiscal_year: str) -> bool:
        """해당 종목/연도의 재무제표 상세 데이터가 있는지 확인한다."""
        with self.get_session() as session:
            count = session.execute(
                text(
                    "SELECT COUNT(*) FROM financial_statements "
                    "WHERE stock_code = :code AND fiscal_year = :year AND sj_div IS NOT NULL"
                ),
                {"code": stock_code, "year": fiscal_year},
            ).scalar()
            return count > 0

    def get_data_status(self) -> dict:
        """대시보드 사이드바용 데이터 상태 정보를 반환한다.

        Returns:
            last_price_update, last_financial_update, total_stocks,
            total_price_records, total_financial_records 등의 딕셔너리.
        """
        with self.get_session() as session:
            # 종목 수
            total_stocks = session.execute(
                text("SELECT COUNT(*) FROM stocks")
            ).scalar() or 0

            # 마지막 시세 업데이트
            last_price_update = session.execute(
                text("SELECT MAX(trade_date) FROM daily_prices")
            ).scalar()

            # 시세 레코드 수
            total_price_records = session.execute(
                text("SELECT COUNT(*) FROM daily_prices")
            ).scalar() or 0

            # 마지막 재무지표 업데이트
            last_financial_update = session.execute(
                text("SELECT MAX(created_at) FROM financial_metrics")
            ).scalar()

            # 재무지표 종목 수
            total_financial_stocks = session.execute(
                text("SELECT COUNT(DISTINCT stock_code) FROM financial_metrics")
            ).scalar() or 0

            # 시세 저장 종목 수
            total_price_stocks = session.execute(
                text("SELECT COUNT(DISTINCT stock_code) FROM daily_prices")
            ).scalar() or 0

        return {
            "total_stocks": total_stocks,
            "last_price_update": last_price_update,
            "total_price_records": total_price_records,
            "total_price_stocks": total_price_stocks,
            "last_financial_update": last_financial_update,
            "total_financial_stocks": total_financial_stocks,
        }

    def get_price_ranking_from_db(
        self, rank_type: str = "시가총액", market: str | None = None, top_n: int = 20,
    ) -> pd.DataFrame:
        """DB에 저장된 최신 시세 기반으로 순위를 조회한다.

        Args:
            rank_type: 정렬 기준 (거래량, 상승률, 하락률).
            market: 시장 필터.
            top_n: 상위 N개.

        Returns:
            순위 DataFrame.
        """
        order_col_map = {
            "거래량": "dp.volume DESC",
            "상승률": "dp.change_rate DESC",
            "하락률": "dp.change_rate ASC",
        }
        order_clause = order_col_map.get(rank_type, "dp.volume DESC")

        query = (
            "SELECT s.stock_code AS 종목코드, s.stock_name AS 종목명, "
            "s.market AS 시장, "
            "dp.close_price AS 현재가, dp.change_rate AS '등락률', "
            "dp.volume AS 거래량, dp.trade_date AS 거래일 "
            "FROM daily_prices dp "
            "INNER JOIN ("
            "  SELECT stock_code, MAX(trade_date) AS max_date "
            "  FROM daily_prices GROUP BY stock_code"
            ") latest ON dp.stock_code = latest.stock_code AND dp.trade_date = latest.max_date "
            "LEFT JOIN stocks s ON dp.stock_code = s.stock_code"
        )

        params: dict = {}
        if market and market.upper() not in ("ALL", ""):
            query += " WHERE s.market = :market"
            params["market"] = market.upper()

        query += f" ORDER BY {order_clause} LIMIT :limit"
        params["limit"] = top_n

        df = pd.read_sql(text(query), self.engine, params=params)
        if not df.empty:
            df.insert(0, "순위", range(1, len(df) + 1))
        return df

    def get_screening_data(self, market: str | None = None) -> pd.DataFrame:
        """스크리닝용 통합 데이터를 DB에서 조회한다 (시세 + 재무지표 병합).

        Returns:
            종목코드, 종목명, 현재가, 시가총액, PER, PBR, ROE 등의 컬럼을 가진 DataFrame.
        """
        query = (
            "SELECT s.stock_code AS '종목코드', s.stock_name AS '종목명', "
            "s.market AS '시장', "
            "dp.close_price AS '현재가', dp.volume AS '거래량', "
            "dp.change_rate AS '등락률', "
            "fm.per AS 'PER', fm.pbr AS 'PBR', fm.roe AS 'ROE', fm.roa AS 'ROA', "
            "fm.debt_ratio AS '부채비율', fm.operating_margin AS '영업이익률', "
            "fm.net_margin AS '순이익률', fm.eps AS 'EPS', fm.bps AS 'BPS', "
            "fm.dividend_yield AS '배당수익률' "
            "FROM stocks s "
            "LEFT JOIN ("
            "  SELECT dp2.stock_code, dp2.close_price, dp2.volume, dp2.change_rate "
            "  FROM daily_prices dp2 "
            "  INNER JOIN ("
            "    SELECT stock_code, MAX(trade_date) AS max_date "
            "    FROM daily_prices GROUP BY stock_code"
            "  ) ldp ON dp2.stock_code = ldp.stock_code AND dp2.trade_date = ldp.max_date"
            ") dp ON s.stock_code = dp.stock_code "
            "LEFT JOIN ("
            "  SELECT fm2.* FROM financial_metrics fm2 "
            "  INNER JOIN ("
            "    SELECT stock_code, MAX(fiscal_year) AS max_year "
            "    FROM financial_metrics GROUP BY stock_code"
            "  ) lfm ON fm2.stock_code = lfm.stock_code AND fm2.fiscal_year = lfm.max_year"
            ") fm ON s.stock_code = fm.stock_code"
        )

        params: dict = {}
        if market and market.upper() not in ("ALL", ""):
            query += " WHERE s.market = :market"
            params["market"] = market.upper()

        query += " ORDER BY dp.close_price DESC NULLS LAST"
        df = pd.read_sql(text(query), self.engine, params=params)
        return df

    # ------------------------------------------------------------------ #
    #  찜목록 (Watchlist)
    # ------------------------------------------------------------------ #

    def create_default_watchlist_groups(self) -> None:
        """앱 첫 실행 시 기본 찜목록 그룹 3개를 생성한다."""
        defaults = [
            {"group_name": "관심종목", "description": "기본 관심종목 그룹", "color": "#4A90D9"},
            {"group_name": "매수 후보", "description": "매수를 검토 중인 종목", "color": "#27AE60"},
            {"group_name": "모니터링", "description": "주의 깊게 관찰할 종목", "color": "#F39C12"},
        ]
        with self.get_session() as session:
            existing = session.query(WatchlistGroup).count()
            if existing > 0:
                return
            for g in defaults:
                session.add(WatchlistGroup(**g))
            logger.info("기본 찜목록 그룹 3개 생성 완료")

    def get_watchlist_groups(self) -> list[dict]:
        """모든 찜목록 그룹과 종목 수를 반환한다."""
        from sqlalchemy import func
        with self.get_session() as session:
            rows = (
                session.query(
                    WatchlistGroup.id,
                    WatchlistGroup.group_name,
                    WatchlistGroup.description,
                    WatchlistGroup.color,
                    func.count(WatchlistItem.id).label("item_count"),
                )
                .outerjoin(WatchlistItem, WatchlistGroup.id == WatchlistItem.group_id)
                .group_by(WatchlistGroup.id)
                .order_by(WatchlistGroup.id)
                .all()
            )
            return [
                {
                    "id": r.id,
                    "group_name": r.group_name,
                    "description": r.description,
                    "color": r.color,
                    "item_count": r.item_count,
                }
                for r in rows
            ]

    def create_watchlist_group(self, group_name: str, description: str = "", color: str = "#4A90D9") -> int | None:
        """찜목록 그룹을 생성하고 ID를 반환한다."""
        with self.get_session() as session:
            existing = session.query(WatchlistGroup).filter_by(group_name=group_name).first()
            if existing:
                return None
            g = WatchlistGroup(group_name=group_name, description=description, color=color)
            session.add(g)
            session.flush()
            return g.id

    def update_watchlist_group(self, group_id: int, group_name: str | None = None,
                               description: str | None = None, color: str | None = None) -> bool:
        """찜목록 그룹 정보를 수정한다."""
        with self.get_session() as session:
            g = session.get(WatchlistGroup, group_id)
            if not g:
                return False
            if group_name is not None:
                g.group_name = group_name
            if description is not None:
                g.description = description
            if color is not None:
                g.color = color
            g.updated_at = datetime.now()
            return True

    def delete_watchlist_group(self, group_id: int) -> bool:
        """찜목록 그룹과 소속 종목을 모두 삭제한다."""
        with self.get_session() as session:
            g = session.get(WatchlistGroup, group_id)
            if not g:
                return False
            session.query(WatchlistItem).filter_by(group_id=group_id).delete()
            session.delete(g)
            return True

    def add_watchlist_item(self, group_id: int, stock_code: str,
                           memo: str = "", added_price: float | None = None) -> bool:
        """종목을 찜목록 그룹에 추가한다. 이미 있으면 False."""
        self._ensure_stock_exists(stock_code)
        with self.get_session() as session:
            existing = (
                session.query(WatchlistItem)
                .filter_by(group_id=group_id, stock_code=stock_code)
                .first()
            )
            if existing:
                return False
            session.add(WatchlistItem(
                group_id=group_id,
                stock_code=stock_code,
                memo=memo,
                added_price=added_price,
            ))
            return True

    def remove_watchlist_item(self, group_id: int, stock_code: str) -> bool:
        """찜목록에서 종목을 제거한다."""
        with self.get_session() as session:
            item = (
                session.query(WatchlistItem)
                .filter_by(group_id=group_id, stock_code=stock_code)
                .first()
            )
            if not item:
                return False
            session.delete(item)
            return True

    def update_watchlist_memo(self, group_id: int, stock_code: str, memo: str) -> bool:
        """찜한 종목의 메모를 수정한다."""
        with self.get_session() as session:
            item = (
                session.query(WatchlistItem)
                .filter_by(group_id=group_id, stock_code=stock_code)
                .first()
            )
            if not item:
                return False
            item.memo = memo
            item.updated_at = datetime.now()
            return True

    def move_watchlist_item(self, stock_code: str, from_group_id: int, to_group_id: int) -> bool:
        """종목을 다른 그룹으로 이동한다."""
        with self.get_session() as session:
            # 대상 그룹에 이미 있는지 확인
            dup = (
                session.query(WatchlistItem)
                .filter_by(group_id=to_group_id, stock_code=stock_code)
                .first()
            )
            if dup:
                return False
            item = (
                session.query(WatchlistItem)
                .filter_by(group_id=from_group_id, stock_code=stock_code)
                .first()
            )
            if not item:
                return False
            item.group_id = to_group_id
            item.updated_at = datetime.now()
            return True

    def get_watchlist_items(self, group_id: int | None = None) -> pd.DataFrame:
        """찜목록 종목을 DataFrame으로 반환한다. group_id=None이면 전체."""
        query = (
            "SELECT wi.id, wi.group_id, wg.group_name, wg.color, "
            "  wi.stock_code, s.stock_name, wi.memo, wi.added_price, wi.added_at "
            "FROM watchlist_items wi "
            "JOIN watchlist_groups wg ON wi.group_id = wg.id "
            "LEFT JOIN stocks s ON wi.stock_code = s.stock_code"
        )
        params: dict = {}
        if group_id is not None:
            query += " WHERE wi.group_id = :gid"
            params["gid"] = group_id
        query += " ORDER BY wg.id, wi.added_at DESC"
        return pd.read_sql(text(query), self.engine, params=params)

    def get_stock_watchlist_info(self, stock_code: str) -> list[dict]:
        """특정 종목이 속한 찜목록 그룹 목록을 반환한다."""
        with self.get_session() as session:
            rows = (
                session.query(WatchlistItem.group_id, WatchlistGroup.group_name)
                .join(WatchlistGroup, WatchlistItem.group_id == WatchlistGroup.id)
                .filter(WatchlistItem.stock_code == stock_code)
                .all()
            )
            return [{"group_id": r.group_id, "group_name": r.group_name} for r in rows]

    def get_watchlist_group_stats(self, group_id: int | None = None) -> dict:
        """찜목록 그룹별 통계 (종목수, 평균 PER/PBR/ROE, 수익률)."""
        items_df = self.get_watchlist_items(group_id)
        if items_df.empty:
            return {"total": 0}

        codes = items_df["stock_code"].tolist()
        # 최신 재무지표 + 가격 데이터 가져오기
        metrics_query = (
            "SELECT fm.stock_code, fm.per, fm.pbr, fm.roe, dp.close_price "
            "FROM financial_metrics fm "
            "INNER JOIN ("
            "  SELECT stock_code, MAX(fiscal_year) AS max_year "
            "  FROM financial_metrics GROUP BY stock_code"
            ") latest ON fm.stock_code = latest.stock_code AND fm.fiscal_year = latest.max_year "
            "LEFT JOIN ("
            "  SELECT stock_code, close_price FROM daily_prices dp2 "
            "  INNER JOIN ("
            "    SELECT stock_code AS sc, MAX(trade_date) AS max_date FROM daily_prices GROUP BY stock_code"
            "  ) ld ON dp2.stock_code = ld.sc AND dp2.trade_date = ld.max_date"
            ") dp ON fm.stock_code = dp.stock_code "
            f"WHERE fm.stock_code IN ({','.join(':c' + str(i) for i in range(len(codes)))})"
        )
        params = {f"c{i}": c for i, c in enumerate(codes)}
        metrics_df = pd.read_sql(text(metrics_query), self.engine, params=params)

        merged = items_df.merge(metrics_df, on="stock_code", how="left")

        # 수익률 계산
        merged["return_rate"] = None
        mask = merged["added_price"].notna() & (merged["added_price"] > 0) & merged["close_price"].notna()
        if mask.any():
            merged.loc[mask, "return_rate"] = (
                (merged.loc[mask, "close_price"] - merged.loc[mask, "added_price"])
                / merged.loc[mask, "added_price"] * 100
            )

        up_count = (merged["return_rate"] > 0).sum() if "return_rate" in merged.columns else 0
        down_count = (merged["return_rate"] < 0).sum() if "return_rate" in merged.columns else 0

        return {
            "total": len(items_df),
            "avg_per": merged["per"].mean() if "per" in merged.columns else None,
            "avg_pbr": merged["pbr"].mean() if "pbr" in merged.columns else None,
            "avg_roe": merged["roe"].mean() if "roe" in merged.columns else None,
            "avg_return": merged["return_rate"].mean() if "return_rate" in merged.columns else None,
            "up_count": int(up_count),
            "down_count": int(down_count),
        }

    # ------------------------------------------------------------------ #
    #  해외주식 저장
    # ------------------------------------------------------------------ #

    def save_overseas_stock(self, stock_info: dict) -> int:
        """해외 종목 마스터를 저장한다 (upsert).

        Args:
            stock_info: ``stock_code``, ``exchange`` 필수.
                선택: ``stock_name``, ``yfinance_ticker``, ``country``, ``currency``.

        Returns:
            저장 건수 (0 또는 1).
        """
        code = str(stock_info.get("stock_code", "")).strip()
        exchange = str(stock_info.get("exchange", "")).strip()
        if not code or not exchange:
            return 0

        with self.get_session() as session:
            session.execute(
                text(
                    "INSERT INTO overseas_stocks "
                    "(stock_code, exchange, stock_name, yfinance_ticker, "
                    "country, currency, updated_at) "
                    "VALUES (:code, :exchange, :name, :yf_ticker, "
                    ":country, :currency, :now) "
                    "ON CONFLICT(stock_code, exchange) DO UPDATE SET "
                    "stock_name=excluded.stock_name, "
                    "yfinance_ticker=excluded.yfinance_ticker, "
                    "country=excluded.country, "
                    "currency=excluded.currency, "
                    "updated_at=excluded.updated_at"
                ),
                {
                    "code": code,
                    "exchange": exchange,
                    "name": stock_info.get("stock_name", ""),
                    "yf_ticker": stock_info.get("yfinance_ticker", ""),
                    "country": stock_info.get("country", ""),
                    "currency": stock_info.get("currency", ""),
                    "now": datetime.now(),
                },
            )

        logger.info("해외 종목 저장: %s(%s)", code, exchange)
        return 1

    def save_overseas_daily_prices(
        self, stock_code: str, exchange: str, df: pd.DataFrame,
    ) -> int:
        """해외 일봉 시세를 저장한다 (upsert).

        Args:
            stock_code: 종목코드.
            exchange: 거래소코드.
            df: ``날짜``, ``시가``, ``고가``, ``저가``, ``종가``, ``거래량`` DataFrame.

        Returns:
            저장된 건수.
        """
        if df.empty:
            return 0

        rows = []
        for _, row in df.iterrows():
            date_val = row.get("날짜")
            if date_val is None:
                continue
            if hasattr(date_val, "strftime"):
                date_str = date_val.strftime("%Y-%m-%d")
            else:
                date_str = str(date_val)[:10]

            rows.append({
                "stock_code": stock_code,
                "exchange": exchange,
                "trade_date": date_str,
                "open_price": _to_float(row.get("시가")),
                "high_price": _to_float(row.get("고가")),
                "low_price": _to_float(row.get("저가")),
                "close_price": _to_float(row.get("종가")),
                "volume": _to_int(row.get("거래량")),
            })

        with self.get_session() as session:
            for row in rows:
                session.execute(
                    text(
                        "INSERT INTO overseas_daily_prices "
                        "(stock_code, exchange, trade_date, open_price, high_price, "
                        "low_price, close_price, volume, created_at) "
                        "VALUES (:stock_code, :exchange, :trade_date, :open_price, "
                        ":high_price, :low_price, :close_price, :volume, :now) "
                        "ON CONFLICT(stock_code, exchange, trade_date) DO UPDATE SET "
                        "open_price=excluded.open_price, high_price=excluded.high_price, "
                        "low_price=excluded.low_price, close_price=excluded.close_price, "
                        "volume=excluded.volume"
                    ),
                    {**row, "now": datetime.now()},
                )

        logger.info("해외 일봉 저장: %s(%s) %d건", stock_code, exchange, len(rows))
        return len(rows)

    def save_overseas_financial_metrics(
        self, stock_code: str, exchange: str, metrics: dict,
    ) -> int:
        """해외 재무지표를 저장한다 (upsert).

        Args:
            stock_code: 종목코드.
            exchange: 거래소코드.
            metrics: 재무지표 딕셔너리.

        Returns:
            저장 건수 (0 또는 1).
        """
        fiscal_year = str(metrics.get("fiscal_year", datetime.now().year))

        with self.get_session() as session:
            session.execute(
                text(
                    "INSERT INTO overseas_financial_metrics "
                    "(stock_code, exchange, fiscal_year, per, pbr, eps, bps, "
                    "roe, roa, operating_margin, debt_ratio, market_cap, "
                    "dividend_yield, data_source, created_at) "
                    "VALUES (:code, :exchange, :year, :per, :pbr, :eps, :bps, "
                    ":roe, :roa, :op_margin, :debt, :mcap, :div_yield, "
                    ":source, :now) "
                    "ON CONFLICT(stock_code, exchange, fiscal_year) DO UPDATE SET "
                    "per=excluded.per, pbr=excluded.pbr, eps=excluded.eps, "
                    "bps=excluded.bps, roe=excluded.roe, roa=excluded.roa, "
                    "operating_margin=excluded.operating_margin, "
                    "debt_ratio=excluded.debt_ratio, "
                    "market_cap=excluded.market_cap, "
                    "dividend_yield=excluded.dividend_yield, "
                    "data_source=excluded.data_source"
                ),
                {
                    "code": stock_code,
                    "exchange": exchange,
                    "year": fiscal_year,
                    "per": _to_float(metrics.get("PER")),
                    "pbr": _to_float(metrics.get("PBR")),
                    "eps": _to_float(metrics.get("EPS")),
                    "bps": _to_float(metrics.get("BPS")),
                    "roe": _to_float(metrics.get("ROE")),
                    "roa": _to_float(metrics.get("ROA")),
                    "op_margin": _to_float(metrics.get("영업이익률")),
                    "debt": _to_float(metrics.get("부채비율")),
                    "mcap": _to_int(metrics.get("시가총액")),
                    "div_yield": _to_float(metrics.get("배당수익률")),
                    "source": metrics.get("데이터소스", "yfinance"),
                    "now": datetime.now(),
                },
            )

        logger.info("해외 재무지표 저장: %s(%s) %s", stock_code, exchange, fiscal_year)
        return 1

    def save_overseas_stocks_bulk(self, stocks: list[dict]) -> int:
        """해외 종목 마스터를 벌크 저장한다 (upsert, 1000건 배치).

        Args:
            stocks: ``[{"stock_code", "exchange", "stock_name", ...}, ...]``

        Returns:
            저장된 건수.
        """
        if not stocks:
            return 0

        batch_size = 1000
        saved = 0

        for batch_start in range(0, len(stocks), batch_size):
            batch = stocks[batch_start : batch_start + batch_size]
            with self.get_session() as session:
                for item in batch:
                    code = str(item.get("stock_code", "")).strip()
                    exchange_val = str(item.get("exchange", "")).strip()
                    if not code or not exchange_val:
                        continue
                    session.execute(
                        text(
                            "INSERT INTO overseas_stocks "
                            "(stock_code, exchange, stock_name, yfinance_ticker, "
                            "country, currency, updated_at) "
                            "VALUES (:code, :exchange, :name, :yf_ticker, "
                            ":country, :currency, :now) "
                            "ON CONFLICT(stock_code, exchange) DO UPDATE SET "
                            "stock_name=excluded.stock_name, "
                            "yfinance_ticker=excluded.yfinance_ticker, "
                            "country=excluded.country, "
                            "currency=excluded.currency, "
                            "updated_at=excluded.updated_at"
                        ),
                        {
                            "code": code,
                            "exchange": exchange_val,
                            "name": item.get("stock_name", ""),
                            "yf_ticker": item.get("yfinance_ticker", ""),
                            "country": item.get("country", ""),
                            "currency": item.get("currency", ""),
                            "now": datetime.now(),
                        },
                    )
                    saved += 1

        logger.info("해외 종목 벌크 저장: %d건", saved)
        return saved

    def get_overseas_stocks_collected_today(
        self, exchange: str | None = None,
    ) -> set[str]:
        """오늘 이미 재무지표가 수집된 해외 종목 코드 set을 반환한다.

        Returns:
            ``{"AAPL_NAS", "MSFT_NAS", ...}`` 형태의 set.
        """
        today = datetime.now().strftime("%Y-%m-%d")
        query = (
            "SELECT DISTINCT stock_code, exchange "
            "FROM overseas_financial_metrics "
            "WHERE DATE(created_at) = :today"
        )
        params: dict = {"today": today}
        if exchange:
            query += " AND exchange = :exchange"
            params["exchange"] = exchange.upper()

        df = pd.read_sql(text(query), self.engine, params=params)
        result = set()
        if not df.empty:
            for _, row in df.iterrows():
                result.add(f"{row['stock_code']}_{row['exchange']}")
        return result

    def get_overseas_data_status(self) -> dict[str, dict]:
        """해외주식 국가별 데이터 현황을 반환한다.

        Returns:
            ``{"US": {"stocks": 500, "financial": 300, "last_fin_date": "02-25"},
              "JP": {"stocks": 200, "financial": 0, "last_fin_date": None}, ...}``
        """
        with self.get_session() as session:
            # 국가별 종목 수
            stock_rows = session.execute(text(
                "SELECT country, COUNT(*) AS cnt "
                "FROM overseas_stocks GROUP BY country"
            )).fetchall()

            # 국가별 재무지표 종목 수 + 최신 수집일
            fin_rows = session.execute(text(
                "SELECT s.country, "
                "COUNT(DISTINCT fm.stock_code) AS cnt, "
                "MAX(fm.created_at) AS last_date "
                "FROM overseas_financial_metrics fm "
                "JOIN overseas_stocks s "
                "ON fm.stock_code = s.stock_code AND fm.exchange = s.exchange "
                "GROUP BY s.country"
            )).fetchall()

        stock_map = {r[0]: r[1] for r in stock_rows}
        fin_map = {r[0]: (r[1], r[2]) for r in fin_rows}

        result: dict[str, dict] = {}
        for country in ("US", "JP", "CN", "HK", "BR"):
            fin_cnt, last_dt = fin_map.get(country, (0, None))
            last_str = None
            if last_dt:
                s = str(last_dt)
                last_str = s[5:10] if len(s) >= 10 else s
            result[country] = {
                "stocks": stock_map.get(country, 0),
                "financial": fin_cnt,
                "last_fin_date": last_str,
            }
        return result

    def get_overseas_screening_data(
        self, exchange: str | None = None, country: str | None = None,
    ) -> pd.DataFrame:
        """해외주식 스크리닝용 통합 데이터를 DB에서 조회한다.

        overseas_stocks + overseas_financial_metrics (최신 fiscal_year) JOIN.

        Returns:
            종목코드, 종목명, 거래소, 국가, PER, PBR, ROE 등 컬럼의 DataFrame.
        """
        query = (
            "SELECT s.stock_code AS '종목코드', s.stock_name AS '종목명', "
            "s.exchange AS '거래소', s.country AS '국가', s.currency AS '통화', "
            "fm.per AS 'PER', fm.pbr AS 'PBR', fm.roe AS 'ROE', fm.roa AS 'ROA', "
            "fm.eps AS 'EPS', fm.bps AS 'BPS', "
            "fm.debt_ratio AS '부채비율', fm.operating_margin AS '영업이익률', "
            "fm.dividend_yield AS '배당수익률', fm.market_cap AS '시가총액' "
            "FROM overseas_stocks s "
            "LEFT JOIN ("
            "  SELECT fm2.* FROM overseas_financial_metrics fm2 "
            "  INNER JOIN ("
            "    SELECT stock_code, exchange, MAX(fiscal_year) AS max_year "
            "    FROM overseas_financial_metrics GROUP BY stock_code, exchange"
            "  ) lfm ON fm2.stock_code = lfm.stock_code "
            "  AND fm2.exchange = lfm.exchange "
            "  AND fm2.fiscal_year = lfm.max_year"
            ") fm ON s.stock_code = fm.stock_code AND s.exchange = fm.exchange"
        )

        conditions: list[str] = []
        params: dict = {}
        if exchange and exchange.upper() not in ("ALL", ""):
            conditions.append("s.exchange = :exchange")
            params["exchange"] = exchange.upper()
        if country and country.upper() not in ("ALL", ""):
            conditions.append("s.country = :country")
            params["country"] = country.upper()

        if conditions:
            query += " WHERE " + " AND ".join(conditions)

        query += " ORDER BY fm.market_cap DESC NULLS LAST"
        df = pd.read_sql(text(query), self.engine, params=params)
        logger.info(
            "해외 스크리닝 데이터 조회: %d건 (exchange=%s, country=%s)",
            len(df), exchange, country,
        )
        return df

    def get_overseas_financial_ranking(
        self, exchange: str | None = None, country: str | None = None,
    ) -> pd.DataFrame:
        """해외 종목의 최신 재무지표를 종목 정보와 함께 조회한다.

        Returns:
            재무지표 + 종목정보 DataFrame.
        """
        query = (
            "SELECT fm.stock_code, fm.fiscal_year, "
            "fm.per, fm.pbr, fm.roe, fm.roa, fm.eps, fm.bps, "
            "fm.dividend_yield, fm.debt_ratio, fm.operating_margin, "
            "fm.market_cap, "
            "s.stock_name, s.exchange, s.country, s.currency "
            "FROM overseas_financial_metrics fm "
            "INNER JOIN ("
            "  SELECT stock_code, exchange, MAX(fiscal_year) AS max_year "
            "  FROM overseas_financial_metrics GROUP BY stock_code, exchange"
            ") latest ON fm.stock_code = latest.stock_code "
            "AND fm.exchange = latest.exchange "
            "AND fm.fiscal_year = latest.max_year "
            "LEFT JOIN overseas_stocks s "
            "ON fm.stock_code = s.stock_code AND fm.exchange = s.exchange"
        )

        conditions: list[str] = []
        params: dict = {}
        if exchange and exchange.upper() not in ("ALL", ""):
            conditions.append("s.exchange = :exchange")
            params["exchange"] = exchange.upper()
        if country and country.upper() not in ("ALL", ""):
            conditions.append("s.country = :country")
            params["country"] = country.upper()

        if conditions:
            query += " WHERE " + " AND ".join(conditions)

        query += " ORDER BY fm.stock_code"
        df = pd.read_sql(text(query), self.engine, params=params)
        logger.info(
            "해외 재무지표 순위 조회: %d건 (exchange=%s, country=%s)",
            len(df), exchange, country,
        )
        return df

    # ------------------------------------------------------------------ #
    #  해외주식 조회
    # ------------------------------------------------------------------ #

    def get_overseas_stocks(
        self, exchange: str | None = None, country: str | None = None,
    ) -> pd.DataFrame:
        """해외 종목 마스터를 조회한다.

        Args:
            exchange: 거래소 필터. None이면 전체.
            country: 국가코드 필터 (US/JP/CN/HK/BR). None이면 전체.

        Returns:
            해외 종목 DataFrame.
        """
        query = "SELECT * FROM overseas_stocks"
        conditions: list[str] = []
        params: dict = {}
        if exchange:
            conditions.append("exchange = :exchange")
            params["exchange"] = exchange.upper()
        if country:
            conditions.append("country = :country")
            params["country"] = country.upper()
        if conditions:
            query += " WHERE " + " AND ".join(conditions)
        query += " ORDER BY exchange, stock_code"
        df = pd.read_sql(text(query), self.engine, params=params)
        logger.info("해외 종목 조회: %d건 (exchange=%s, country=%s)", len(df), exchange, country)
        return df

    def get_overseas_daily_prices(
        self, stock_code: str, exchange: str,
        start_date: str | None = None, end_date: str | None = None,
    ) -> pd.DataFrame:
        """해외 일봉 시세를 조회한다."""
        query = (
            "SELECT * FROM overseas_daily_prices "
            "WHERE stock_code = :code AND exchange = :exchange"
        )
        params: dict = {"code": stock_code, "exchange": exchange.upper()}
        if start_date:
            query += " AND trade_date >= :start"
            params["start"] = start_date
        if end_date:
            query += " AND trade_date <= :end"
            params["end"] = end_date
        query += " ORDER BY trade_date"
        return pd.read_sql(text(query), self.engine, params=params)

    def get_overseas_financial_metrics(
        self, stock_code: str, exchange: str,
    ) -> pd.DataFrame:
        """해외 재무지표를 조회한다."""
        query = (
            "SELECT * FROM overseas_financial_metrics "
            "WHERE stock_code = :code AND exchange = :exchange "
            "ORDER BY fiscal_year DESC"
        )
        params = {"code": stock_code, "exchange": exchange.upper()}
        return pd.read_sql(text(query), self.engine, params=params)

    def get_overseas_financial_metrics_cached(
        self, stock_code: str, exchange: str,
    ) -> dict:
        """해외 재무지표를 캐시에서 조회한다.

        오늘 날짜에 저장된 데이터가 있으면 반환, 없으면 빈 딕셔너리.

        Returns:
            재무지표 딕셔너리. 캐시 미스 시 빈 딕셔너리.
        """
        today = datetime.now().strftime("%Y-%m-%d")
        query = text(
            "SELECT * FROM overseas_financial_metrics "
            "WHERE stock_code = :code AND exchange = :exchange "
            "AND DATE(created_at) = :today "
            "ORDER BY fiscal_year DESC LIMIT 1"
        )
        df = pd.read_sql(query, self.engine, params={
            "code": stock_code, "exchange": exchange.upper(), "today": today,
        })
        if df.empty:
            return {}

        row = df.iloc[0]
        return {
            "PER": row.get("per"),
            "PBR": row.get("pbr"),
            "EPS": row.get("eps"),
            "BPS": row.get("bps"),
            "ROE": row.get("roe"),
            "ROA": row.get("roa"),
            "영업이익률": row.get("operating_margin"),
            "부채비율": row.get("debt_ratio"),
            "시가총액": row.get("market_cap"),
            "배당수익률": row.get("dividend_yield"),
            "데이터소스": row.get("data_source"),
            "_from_cache": True,
        }

    # ------------------------------------------------------------------ #
    #  유틸
    # ------------------------------------------------------------------ #

    def _ensure_stock_exists(self, stock_code: str) -> None:
        """종목이 stocks 테이블에 없으면 placeholder를 추가한다."""
        with self.get_session() as session:
            existing = session.get(Stock, stock_code)
            if not existing:
                session.add(Stock(
                    stock_code=stock_code,
                    stock_name=f"종목_{stock_code}",
                ))


# ================================================================== #
#  유틸 함수
# ================================================================== #

def _to_int(value) -> int | None:
    """값을 int로 변환한다. 실패 시 None."""
    if value is None:
        return None
    try:
        if isinstance(value, float) and (value != value):  # NaN
            return None
        return int(value)
    except (ValueError, TypeError):
        return None


def _to_float(value) -> float | None:
    """값을 float로 변환한다. 실패 시 None."""
    if value is None:
        return None
    try:
        f = float(value)
        if f != f:  # NaN
            return None
        return f
    except (ValueError, TypeError):
        return None
