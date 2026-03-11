"""Phase 3 통합 테스트 스크립트.

KIS 시세/검색 수집기, DART 재무 확장 기능, 데이터 가공/스크리닝을 검증한다.

실행 방법:
    프로젝트 루트에서 실행:
    $ python examples/test_phase3.py
"""

from __future__ import annotations

import sys
from pathlib import Path

# 프로젝트 루트를 sys.path에 추가
_project_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_project_root))

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from src.utils.logger import get_logger

logger = get_logger("test_phase3")
console = Console()

SAMSUNG = "005930"
SK_HYNIX = "000660"


# ================================================================== #
#  1. KIS 시세 수집기 테스트
# ================================================================== #

def test_kis_price() -> bool:
    """KIS API: 일봉 차트 + 호가 + 복수 종목 조회."""
    console.rule("[bold blue]1. KIS 시세 수집기 테스트")

    try:
        from src.auth.kis_auth import KISAuth
        from src.collectors.kis_price import KISPriceCollector

        auth = KISAuth()
        collector = KISPriceCollector(auth=auth)

        # 1-1. 일봉 차트 (최근 30일)
        console.print("\n[cyan]1-1. 삼성전자 일봉 차트 (최근 30일)[/cyan]")
        from datetime import datetime, timedelta
        end_date = datetime.now().strftime("%Y%m%d")
        start_date = (datetime.now() - timedelta(days=60)).strftime("%Y%m%d")

        df_chart = collector.get_price_history(SAMSUNG, start_date, end_date, period="D")
        if not df_chart.empty:
            table = Table(title=f"삼성전자 일봉 (최근 {len(df_chart)}건)")
            for col in ["날짜", "시가", "고가", "저가", "종가", "거래량"]:
                if col in df_chart.columns:
                    table.add_column(col, justify="right" if col != "날짜" else "left")
            for _, row in df_chart.tail(5).iterrows():
                vals = []
                for col in ["날짜", "시가", "고가", "저가", "종가", "거래량"]:
                    if col in df_chart.columns:
                        v = row[col]
                        if col == "날짜":
                            vals.append(str(v)[:10])
                        elif isinstance(v, (int, float)) and v == v:
                            vals.append(f"{v:,.0f}")
                        else:
                            vals.append(str(v))
                table.add_row(*vals)
            console.print(table)
            console.print(f"  총 {len(df_chart)}건 조회 완료")
        else:
            console.print("[yellow]  일봉 데이터 없음[/yellow]")

        # 1-2. 호가 10단계
        console.print("\n[cyan]1-2. 삼성전자 호가 10단계[/cyan]")
        orderbook = collector.get_orderbook(SAMSUNG)
        asks = orderbook.get("매도호가", [])
        bids = orderbook.get("매수호가", [])

        table = Table(title="호가 (상위 5단계)")
        table.add_column("매도잔량", justify="right", style="blue")
        table.add_column("매도호가", justify="right", style="blue")
        table.add_column("매수호가", justify="right", style="red")
        table.add_column("매수잔량", justify="right", style="red")

        for i in range(min(5, len(asks))):
            ask = asks[i] if i < len(asks) else {}
            bid = bids[i] if i < len(bids) else {}
            table.add_row(
                f"{ask.get('잔량', 0):,}" if ask.get("잔량") else "-",
                f"{ask.get('호가', 0):,}" if ask.get("호가") else "-",
                f"{bid.get('호가', 0):,}" if bid.get("호가") else "-",
                f"{bid.get('잔량', 0):,}" if bid.get("잔량") else "-",
            )
        console.print(table)
        console.print(
            f"  매도총잔량: {orderbook.get('매도총잔량', 0):,}  "
            f"매수총잔량: {orderbook.get('매수총잔량', 0):,}"
        )

        # 1-3. 복수 종목 현재가
        console.print("\n[cyan]1-3. 복수 종목 현재가[/cyan]")
        codes = [SAMSUNG, SK_HYNIX, "035420"]  # 삼성, SK하이닉스, NAVER
        df_multi = collector.get_multiple_prices(codes)
        if not df_multi.empty:
            table = Table(title="복수 종목 현재가")
            for col in ["종목코드", "현재가", "등락률", "누적거래량"]:
                if col in df_multi.columns:
                    table.add_column(col, justify="right" if col != "종목코드" else "left")
            for _, row in df_multi.iterrows():
                vals = []
                for col in ["종목코드", "현재가", "등락률", "누적거래량"]:
                    if col in df_multi.columns:
                        v = row[col]
                        if isinstance(v, (int, float)) and v == v:
                            vals.append(f"{v:,}")
                        else:
                            vals.append(str(v))
                    else:
                        vals.append("-")
                table.add_row(*vals)
            console.print(table)

        logger.info("KIS 시세 수집기 테스트 성공")
        return True

    except Exception as e:
        logger.error("KIS 시세 수집기 테스트 실패: %s", e)
        console.print(f"[red]KIS 시세 수집기 실패: {e}[/red]")
        return False


# ================================================================== #
#  2. KIS 검색/순위 테스트
# ================================================================== #

def test_kis_search() -> bool:
    """KIS API: 거래량/시가총액/등락률 순위 조회."""
    console.rule("[bold blue]2. KIS 검색/순위 테스트")

    try:
        from src.auth.kis_auth import KISAuth
        from src.collectors.kis_search import KISSearchCollector

        auth = KISAuth()
        collector = KISSearchCollector(auth=auth)

        # 2-1. 거래량 순위
        console.print("\n[cyan]2-1. 거래량 순위 TOP 5[/cyan]")
        df_vol = collector.get_volume_ranking(market="ALL", top_n=5)
        if not df_vol.empty:
            table = Table(title="거래량 순위")
            for col in ["순위", "종목코드", "종목명", "현재가", "등락률", "거래량"]:
                if col in df_vol.columns:
                    table.add_column(col, justify="right" if col not in ("종목코드", "종목명") else "left")
            for _, row in df_vol.iterrows():
                vals = []
                for col in ["순위", "종목코드", "종목명", "현재가", "등락률", "거래량"]:
                    if col in df_vol.columns:
                        v = row[col]
                        if isinstance(v, (int, float)) and v == v:
                            vals.append(f"{v:,}")
                        else:
                            vals.append(str(v))
                    else:
                        vals.append("-")
                table.add_row(*vals)
            console.print(table)

        # 2-2. 등락률 순위 (상승)
        console.print("\n[cyan]2-2. 상승률 순위 TOP 5[/cyan]")
        df_up = collector.get_fluctuation_ranking(market="ALL", direction="up", top_n=5)
        if not df_up.empty:
            table = Table(title="상승률 순위")
            for col in ["순위", "종목명", "현재가", "등락률"]:
                if col in df_up.columns:
                    table.add_column(col, justify="right" if col != "종목명" else "left")
            for _, row in df_up.iterrows():
                vals = []
                for col in ["순위", "종목명", "현재가", "등락률"]:
                    if col in df_up.columns:
                        v = row[col]
                        if isinstance(v, (int, float)) and v == v:
                            vals.append(f"{v:,}")
                        else:
                            vals.append(str(v))
                    else:
                        vals.append("-")
                table.add_row(*vals)
            console.print(table)

        logger.info("KIS 검색/순위 테스트 성공")
        return True

    except Exception as e:
        logger.error("KIS 검색/순위 테스트 실패: %s", e)
        console.print(f"[red]KIS 검색/순위 실패: {e}[/red]")
        return False


# ================================================================== #
#  3. DART 재무 확장 테스트
# ================================================================== #

def test_dart_financial() -> bool:
    """DART API: 재무제표 유형별 + 다중 연도 + 지표 + 배당."""
    console.rule("[bold blue]3. DART 재무 확장 테스트")

    try:
        from src.auth.dart_auth import DARTAuth
        from src.collectors.dart_financial import DARTFinancialCollector

        auth = DARTAuth()
        collector = DARTFinancialCollector(auth=auth)

        # 3-1. 재무제표 유형별 조회 (재무상태표)
        console.print("\n[cyan]3-1. 삼성전자 재무상태표 (BS) 조회[/cyan]")
        df_bs = collector.get_financial_statement(SAMSUNG, "2023", sj_div="BS")
        if not df_bs.empty:
            console.print(f"  재무상태표 항목 수: {len(df_bs)}건")
            if "계정명" in df_bs.columns and "당기금액" in df_bs.columns:
                table = Table(title="재무상태표 (상위 5항목)")
                table.add_column("계정명", style="cyan")
                table.add_column("당기금액", justify="right", style="green")
                for _, row in df_bs.head(5).iterrows():
                    amt = row.get("당기금액")
                    amt_str = f"{amt:,.0f}" if isinstance(amt, (int, float)) and amt == amt else "-"
                    table.add_row(str(row.get("계정명", "")), amt_str)
                console.print(table)
        else:
            console.print("[yellow]  재무상태표 데이터 없음 (2022년 재시도)[/yellow]")
            df_bs = collector.get_financial_statement(SAMSUNG, "2022", sj_div="BS")
            console.print(f"  재무상태표 항목 수: {len(df_bs)}건")

        # 3-2. 다중 연도 재무 이력
        console.print("\n[cyan]3-2. 삼성전자 다중 연도 재무 이력[/cyan]")
        df_hist = collector.get_financial_history(SAMSUNG, years=["2021", "2022", "2023"])
        if not df_hist.empty:
            table = Table(title="연도별 주요 재무")
            for col in df_hist.columns:
                table.add_column(str(col), justify="right" if col != "계정명" else "left")
            for _, row in df_hist.iterrows():
                vals = []
                for col in df_hist.columns:
                    v = row[col]
                    if isinstance(v, (int, float)) and v == v:
                        vals.append(f"{v:,.0f}")
                    else:
                        vals.append(str(v) if v == v else "-")
                table.add_row(*vals)
            console.print(table)

        # 3-3. 주요 재무지표
        console.print("\n[cyan]3-3. 삼성전자 주요 재무지표[/cyan]")
        metrics = collector.get_key_metrics(SAMSUNG, "2023")
        if metrics:
            table = Table(title="주요 재무지표")
            table.add_column("항목", style="cyan")
            table.add_column("값", justify="right", style="green")
            for key in ["매출액", "영업이익", "당기순이익", "ROE", "ROA", "영업이익률", "순이익률", "부채비율"]:
                val = metrics.get(key)
                if val is not None:
                    if isinstance(val, float) and abs(val) < 1000:
                        table.add_row(key, f"{val:.2f}%")
                    elif isinstance(val, (int, float)):
                        table.add_row(key, f"{val:,.0f}")
                    else:
                        table.add_row(key, str(val))
                else:
                    table.add_row(key, "-")
            console.print(table)

        # 3-4. 배당 정보
        console.print("\n[cyan]3-4. 삼성전자 배당 정보[/cyan]")
        dividend = collector.get_dividend_info(SAMSUNG, "2023")
        if dividend.get("배당여부"):
            items = dividend.get("배당항목", [])
            console.print(f"  배당 항목 수: {len(items)}건")
            if items:
                table = Table(title="배당 정보")
                table.add_column("구분")
                table.add_column("주식종류")
                table.add_column("당기", justify="right")
                table.add_column("전기", justify="right")
                for item in items[:5]:
                    table.add_row(
                        item.get("구분", ""),
                        item.get("주식종류", ""),
                        item.get("당기", "-"),
                        item.get("전기", "-"),
                    )
                console.print(table)
        else:
            console.print("  배당 정보 없음")

        # 3-5. 복수 기업 재무
        console.print("\n[cyan]3-5. 복수 기업 재무 일괄 조회[/cyan]")
        df_multi = collector.get_multiple_financials([SAMSUNG, SK_HYNIX], "2023")
        if not df_multi.empty:
            table = Table(title="복수 기업 주요 재무")
            for col in ["종목코드", "매출액", "영업이익", "ROE", "ROA"]:
                if col in df_multi.columns:
                    table.add_column(col, justify="right" if col != "종목코드" else "left")
            for _, row in df_multi.iterrows():
                vals = []
                for col in ["종목코드", "매출액", "영업이익", "ROE", "ROA"]:
                    if col in df_multi.columns:
                        v = row[col]
                        if isinstance(v, float) and v == v:
                            if abs(v) < 1000:
                                vals.append(f"{v:.2f}")
                            else:
                                vals.append(f"{v:,.0f}")
                        elif isinstance(v, int):
                            vals.append(f"{v:,}")
                        else:
                            vals.append(str(v) if v == v else "-")
                    else:
                        vals.append("-")
                table.add_row(*vals)
            console.print(table)

        logger.info("DART 재무 확장 테스트 성공")
        return True

    except Exception as e:
        logger.error("DART 재무 확장 테스트 실패: %s", e)
        console.print(f"[red]DART 재무 확장 실패: {e}[/red]")
        return False


# ================================================================== #
#  4. 데이터 가공 + 스크리닝 테스트
# ================================================================== #

def test_processors_and_screening() -> bool:
    """가격 가공, 재무 비율 계산, 스크리닝 테스트."""
    console.rule("[bold blue]4. 데이터 가공 및 스크리닝 테스트")

    try:
        import pandas as pd

        # 4-1. 시세 데이터 가공
        console.print("\n[cyan]4-1. 시세 데이터 가공 (이동평균 + 수익률)[/cyan]")
        from src.processors.price_processor import process_price_data

        # 실제 API에서 데이터 가져오기
        from src.auth.kis_auth import KISAuth
        from src.collectors.kis_price import KISPriceCollector
        from datetime import datetime, timedelta

        auth = KISAuth()
        price_collector = KISPriceCollector(auth=auth)
        end_date = datetime.now().strftime("%Y%m%d")
        start_date = (datetime.now() - timedelta(days=180)).strftime("%Y%m%d")
        df_raw = price_collector.get_price_history(SAMSUNG, start_date, end_date)

        if not df_raw.empty:
            df_processed = process_price_data(df_raw, ma_windows=[5, 20, 60])

            table = Table(title="가공된 시세 데이터 (최근 5일)")
            show_cols = ["날짜", "종가", "MA5", "MA20", "일별수익률", "누적수익률"]
            for col in show_cols:
                if col in df_processed.columns:
                    table.add_column(col, justify="right" if col != "날짜" else "left")
            for _, row in df_processed.tail(5).iterrows():
                vals = []
                for col in show_cols:
                    if col in df_processed.columns:
                        v = row[col]
                        if col == "날짜":
                            vals.append(str(v)[:10])
                        elif isinstance(v, (int, float)) and v == v:
                            vals.append(f"{v:,.2f}")
                        else:
                            vals.append("-")
                    else:
                        vals.append("-")
                table.add_row(*vals)
            console.print(table)
            console.print(f"  총 컬럼: {list(df_processed.columns)}")
        else:
            console.print("[yellow]  시세 데이터 없음[/yellow]")

        # 4-2. 재무 비율 계산
        console.print("\n[cyan]4-2. 재무 비율 계산[/cyan]")
        from src.processors.financial_processor import calculate_financial_ratios

        sample_metrics = {
            "매출액": 258_935_500_000_000,
            "영업이익": 6_566_800_000_000,
            "당기순이익": 15_487_100_000_000,
            "자산총계": 455_905_900_000_000,
            "부채총계": 92_228_100_000_000,
            "자본총계": 363_677_800_000_000,
        }
        ratios = calculate_financial_ratios(sample_metrics)

        table = Table(title="재무 비율 계산 결과")
        table.add_column("지표", style="cyan")
        table.add_column("값", justify="right", style="green")
        for key in ["부채비율", "영업이익률", "순이익률", "ROE", "ROA"]:
            val = ratios.get(key)
            table.add_row(key, f"{val:.2f}%" if val is not None else "-")
        console.print(table)

        # 4-3. 스크리닝
        console.print("\n[cyan]4-3. 스크리닝 테스트[/cyan]")
        from src.processors.screening import Screener, preset_volume_minimum

        # 샘플 데이터로 스크리닝
        sample_data = pd.DataFrame([
            {"종목명": "삼성전자", "현재가": 70000, "등락률": 2.5, "거래량": 15000000, "PER": 12.5, "ROE": 8.5},
            {"종목명": "SK하이닉스", "현재가": 130000, "등락률": -1.2, "거래량": 5000000, "PER": 6.0, "ROE": 18.0},
            {"종목명": "NAVER", "현재가": 200000, "등락률": 0.8, "거래량": 800000, "PER": 25.0, "ROE": 12.0},
            {"종목명": "카카오", "현재가": 50000, "등락률": -3.0, "거래량": 3000000, "PER": 35.0, "ROE": 3.0},
            {"종목명": "LG에너지솔루션", "현재가": 400000, "등락률": 1.5, "거래량": 200000, "PER": -5.0, "ROE": -2.0},
        ])

        # 커스텀 조건
        screener = Screener()
        screener.add_condition("거래량", ">=", 1_000_000, label="거래량 ≥ 100만")
        screener.add_condition("PER", ">", 0, label="PER > 0 (흑자)")
        screener.add_condition("PER", "<=", 20, label="PER ≤ 20")
        result = screener.apply(sample_data)

        console.print(f"  조건: 거래량≥100만 AND 0<PER≤20")
        console.print(f"  결과: {len(sample_data)}건 → {len(result)}건")
        if not result.empty:
            table = Table(title="스크리닝 결과")
            for col in result.columns:
                table.add_column(col, justify="right" if col != "종목명" else "left")
            for _, row in result.iterrows():
                vals = []
                for col in result.columns:
                    v = row[col]
                    if isinstance(v, (int, float)) and v == v:
                        vals.append(f"{v:,}")
                    else:
                        vals.append(str(v))
                table.add_row(*vals)
            console.print(table)

        # 프리셋 테스트
        console.print("\n  [dim]프리셋: 최소 거래량 (≥ 100만)[/dim]")
        vol_screener = preset_volume_minimum(min_volume=1_000_000)
        vol_result = vol_screener.apply(sample_data)
        console.print(f"  결과: {len(vol_result)}건 통과")

        logger.info("데이터 가공/스크리닝 테스트 성공")
        return True

    except Exception as e:
        logger.error("데이터 가공/스크리닝 테스트 실패: %s", e)
        console.print(f"[red]데이터 가공/스크리닝 실패: {e}[/red]")
        return False


# ================================================================== #
#  메인
# ================================================================== #

def main() -> None:
    """Phase 3 통합 테스트를 실행한다."""
    console.print(
        Panel(
            "[bold]Phase 3 통합 테스트[/bold]\n"
            "KIS 시세/검색 수집기, DART 재무 확장, 데이터 가공/스크리닝을 검증합니다.",
            title="Stock Data Collector",
            border_style="blue",
        )
    )

    results: dict[str, bool] = {}

    # 1. KIS 시세 수집기
    results["KIS 시세 수집기 (일봉/호가/복수)"] = test_kis_price()
    console.print()

    # 2. KIS 검색/순위
    results["KIS 검색/순위 (거래량/등락률)"] = test_kis_search()
    console.print()

    # 3. DART 재무 확장
    results["DART 재무 확장 (유형별/다중연도/지표/배당)"] = test_dart_financial()
    console.print()

    # 4. 데이터 가공/스크리닝
    results["데이터 가공/스크리닝"] = test_processors_and_screening()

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


if __name__ == "__main__":
    main()
