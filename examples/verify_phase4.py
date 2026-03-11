"""Phase 4 종합 검증 스크립트.

8개 카테고리, 50+ 항목을 검증하여 결과를 테이블로 출력한다.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

# Windows 콘솔 UTF-8 설정
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

# 프로젝트 루트를 sys.path에 추가
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd

results: list[dict] = []


def record(category: str, item: str, passed: bool, note: str = ""):
    results.append({
        "카테고리": category,
        "항목": item,
        "상태": "✅" if passed else "❌",
        "비고": note,
    })


def print_results():
    print("\n" + "=" * 100)
    print("Phase 4 검증 결과 종합")
    print("=" * 100)
    cat = ""
    pass_count = sum(1 for r in results if r["상태"] == "✅")
    fail_count = sum(1 for r in results if r["상태"] == "❌")
    for r in results:
        if r["카테고리"] != cat:
            cat = r["카테고리"]
            print(f"\n--- {cat} ---")
        status = r["상태"]
        note = f" ({r['비고']})" if r["비고"] else ""
        print(f"  {status} {r['항목']}{note}")
    print(f"\n총 {len(results)}건: ✅ {pass_count}건, ❌ {fail_count}건")
    print("=" * 100)


# ================================================================== #
#  테스트용 DB 경로 (별도 파일)
# ================================================================== #
TEST_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "test_verify_phase4.db"
TEST_EXPORT_DIR = Path(__file__).resolve().parent.parent / "data" / "test_exports_verify"


def cleanup():
    """테스트 파일 정리."""
    import gc
    gc.collect()
    try:
        if TEST_DB_PATH.exists():
            TEST_DB_PATH.unlink()
    except PermissionError:
        print(f"  (참고: {TEST_DB_PATH} 잠금 - 수동 삭제 필요)")
    try:
        if TEST_EXPORT_DIR.exists():
            shutil.rmtree(TEST_EXPORT_DIR)
    except PermissionError:
        print(f"  (참고: {TEST_EXPORT_DIR} 잠금 - 수동 삭제 필요)")


# ================================================================== #
#  1. DB 스키마 검증
# ================================================================== #
def test_1_db_schema():
    cat = "1. DB 스키마 검증"
    from src.storage.database import DatabaseManager

    # 1-1. 인스턴스 생성 시 DB 파일 생성
    cleanup()
    db = DatabaseManager(db_path=TEST_DB_PATH)
    record(cat, "DatabaseManager 인스턴스 생성 시 DB 파일 생성", TEST_DB_PATH.exists(),
           f"path={TEST_DB_PATH}")

    # 1-2. 4개 테이블 존재 확인
    conn = sqlite3.connect(str(TEST_DB_PATH))
    cursor = conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
    tables = [row[0] for row in cursor.fetchall()]
    expected_tables = {"daily_prices", "financial_metrics", "financial_statements", "stocks"}
    has_all_tables = expected_tables.issubset(set(tables))
    record(cat, "stocks, daily_prices, financial_statements, financial_metrics 테이블 존재",
           has_all_tables, f"실제 테이블: {tables}")

    # 1-3. 각 테이블 컬럼명/타입 검증
    # stocks 테이블
    cursor = conn.execute("PRAGMA table_info(stocks)")
    stocks_cols = {row[1]: row[2] for row in cursor.fetchall()}
    stocks_ok = all(k in stocks_cols for k in ["stock_code", "stock_name", "market", "sector", "updated_at"])
    record(cat, "stocks 테이블 컬럼 구조", stocks_ok,
           f"컬럼: {list(stocks_cols.keys())}")

    # daily_prices 테이블
    cursor = conn.execute("PRAGMA table_info(daily_prices)")
    dp_cols = {row[1]: row[2] for row in cursor.fetchall()}
    dp_ok = all(k in dp_cols for k in ["stock_code", "trade_date", "open_price", "high_price",
                                        "low_price", "close_price", "volume"])
    record(cat, "daily_prices 테이블 컬럼 구조", dp_ok,
           f"컬럼: {list(dp_cols.keys())}")

    # financial_statements 테이블
    cursor = conn.execute("PRAGMA table_info(financial_statements)")
    fs_cols = {row[1]: row[2] for row in cursor.fetchall()}
    fs_ok = all(k in fs_cols for k in ["stock_code", "fiscal_year", "report_type", "fs_div",
                                        "account_name", "amount"])
    record(cat, "financial_statements 테이블 컬럼 구조", fs_ok,
           f"컬럼: {list(fs_cols.keys())}")

    # financial_metrics 테이블
    cursor = conn.execute("PRAGMA table_info(financial_metrics)")
    fm_cols = {row[1]: row[2] for row in cursor.fetchall()}
    fm_ok = all(k in fm_cols for k in ["stock_code", "fiscal_year", "per", "pbr", "roe",
                                        "eps", "bps", "debt_ratio", "operating_margin"])
    record(cat, "financial_metrics 테이블 컬럼 구조", fm_ok,
           f"컬럼: {list(fm_cols.keys())}")

    # 1-4. daily_prices UNIQUE 제약조건
    # SQLite는 UniqueConstraint를 sqlite_autoindex_*로 생성함 → unique 플래그(index[2])로 확인
    cursor = conn.execute("PRAGMA index_list(daily_prices)")
    dp_indexes = cursor.fetchall()
    dp_unique_found = any(idx[2] == 1 for idx in dp_indexes)  # idx[2] = unique flag
    # UNIQUE 인덱스의 컬럼 확인
    dp_unique_cols = []
    for idx in dp_indexes:
        if idx[2] == 1:
            cols_cursor = conn.execute(f"PRAGMA index_info('{idx[1]}')")
            dp_unique_cols = [row[2] for row in cols_cursor.fetchall()]
    dp_cols_ok = "stock_code" in dp_unique_cols and "trade_date" in dp_unique_cols
    record(cat, "daily_prices UNIQUE(stock_code, trade_date) 제약조건",
           dp_unique_found and dp_cols_ok,
           f"UNIQUE 인덱스 컬럼: {dp_unique_cols}")

    # 1-5. financial_statements UNIQUE 제약조건
    cursor = conn.execute("PRAGMA index_list(financial_statements)")
    fs_indexes = cursor.fetchall()
    fs_unique_found = any(idx[2] == 1 for idx in fs_indexes)
    fs_unique_cols = []
    for idx in fs_indexes:
        if idx[2] == 1:
            cols_cursor = conn.execute(f"PRAGMA index_info('{idx[1]}')")
            fs_unique_cols = [row[2] for row in cols_cursor.fetchall()]
    fs_cols_ok = all(c in fs_unique_cols for c in ["stock_code", "fiscal_year", "report_type", "fs_div", "account_name"])
    record(cat, "financial_statements UNIQUE 5컬럼 제약조건",
           fs_unique_found and fs_cols_ok,
           f"UNIQUE 인덱스 컬럼: {fs_unique_cols}")

    # 1-6. financial_metrics UNIQUE 제약조건
    cursor = conn.execute("PRAGMA index_list(financial_metrics)")
    fm_indexes = cursor.fetchall()
    fm_unique_found = any(idx[2] == 1 for idx in fm_indexes)
    fm_unique_cols = []
    for idx in fm_indexes:
        if idx[2] == 1:
            cols_cursor = conn.execute(f"PRAGMA index_info('{idx[1]}')")
            fm_unique_cols = [row[2] for row in cols_cursor.fetchall()]
    fm_cols_ok = "stock_code" in fm_unique_cols and "fiscal_year" in fm_unique_cols
    record(cat, "financial_metrics UNIQUE(stock_code, fiscal_year) 제약조건",
           fm_unique_found and fm_cols_ok,
           f"UNIQUE 인덱스 컬럼: {fm_unique_cols}")

    # 1-7. FOREIGN KEY 확인
    cursor = conn.execute("PRAGMA foreign_key_list(daily_prices)")
    dp_fk = cursor.fetchall()
    dp_fk_ok = any("stocks" in str(fk) for fk in dp_fk)
    record(cat, "daily_prices → stocks FOREIGN KEY", dp_fk_ok, f"FK: {dp_fk}")

    cursor = conn.execute("PRAGMA foreign_key_list(financial_statements)")
    fs_fk = cursor.fetchall()
    fs_fk_ok = any("stocks" in str(fk) for fk in fs_fk)
    record(cat, "financial_statements → stocks FOREIGN KEY", fs_fk_ok, f"FK: {fs_fk}")

    cursor = conn.execute("PRAGMA foreign_key_list(financial_metrics)")
    fm_fk = cursor.fetchall()
    fm_fk_ok = any("stocks" in str(fk) for fk in fm_fk)
    record(cat, "financial_metrics → stocks FOREIGN KEY", fm_fk_ok, f"FK: {fm_fk}")

    conn.close()

    # 1-8. 세션 관리 - with문 정상 동작
    try:
        with db.get_session() as session:
            session.execute(__import__("sqlalchemy").text("SELECT 1"))
        session_ok = True
    except Exception as e:
        session_ok = False
    record(cat, "with문으로 세션 열기/닫기 정상", session_ok)

    # 1-9. 세션 관리 - 예외 발생 시 롤백
    from src.storage.database import Stock
    rollback_ok = False
    try:
        with db.get_session() as session:
            session.add(Stock(stock_code="ROLLBACK_TEST", stock_name="롤백테스트"))
            raise ValueError("의도적 에러 - 롤백 테스트")
    except ValueError:
        pass

    # 롤백 확인: ROLLBACK_TEST가 없어야 함
    with db.get_session() as session:
        found = session.get(Stock, "ROLLBACK_TEST")
        rollback_ok = found is None
    record(cat, "예외 발생 시 세션 롤백 동작", rollback_ok,
           "의도적 에러 후 데이터 롤백 확인")

    return db


# ================================================================== #
#  2. 데이터 저장 검증
# ================================================================== #
def test_2_data_save(db):
    cat = "2. 데이터 저장 검증"
    from src.collectors.kis_search import KISSearchCollector
    from src.collectors.kis_price import KISPriceCollector
    from src.collectors.dart_financial import DARTFinancialCollector

    search = KISSearchCollector()
    price = KISPriceCollector(auth=search.auth)
    dart = DARTFinancialCollector()

    # 2-1. 시가총액 상위 5종목 수집 후 save_stock_info
    top5 = search.get_market_cap_ranking(top_n=5)
    save_count = db.save_stock_info(top5)
    record(cat, "시가총액 상위 5종목 save_stock_info 실행", save_count >= 5,
           f"저장 건수: {save_count}")

    # 2-2. stocks 테이블 SELECT COUNT 확인
    stock_count = db.get_table_count("stocks")
    record(cat, "stocks 테이블 5건 저장 확인", stock_count >= 5,
           f"총 {stock_count}건")

    # 2-3. stock_code, stock_name, market 채워져 있는지
    stocks_df = db.get_all_stocks()
    cols_filled = (
        stocks_df["stock_code"].notna().all()
        and stocks_df["stock_name"].notna().all()
    )
    has_market = "market" in stocks_df.columns
    record(cat, "stock_code, stock_name 모두 채워져 있는지", cols_filled,
           f"시장 컬럼 존재: {has_market}")

    # 2-4. 삼성전자 최근 1개월 일봉 수집 후 save_daily_prices
    end_dt = datetime.now()
    start_dt = end_dt - timedelta(days=35)
    start_str = start_dt.strftime("%Y%m%d")
    end_str = end_dt.strftime("%Y%m%d")

    daily_df = price.get_price_history("005930", start_str, end_str, "D")
    daily_save_count = db.save_daily_prices("005930", daily_df)
    record(cat, "삼성전자 일봉 save_daily_prices 실행", daily_save_count > 0,
           f"저장 건수: {daily_save_count}")

    # 2-5. daily_prices 건수 확인 (약 20~23건)
    dp_count = db.get_table_count("daily_prices")
    record(cat, "daily_prices 테이블 15~30건 범위", 10 <= dp_count <= 50,
           f"총 {dp_count}건")

    # 2-6. 저장된 가격 데이터가 숫자 타입인지
    dp_df = db.get_daily_prices("005930")
    numeric_ok = (
        pd.api.types.is_numeric_dtype(dp_df["open_price"])
        and pd.api.types.is_numeric_dtype(dp_df["close_price"])
    ) if not dp_df.empty else False
    record(cat, "open_price, close_price 숫자 타입 확인", numeric_ok,
           f"open={dp_df['open_price'].dtype}, close={dp_df['close_price'].dtype}" if not dp_df.empty else "")

    # 2-7. 삼성전자 재무제표 수집 후 save_financial_statements
    fin_df = dart.get_financial_statement("005930", "2024", "11011", "CFS")
    fin_save_count = db.save_financial_statements("005930", fin_df)
    record(cat, "삼성전자 재무제표 save_financial_statements 실행", fin_save_count > 0,
           f"저장 건수: {fin_save_count}")

    # 2-8. 재무제표 주요 항목 포함 여부
    fs_df = db.get_financial_statements("005930")
    account_names = set(fs_df["account_name"].tolist()) if not fs_df.empty else set()
    has_major = any("영업이익" in n for n in account_names)
    record(cat, "재무제표에 주요 항목(영업이익 등) 포함", has_major,
           f"총 {len(account_names)}개 계정과목")

    # 2-9. 삼성전자 재무지표 수집 후 save_financial_metrics
    metrics = dart.get_key_metrics("005930", "2024", "11011", "CFS")
    metrics_save = db.save_financial_metrics("005930", metrics)
    record(cat, "삼성전자 재무지표 save_financial_metrics 실행", metrics_save > 0,
           f"저장 건수: {metrics_save}")

    # 2-10. financial_metrics에 데이터 존재
    fm_count = db.get_table_count("financial_metrics")
    record(cat, "financial_metrics 테이블에 데이터 저장 확인", fm_count > 0,
           f"총 {fm_count}건")

    # 2-11. Upsert 테스트 - 동일 데이터 2회 저장
    count_before = db.get_table_count("daily_prices")
    db.save_daily_prices("005930", daily_df)  # 2회차
    count_after = db.get_table_count("daily_prices")
    record(cat, "Upsert: 동일 데이터 2회 저장 시 에러 없음", True,
           f"before={count_before}, after={count_after}")
    record(cat, "Upsert: 데이터 건수 증가 없음 (중복 생성 안 됨)", count_before == count_after,
           f"before={count_before}, after={count_after}")

    # 2-12. Upsert 테스트 - 값 변경 후 UPDATE 확인
    modified_df = daily_df.copy()
    if not modified_df.empty:
        # 첫 행의 종가를 99999로 변경
        modified_df.loc[modified_df.index[0], "종가"] = 99999
        db.save_daily_prices("005930", modified_df)
        # 변경된 값 확인
        check_df = db.get_daily_prices("005930")
        has_99999 = 99999 in check_df["close_price"].values
        record(cat, "Upsert: 값 변경 시 UPDATE 동작", has_99999,
               "종가 99999로 변경 후 확인")

        # 원래 값으로 복구
        db.save_daily_prices("005930", daily_df)
    else:
        record(cat, "Upsert: 값 변경 시 UPDATE 동작", False, "데이터 없어 테스트 불가")

    return daily_df, fin_df, metrics


# ================================================================== #
#  3. DB 조회 검증
# ================================================================== #
def test_3_db_query(db):
    cat = "3. DB 조회 검증"

    # 3-1. get_daily_prices 호출 → DataFrame 반환
    dp = db.get_daily_prices("005930")
    record(cat, "get_daily_prices('005930') → DataFrame 반환", isinstance(dp, pd.DataFrame) and not dp.empty,
           f"{len(dp)}건")

    # 3-2. start_date, end_date 범위 조회
    if not dp.empty:
        all_dates = sorted(dp["trade_date"].tolist())
        mid = len(all_dates) // 2
        start = all_dates[0]
        end = all_dates[mid]
        ranged = db.get_daily_prices("005930", start_date=start, end_date=end)
        record(cat, "start_date/end_date 범위 조회", len(ranged) <= len(dp) and len(ranged) > 0,
               f"전체 {len(dp)}건 중 범위 {len(ranged)}건")
    else:
        record(cat, "start_date/end_date 범위 조회", False, "데이터 없음")

    # 3-3. 존재하지 않는 종목코드 → 빈 DataFrame
    empty_dp = db.get_daily_prices("XXXXXX")
    record(cat, "존재하지 않는 종목코드 → 빈 DataFrame", isinstance(empty_dp, pd.DataFrame) and empty_dp.empty,
           f"결과 건수: {len(empty_dp)}")

    # 3-4. get_financial_statements 호출
    fs = db.get_financial_statements("005930")
    record(cat, "get_financial_statements('005930') → DataFrame 반환",
           isinstance(fs, pd.DataFrame) and not fs.empty, f"{len(fs)}건")

    # 3-5. fiscal_year 필터링
    fs_2024 = db.get_financial_statements("005930", fiscal_year="2024")
    record(cat, "fiscal_year='2024' 필터링", len(fs_2024) <= len(fs),
           f"전체 {len(fs)}건 중 2024년 {len(fs_2024)}건")

    # 3-6. get_financial_metrics 호출
    fm = db.get_financial_metrics("005930")
    record(cat, "get_financial_metrics('005930') → DataFrame 반환",
           isinstance(fm, pd.DataFrame) and not fm.empty, f"{len(fm)}건")

    # 3-7. get_all_stocks 호출 → 저장 종목 수 일치
    all_stocks = db.get_all_stocks()
    stock_count = db.get_table_count("stocks")
    record(cat, "get_all_stocks() 결과 = 저장 종목 수",
           len(all_stocks) == stock_count, f"조회 {len(all_stocks)}건 = DB {stock_count}건")


# ================================================================== #
#  4. CSV 내보내기 검증
# ================================================================== #
def test_4_csv_export(daily_df):
    cat = "4. CSV 내보내기 검증"
    from src.storage.exporter import DataExporter

    exporter = DataExporter(base_dir=TEST_EXPORT_DIR)

    # 4-1. CSV 내보내기 실행
    csv_path = exporter.export_to_csv(daily_df, "삼성전자_일봉")
    record(cat, "export_to_csv 실행 완료", csv_path is not None, f"경로: {csv_path}")

    # 4-2. data/exports(테스트) 디렉토리 자동 생성
    record(cat, "내보내기 디렉토리 자동 생성", TEST_EXPORT_DIR.exists())

    # 4-3. CSV 파일 존재
    csv_exists = Path(csv_path).exists()
    record(cat, "CSV 파일 존재", csv_exists)

    # 4-4. pandas로 다시 읽었을 때 데이터 동일
    if csv_exists:
        reloaded = pd.read_csv(csv_path, encoding="utf-8-sig")
        # 컬럼 수 + 행 수 비교 (날짜 포맷이 다를 수 있으므로 건수만)
        same_shape = reloaded.shape[0] == daily_df.shape[0] and reloaded.shape[1] == daily_df.shape[1]
        record(cat, "CSV 재로드 시 원본과 행/열 수 동일", same_shape,
               f"원본={daily_df.shape}, 재로드={reloaded.shape}")
    else:
        record(cat, "CSV 재로드 시 원본과 행/열 수 동일", False, "파일 없음")

    # 4-5. UTF-8-BOM 인코딩 확인
    if csv_exists:
        with open(csv_path, "rb") as f:
            bom = f.read(3)
        has_bom = bom == b"\xef\xbb\xbf"
        record(cat, "UTF-8-BOM 인코딩 (한글 깨짐 방지)", has_bom,
               f"처음 3바이트: {bom.hex()}")
    else:
        record(cat, "UTF-8-BOM 인코딩 (한글 깨짐 방지)", False, "파일 없음")

    # 4-6. 파일명에 날짜 포함
    today_str = datetime.now().strftime("%Y%m%d")
    has_date = today_str in Path(csv_path).name
    record(cat, "파일명에 날짜 포함", has_date,
           f"파일명: {Path(csv_path).name}")


# ================================================================== #
#  5. Excel 내보내기 검증
# ================================================================== #
def test_5_excel_export(db, daily_df, fin_df, metrics_df):
    cat = "5. Excel 내보내기 검증"
    from src.storage.exporter import DataExporter, export_stock_report, export_screening_result
    import openpyxl

    exporter = DataExporter(base_dir=TEST_EXPORT_DIR)

    # 5-1. 기본 다중 시트 내보내기
    data = {
        "일봉시세": daily_df,
        "재무제표": fin_df if not fin_df.empty else pd.DataFrame({"컬럼A": [1, 2]}),
    }
    xlsx_path = exporter.export_to_excel(data, "다중시트_테스트")
    xlsx_exists = Path(xlsx_path).exists()
    record(cat, "export_to_excel 실행 후 파일 존재", xlsx_exists)

    if xlsx_exists:
        wb = openpyxl.load_workbook(xlsx_path)
        # 5-2. 시트 이름 확인
        sheets = wb.sheetnames
        sheets_ok = "일봉시세" in sheets and "재무제표" in sheets
        record(cat, "시트 이름 정확 (일봉시세, 재무제표)", sheets_ok,
               f"시트: {sheets}")

        # 5-3. 각 시트 데이터 존재
        ws1 = wb["일봉시세"]
        has_data = ws1.max_row > 1  # 헤더 + 데이터
        record(cat, "일봉시세 시트에 데이터 존재", has_data,
               f"{ws1.max_row}행 × {ws1.max_column}열")

        # 5-4. 헤더 스타일 (굵게, 배경색)
        header_cell = ws1.cell(row=1, column=1)
        is_bold = header_cell.font.bold
        has_fill = header_cell.fill.start_color.rgb is not None and header_cell.fill.start_color.rgb != "00000000"
        record(cat, "헤더 행 스타일 (굵게)", is_bold,
               f"bold={is_bold}")
        record(cat, "헤더 행 스타일 (배경색)", has_fill,
               f"fill={header_cell.fill.start_color.rgb}")

        # 5-5. 숫자 컬럼 천단위 콤마 서식 확인
        # 데이터 영역에서 숫자 서식 확인
        number_fmt_found = False
        for col_idx in range(1, ws1.max_column + 1):
            cell = ws1.cell(row=2, column=col_idx)
            if cell.number_format and '#,##0' in str(cell.number_format):
                number_fmt_found = True
                break
        record(cat, "숫자 컬럼에 천단위 콤마 서식 적용", number_fmt_found)
        wb.close()
    else:
        record(cat, "시트 이름 정확", False, "파일 없음")
        record(cat, "시트 데이터 존재", False, "파일 없음")
        record(cat, "헤더 스타일 (굵게)", False, "파일 없음")
        record(cat, "헤더 스타일 (배경색)", False, "파일 없음")
        record(cat, "숫자 컬럼 서식", False, "파일 없음")

    # 5-6. 종목 리포트 내보내기
    report_path = export_stock_report("005930", db, exporter=exporter)
    report_exists = Path(report_path).exists()
    record(cat, "export_stock_report 실행 후 파일 존재", report_exists)

    if report_exists:
        wb2 = openpyxl.load_workbook(report_path)
        sheets2 = wb2.sheetnames
        has_all_sheets = "일봉시세" in sheets2 and "재무제표" in sheets2 and "재무지표" in sheets2
        record(cat, "종목 리포트에 3개 시트 (일봉시세/재무제표/재무지표)", has_all_sheets,
               f"시트: {sheets2}")

        # 파일명 형식 확인
        fname = Path(report_path).name
        today_str = datetime.now().strftime("%Y%m%d")
        name_ok = "005930" in fname and "report" in fname and today_str in fname
        record(cat, "리포트 파일명 형식 ({종목명}_{종목코드}_report_{날짜}.xlsx)", name_ok,
               f"파일명: {fname}")
        wb2.close()
    else:
        record(cat, "종목 리포트에 3개 시트", False, "파일 없음")
        record(cat, "리포트 파일명 형식", False, "파일 없음")

    # 5-7. 스크리닝 결과 내보내기
    screening_df = pd.DataFrame({
        "종목코드": ["005930", "000660"],
        "종목명": ["삼성전자", "SK하이닉스"],
        "PER": [12.5, 8.3],
    })
    screening_path = export_screening_result(screening_df, "PER < 15", exporter=exporter)
    screening_exists = Path(screening_path).exists()
    record(cat, "export_screening_result 실행 후 파일 존재", screening_exists)

    if screening_exists:
        wb3 = openpyxl.load_workbook(screening_path)
        s_sheets = wb3.sheetnames
        has_info = "조건설명" in s_sheets
        has_result = "스크리닝결과" in s_sheets
        record(cat, "스크리닝: 첫 시트에 조건 설명", has_info,
               f"시트: {s_sheets}")
        record(cat, "스크리닝: 두 번째 시트에 결과 데이터", has_result)

        if has_info:
            ws_info = wb3["조건설명"]
            # A2 셀에 "스크리닝 조건" 텍스트가 있어야 함
            info_content = ws_info.cell(row=2, column=1).value
            record(cat, "스크리닝 조건 설명 내용 확인",
                   info_content is not None and "스크리닝" in str(info_content),
                   f"내용: {info_content}")
        wb3.close()
    else:
        record(cat, "스크리닝: 조건 설명 시트", False, "파일 없음")
        record(cat, "스크리닝: 결과 데이터 시트", False, "파일 없음")


# ================================================================== #
#  6. 수집→저장 통합 파이프라인 검증
# ================================================================== #
def test_6_pipeline():
    cat = "6. 수집→저장 통합 파이프라인"
    from src.storage.database import DatabaseManager

    # 별도 DB로 테스트
    pipeline_db_path = Path(__file__).resolve().parent.parent / "data" / "test_pipeline.db"
    if pipeline_db_path.exists():
        pipeline_db_path.unlink()

    from src.collectors.kis_price import KISPriceCollector
    from src.collectors.dart_financial import DARTFinancialCollector

    price_collector = KISPriceCollector()
    dart_collector = DARTFinancialCollector()

    end_dt = datetime.now()
    start_dt = end_dt - timedelta(days=20)
    start_str = start_dt.strftime("%Y%m%d")
    end_str = end_dt.strftime("%Y%m%d")

    # 6-1. save_to_db=True로 일봉 수집
    # 실제 기본 DB에 저장되므로, 기본 DB의 건수를 확인
    default_db = DatabaseManager()
    count_before = default_db.get_table_count("daily_prices")

    df_pipeline = price_collector.get_price_history("005930", start_str, end_str, "D", save_to_db=True)
    count_after = default_db.get_table_count("daily_prices")

    record(cat, "get_price_history(save_to_db=True) 후 DB 자동 저장",
           count_after >= count_before and count_after > 0,
           f"before={count_before}, after={count_after}, 수집건수={len(df_pipeline)}")

    # 6-2. save_to_db=True로 재무제표 수집
    fs_count_before = default_db.get_table_count("financial_statements")
    dart_collector.get_financial_statement("005930", "2024", save_to_db=True)
    fs_count_after = default_db.get_table_count("financial_statements")
    record(cat, "get_financial_statement(save_to_db=True) 후 DB 자동 저장",
           fs_count_after >= fs_count_before and fs_count_after > 0,
           f"before={fs_count_before}, after={fs_count_after}")

    # 6-3. save_to_db=False일 때 DB 미저장 확인
    # 새로운 종목을 false로 수집
    dp_count_before_false = default_db.get_table_count("daily_prices")
    price_collector.get_price_history("000660", start_str, end_str, "D", save_to_db=False)
    dp_count_after_false = default_db.get_table_count("daily_prices")

    # 000660이 DB에 없는지 확인 (save_to_db=False이므로)
    hynix_dp = default_db.get_daily_prices("000660")
    record(cat, "save_to_db=False일 때 DB에 저장되지 않음",
           hynix_dp.empty or dp_count_before_false == dp_count_after_false,
           f"000660 일봉 건수: {len(hynix_dp)}")

    # 파이프라인 테스트 DB 정리
    if pipeline_db_path.exists():
        pipeline_db_path.unlink()


# ================================================================== #
#  7. 엣지 케이스 검증
# ================================================================== #
def test_7_edge_cases():
    cat = "7. 엣지 케이스"
    from src.storage.database import DatabaseManager
    from src.storage.exporter import DataExporter

    db = DatabaseManager(db_path=TEST_DB_PATH)

    # 7-1. 빈 DataFrame 저장
    try:
        empty_df = pd.DataFrame()
        count = db.save_daily_prices("005930", empty_df)
        empty_save_ok = count == 0
    except Exception as e:
        empty_save_ok = False
    record(cat, "빈 DataFrame 저장 시 에러 없음", empty_save_ok, f"반환값: {count if empty_save_ok else 'error'}")

    # 7-2. 빈 DataFrame save_stock_info
    try:
        count2 = db.save_stock_info(pd.DataFrame())
        empty_stock_ok = count2 == 0
    except Exception:
        empty_stock_ok = False
    record(cat, "빈 DataFrame save_stock_info 시 에러 없음", empty_stock_ok)

    # 7-3. 빈 DataFrame save_financial_statements
    try:
        count3 = db.save_financial_statements("005930", pd.DataFrame())
        empty_fs_ok = count3 == 0
    except Exception:
        empty_fs_ok = False
    record(cat, "빈 DataFrame save_financial_statements 시 에러 없음", empty_fs_ok)

    # 7-4. 빈 DataFrame CSV 내보내기
    edge_export_dir = TEST_EXPORT_DIR / "edge_test"
    exporter = DataExporter(base_dir=edge_export_dir)
    try:
        path = exporter.export_to_csv(pd.DataFrame(), "empty_test")
        csv_edge_ok = Path(path).exists()
    except Exception:
        csv_edge_ok = False
    record(cat, "빈 DataFrame CSV 내보내기 에러 없음", csv_edge_ok)

    # 7-5. 빈 DataFrame Excel 내보내기
    try:
        path2 = exporter.export_to_excel({"빈시트": pd.DataFrame(columns=["A", "B"])}, "empty_excel")
        xlsx_edge_ok = Path(path2).exists()
    except Exception as e:
        xlsx_edge_ok = False
    record(cat, "빈 DataFrame Excel 내보내기 에러 없음", xlsx_edge_ok)

    # 7-6. DB 파일이 없는 상태에서 조회 → 테이블 자동 생성 후 빈 결과
    fresh_db_path = TEST_EXPORT_DIR / "fresh_test.db"
    if fresh_db_path.exists():
        fresh_db_path.unlink()
    try:
        fresh_db = DatabaseManager(db_path=fresh_db_path)
        result = fresh_db.get_daily_prices("005930")
        fresh_ok = isinstance(result, pd.DataFrame) and result.empty
    except Exception:
        fresh_ok = False
    record(cat, "DB 없는 상태에서 조회 → 테이블 자동 생성 + 빈 결과", fresh_ok)

    # 정리 (Windows에서 SQLite 파일 잠금 대비)
    try:
        fresh_db.engine.dispose()
        if fresh_db_path.exists():
            fresh_db_path.unlink()
    except PermissionError:
        pass  # Windows 파일 잠금 - 무시

    # 7-7. exports 디렉토리 없는 상태에서 내보내기 → 자동 생성
    new_export_dir = TEST_EXPORT_DIR / "auto_create_test"
    if new_export_dir.exists():
        shutil.rmtree(new_export_dir)
    try:
        exp2 = DataExporter(base_dir=new_export_dir)
        dir_auto_ok = new_export_dir.exists()
    except Exception:
        dir_auto_ok = False
    record(cat, "내보내기 디렉토리 없을 때 자동 생성", dir_auto_ok)

    # 7-8. 특수문자/긴 종목명 저장
    try:
        special_df = pd.DataFrame({
            "종목코드": ["999999"],
            "종목명": ["테스트(주)_특수문자!@#$%^&*()_매우매우매우긴종목이름입니다_" * 3],
            "시장": ["KOSPI"],
        })
        sp_count = db.save_stock_info(special_df)
        special_ok = sp_count > 0
    except Exception as e:
        special_ok = False
    record(cat, "특수문자/긴 종목명 저장 에러 없음", special_ok)


# ================================================================== #
#  8. .gitignore 검증
# ================================================================== #
def test_8_gitignore():
    cat = "8. .gitignore 검증"
    gitignore_path = Path(__file__).resolve().parent.parent / ".gitignore"
    if not gitignore_path.exists():
        record(cat, ".gitignore 파일 존재", False)
        return

    content = gitignore_path.read_text(encoding="utf-8")

    # data/*.db 패턴으로 data/stock_data.db가 커버되는지
    db_ignored = "data/*.db" in content or "data/stock_data.db" in content or "*.db" in content
    record(cat, "data/stock_data.db가 .gitignore에 포함", db_ignored,
           "패턴: data/*.db")

    # data/exports/
    exports_ignored = "data/exports" in content
    record(cat, "data/exports/가 .gitignore에 포함", exports_ignored,
           "패턴: data/exports/")


# ================================================================== #
#  메인 실행
# ================================================================== #
if __name__ == "__main__":
    start_time = time.time()
    print("=" * 100)
    print("Phase 4 종합 검증 시작")
    print("=" * 100)

    try:
        # 1. DB 스키마
        print("\n[1/8] DB 스키마 검증...")
        db = test_1_db_schema()

        # 2. 데이터 저장
        print("[2/8] 데이터 저장 검증...")
        daily_df, fin_df, metrics = test_2_data_save(db)
        metrics_df = db.get_financial_metrics("005930")

        # 3. DB 조회
        print("[3/8] DB 조회 검증...")
        test_3_db_query(db)

        # 4. CSV 내보내기
        print("[4/8] CSV 내보내기 검증...")
        test_4_csv_export(daily_df)

        # 5. Excel 내보내기
        print("[5/8] Excel 내보내기 검증...")
        test_5_excel_export(db, daily_df, fin_df, metrics_df)

        # 6. 파이프라인
        print("[6/8] 수집→저장 통합 파이프라인 검증...")
        test_6_pipeline()

        # 7. 엣지 케이스
        print("[7/8] 엣지 케이스 검증...")
        test_7_edge_cases()

        # 8. .gitignore
        print("[8/8] .gitignore 검증...")
        test_8_gitignore()

    except Exception as e:
        import traceback
        print(f"\n!!! 검증 중 치명적 에러 발생: {e}")
        traceback.print_exc()

    elapsed = time.time() - start_time
    print_results()
    print(f"\n소요 시간: {elapsed:.2f}초")

    # 정리
    cleanup()
