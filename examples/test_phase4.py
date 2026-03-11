"""Phase 4 통합 테스트 스크립트.

DB 초기화, 수집→저장, 조회, 중복 upsert, 내보내기를 순서대로 검증한다.

실행 방법:
    프로젝트 루트에서 실행:
    $ python examples/test_phase4.py
"""

from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

# 프로젝트 루트를 sys.path에 추가
_project_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_project_root))

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from src.utils.logger import get_logger

logger = get_logger("test_phase4")
console = Console()

# 테스트용 DB 파일 (기존 DB를 건드리지 않도록 별도 경로)
TEST_DB_PATH = _project_root / "data" / "test_phase4.db"


# ================================================================== #
#  1. DB 초기화
# ================================================================== #

def test_db_init() -> bool:
    """DatabaseManager로 DB 생성 및 테이블 자동 생성을 확인한다."""
    console.rule("[bold blue]1. DB 초기화 테스트")

    try:
        # 기존 테스트 DB 삭제
        if TEST_DB_PATH.exists():
            os.remove(TEST_DB_PATH)
            console.print(f"  기존 테스트 DB 삭제: {TEST_DB_PATH}")

        from src.storage.database import DatabaseManager

        db = DatabaseManager(db_path=TEST_DB_PATH)
        console.print(f"  DB 생성 완료: {TEST_DB_PATH}")
        console.print(f"  파일 존재: {TEST_DB_PATH.exists()}")

        # 테이블 확인
        from sqlalchemy import inspect
        inspector = inspect(db.engine)
        tables = inspector.get_table_names()
        console.print(f"  생성된 테이블: {tables}")

        expected = {"stocks", "daily_prices", "financial_statements", "financial_metrics"}
        missing = expected - set(tables)
        if missing:
            console.print(f"[red]  누락된 테이블: {missing}[/red]")
            return False

        console.print("[green]  4개 테이블 모두 생성됨[/green]")
        logger.info("DB 초기화 테스트 성공")
        return True

    except Exception as e:
        logger.error("DB 초기화 실패: %s", e)
        console.print(f"[red]DB 초기화 실패: {e}[/red]")
        return False


# ================================================================== #
#  2. 데이터 수집 → DB 저장
# ================================================================== #

def test_collect_and_save() -> bool:
    """시가총액 상위 5종목 수집 후 DB에 저장한다."""
    console.rule("[bold blue]2. 데이터 수집 → DB 저장 테스트")

    try:
        from src.auth.kis_auth import KISAuth
        from src.collectors.kis_price import KISPriceCollector
        from src.collectors.kis_search import KISSearchCollector
        from src.auth.dart_auth import DARTAuth
        from src.collectors.dart_financial import DARTFinancialCollector
        from src.storage.database import DatabaseManager

        db = DatabaseManager(db_path=TEST_DB_PATH)
        kis_auth = KISAuth()

        # 2-1. 시가총액 상위 5종목 수집 → stocks 저장
        console.print("\n[cyan]2-1. 시가총액 상위 5종목 수집 → stocks 저장[/cyan]")
        search = KISSearchCollector(auth=kis_auth)
        df_cap = search.get_market_cap_ranking(market="ALL", top_n=5)

        if df_cap.empty:
            console.print("[yellow]  시가총액 순위 데이터 없음 (모의투자 제한). 하드코딩 종목 사용.[/yellow]")
            import pandas as pd
            df_cap = pd.DataFrame([
                {"종목코드": "005930", "종목명": "삼성전자", "시장": "KOSPI"},
                {"종목코드": "000660", "종목명": "SK하이닉스", "시장": "KOSPI"},
                {"종목코드": "373220", "종목명": "LG에너지솔루션", "시장": "KOSPI"},
                {"종목코드": "005490", "종목명": "POSCO홀딩스", "시장": "KOSPI"},
                {"종목코드": "035420", "종목명": "NAVER", "시장": "KOSPI"},
            ])

        saved_stocks = db.save_stock_info(df_cap)
        console.print(f"  stocks 저장: {saved_stocks}건")

        stock_codes = df_cap["종목코드"].tolist()[:5]
        console.print(f"  대상 종목: {stock_codes}")

        # 2-2. 상위 5종목 일봉 수집 → daily_prices 저장
        console.print("\n[cyan]2-2. 일봉 수집 → daily_prices 저장[/cyan]")
        price_collector = KISPriceCollector(auth=kis_auth)
        end_date = datetime.now().strftime("%Y%m%d")
        start_date = (datetime.now() - timedelta(days=30)).strftime("%Y%m%d")

        total_prices = 0
        for code in stock_codes:
            try:
                df_daily = price_collector.get_price_history(code, start_date, end_date)
                if not df_daily.empty:
                    saved = db.save_daily_prices(code, df_daily)
                    total_prices += saved
                    console.print(f"  {code}: {saved}건 저장")
            except Exception as e:
                console.print(f"  [yellow]{code}: 조회 실패 ({e})[/yellow]")

        console.print(f"  daily_prices 총 저장: {total_prices}건")

        # 2-3. 재무제표 수집 → financial_statements 저장
        console.print("\n[cyan]2-3. 재무제표 수집 → financial_statements 저장[/cyan]")
        dart_auth = DARTAuth()
        dart_collector = DARTFinancialCollector(auth=dart_auth)

        total_fin = 0
        for code in stock_codes[:3]:  # API 호출 부담 줄이기 위해 3개만
            try:
                df_fin = dart_collector.get_financial_statement(code, "2023")
                if not df_fin.empty:
                    save_df = df_fin.copy()
                    save_df["fiscal_year"] = "2023"
                    save_df["report_type"] = "11011"
                    save_df["fs_div"] = "CFS"
                    saved = db.save_financial_statements(code, save_df)
                    total_fin += saved
                    console.print(f"  {code}: {saved}건 저장")
            except Exception as e:
                console.print(f"  [yellow]{code}: 재무 조회 실패 ({e})[/yellow]")

        console.print(f"  financial_statements 총 저장: {total_fin}건")

        # 2-4. 재무지표 저장
        console.print("\n[cyan]2-4. 재무지표 → financial_metrics 저장[/cyan]")
        total_metrics = 0
        for code in stock_codes[:3]:
            try:
                metrics = dart_collector.get_key_metrics(code, "2023")
                saved = db.save_financial_metrics(code, metrics)
                total_metrics += saved
                console.print(f"  {code}: ROE={metrics.get('ROE')}, ROA={metrics.get('ROA')}")
            except Exception as e:
                console.print(f"  [yellow]{code}: 지표 조회 실패 ({e})[/yellow]")

        console.print(f"  financial_metrics 총 저장: {total_metrics}건")

        logger.info("수집→저장 테스트 성공")
        return True

    except Exception as e:
        logger.error("수집→저장 실패: %s", e)
        console.print(f"[red]수집→저장 실패: {e}[/red]")
        return False


# ================================================================== #
#  3. DB 조회 테스트
# ================================================================== #

def test_db_query() -> bool:
    """DB에 저장된 데이터를 조회한다."""
    console.rule("[bold blue]3. DB 조회 테스트")

    try:
        from src.storage.database import DatabaseManager

        db = DatabaseManager(db_path=TEST_DB_PATH)

        # 3-1. 전체 종목 리스트
        console.print("\n[cyan]3-1. 전체 종목 리스트[/cyan]")
        df_stocks = db.get_all_stocks()
        console.print(f"  종목 수: {len(df_stocks)}")
        if not df_stocks.empty:
            table = Table(title="종목 리스트")
            table.add_column("종목코드")
            table.add_column("종목명")
            table.add_column("시장")
            for _, row in df_stocks.iterrows():
                table.add_row(
                    str(row.get("stock_code", "")),
                    str(row.get("stock_name", "")),
                    str(row.get("market", "-")),
                )
            console.print(table)

        # 3-2. 삼성전자 일봉
        console.print("\n[cyan]3-2. 삼성전자 일봉 데이터[/cyan]")
        df_daily = db.get_daily_prices("005930")
        console.print(f"  일봉 건수: {len(df_daily)}")
        if not df_daily.empty:
            table = Table(title="삼성전자 일봉 (최근 5일)")
            for col in ["trade_date", "open_price", "high_price", "low_price", "close_price", "volume"]:
                if col in df_daily.columns:
                    table.add_column(col, justify="right" if col != "trade_date" else "left")
            for _, row in df_daily.tail(5).iterrows():
                vals = []
                for col in ["trade_date", "open_price", "high_price", "low_price", "close_price", "volume"]:
                    if col in df_daily.columns:
                        v = row[col]
                        if isinstance(v, (int, float)) and v == v:
                            vals.append(f"{int(v):,}")
                        else:
                            vals.append(str(v))
                table.add_row(*vals)
            console.print(table)

        # 3-3. 삼성전자 재무제표
        console.print("\n[cyan]3-3. 삼성전자 재무제표[/cyan]")
        df_fin = db.get_financial_statements("005930", fiscal_year="2023")
        console.print(f"  재무제표 건수: {len(df_fin)}")

        # 3-4. 삼성전자 재무지표
        console.print("\n[cyan]3-4. 삼성전자 재무지표[/cyan]")
        df_metrics = db.get_financial_metrics("005930")
        console.print(f"  재무지표 건수: {len(df_metrics)}")
        if not df_metrics.empty:
            for _, row in df_metrics.iterrows():
                console.print(
                    f"  {row.get('fiscal_year')}: "
                    f"ROE={row.get('roe')}, ROA={row.get('roa')}, "
                    f"부채비율={row.get('debt_ratio')}"
                )

        logger.info("DB 조회 테스트 성공")
        return True

    except Exception as e:
        logger.error("DB 조회 실패: %s", e)
        console.print(f"[red]DB 조회 실패: {e}[/red]")
        return False


# ================================================================== #
#  4. 중복 저장 (Upsert) 테스트
# ================================================================== #

def test_upsert() -> bool:
    """같은 데이터를 다시 저장해도 에러 없이 upsert 되는지 확인한다."""
    console.rule("[bold blue]4. 중복 저장 (Upsert) 테스트")

    try:
        from src.storage.database import DatabaseManager

        db = DatabaseManager(db_path=TEST_DB_PATH)

        # 저장 전 건수
        before_stocks = db.get_table_count("stocks")
        before_prices = db.get_table_count("daily_prices")
        before_fin = db.get_table_count("financial_statements")
        before_metrics = db.get_table_count("financial_metrics")
        console.print(f"  저장 전: stocks={before_stocks}, daily_prices={before_prices}, "
                       f"financial_statements={before_fin}, financial_metrics={before_metrics}")

        # 동일 데이터 재저장
        import pandas as pd
        df_stock = pd.DataFrame([
            {"종목코드": "005930", "종목명": "삼성전자", "시장": "KOSPI"},
        ])
        db.save_stock_info(df_stock)

        # 재무지표 재저장
        db.save_financial_metrics("005930", {
            "연도": "2023",
            "ROE": 4.26,
            "ROA": 3.40,
            "부채비율": 25.36,
            "영업이익률": 2.54,
            "순이익률": 5.98,
        })

        # 저장 후 건수
        after_stocks = db.get_table_count("stocks")
        after_prices = db.get_table_count("daily_prices")
        after_fin = db.get_table_count("financial_statements")
        after_metrics = db.get_table_count("financial_metrics")
        console.print(f"  저장 후: stocks={after_stocks}, daily_prices={after_prices}, "
                       f"financial_statements={after_fin}, financial_metrics={after_metrics}")

        # 건수 동일한지 확인
        stocks_ok = before_stocks == after_stocks
        prices_ok = before_prices == after_prices
        fin_ok = before_fin == after_fin
        metrics_ok = before_metrics == after_metrics

        console.print(f"  stocks 동일: {stocks_ok}")
        console.print(f"  daily_prices 동일: {prices_ok}")
        console.print(f"  financial_statements 동일: {fin_ok}")
        console.print(f"  financial_metrics 동일: {metrics_ok}")

        all_ok = stocks_ok and prices_ok and fin_ok and metrics_ok
        if all_ok:
            console.print("[green]  Upsert 정상: 중복 데이터 에러 없이 처리[/green]")
        else:
            console.print("[red]  Upsert 이상: 건수 변경됨[/red]")

        logger.info("Upsert 테스트 %s", "성공" if all_ok else "실패")
        return all_ok

    except Exception as e:
        logger.error("Upsert 테스트 실패: %s", e)
        console.print(f"[red]Upsert 실패: {e}[/red]")
        return False


# ================================================================== #
#  5. 내보내기 테스트
# ================================================================== #

def test_export() -> bool:
    """CSV/Excel 내보내기를 테스트한다."""
    console.rule("[bold blue]5. 내보내기 테스트")

    try:
        from src.storage.database import DatabaseManager
        from src.storage.exporter import DataExporter, export_stock_report

        db = DatabaseManager(db_path=TEST_DB_PATH)
        exporter = DataExporter()

        # 5-1. 종목 리포트 엑셀
        console.print("\n[cyan]5-1. 삼성전자 종목 리포트 Excel[/cyan]")
        report_path = export_stock_report("005930", db, exporter)
        report_exists = Path(report_path).exists()
        report_size = Path(report_path).stat().st_size if report_exists else 0
        console.print(f"  파일: {report_path}")
        console.print(f"  존재: {report_exists}, 크기: {report_size:,} bytes")

        # 5-2. 시세 CSV
        console.print("\n[cyan]5-2. 삼성전자 시세 CSV[/cyan]")
        df_daily = db.get_daily_prices("005930")
        csv_path = exporter.export_to_csv(df_daily, "samsung_prices")
        csv_exists = Path(csv_path).exists()
        csv_size = Path(csv_path).stat().st_size if csv_exists else 0
        console.print(f"  파일: {csv_path}")
        console.print(f"  존재: {csv_exists}, 크기: {csv_size:,} bytes")

        # CSV 내용 확인 (BOM 확인)
        if csv_exists:
            with open(csv_path, "rb") as f:
                first_bytes = f.read(3)
            has_bom = first_bytes == b"\xef\xbb\xbf"
            console.print(f"  UTF-8 BOM: {has_bom}")

        # 5-3. 다중 시트 Excel
        console.print("\n[cyan]5-3. 다중 시트 Excel[/cyan]")
        df_stocks = db.get_all_stocks()
        df_metrics = db.get_financial_metrics("005930")
        multi_path = exporter.export_to_excel(
            {"종목리스트": df_stocks, "재무지표": df_metrics, "일봉시세": df_daily},
            "multi_sheet_test",
        )
        multi_exists = Path(multi_path).exists()
        multi_size = Path(multi_path).stat().st_size if multi_exists else 0
        console.print(f"  파일: {multi_path}")
        console.print(f"  존재: {multi_exists}, 크기: {multi_size:,} bytes")

        # Excel 시트 확인
        if multi_exists:
            from openpyxl import load_workbook
            wb = load_workbook(multi_path)
            console.print(f"  시트: {wb.sheetnames}")
            wb.close()

        all_ok = report_exists and csv_exists and multi_exists
        logger.info("내보내기 테스트 %s", "성공" if all_ok else "실패")
        return all_ok

    except Exception as e:
        logger.error("내보내기 실패: %s", e)
        console.print(f"[red]내보내기 실패: {e}[/red]")
        return False


# ================================================================== #
#  메인
# ================================================================== #

def main() -> None:
    """Phase 4 통합 테스트를 실행한다."""
    console.print(
        Panel(
            "[bold]Phase 4 통합 테스트[/bold]\n"
            "DB 초기화, 수집→저장, 조회, Upsert, 내보내기를 검증합니다.",
            title="Stock Data Collector",
            border_style="blue",
        )
    )

    results: dict[str, bool] = {}

    results["DB 초기화"] = test_db_init()
    console.print()

    results["수집→DB 저장"] = test_collect_and_save()
    console.print()

    results["DB 조회"] = test_db_query()
    console.print()

    results["중복 Upsert"] = test_upsert()
    console.print()

    results["CSV/Excel 내보내기"] = test_export()

    # 최종 결과
    console.print()
    console.rule("[bold]테스트 결과 요약")
    for name, passed in results.items():
        icon = "[green]PASS[/green]" if passed else "[red]FAIL[/red]"
        console.print(f"  {icon}  {name}")

    all_passed = all(results.values())
    console.print()
    if all_passed:
        console.print("[bold green]모든 테스트를 통과했습니다![/bold green]")
    else:
        failed = sum(1 for v in results.values() if not v)
        console.print(f"[bold red]{failed}개 테스트가 실패했습니다. 로그를 확인해 주세요.[/bold red]")
        sys.exit(1)

    # 테스트 DB 정리 안내
    console.print(f"\n[dim]테스트 DB: {TEST_DB_PATH}[/dim]")


if __name__ == "__main__":
    main()
