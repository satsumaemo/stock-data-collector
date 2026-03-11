"""Phase 3.5 해외주식 수집기 통합 테스트.

아래 시나리오를 순서대로 실행한다:
1. TickerMapper 변환 테스트
2. KIS 해외 시세 테스트
3. yfinance 재무지표 테스트
4. 통합 데이터 테스트
5. DB 저장/조회 테스트
"""

from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

# 프로젝트 루트를 path에 추가
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

console = Console()


def print_header(title: str) -> None:
    """테스트 섹션 헤더를 출력한다."""
    console.print(f"\n{'='*70}")
    console.print(Panel(f"[bold cyan]{title}[/bold cyan]", expand=False))
    console.print(f"{'='*70}")


def print_dict(data: dict, title: str = "") -> None:
    """딕셔너리를 테이블 형태로 출력한다."""
    if title:
        console.print(f"\n[bold yellow]{title}[/bold yellow]")
    table = Table(show_header=True, header_style="bold magenta")
    table.add_column("항목", style="cyan", width=20)
    table.add_column("값", style="green")
    for key, val in data.items():
        if key.startswith("_"):
            continue
        display_val = str(val) if val is not None else "[dim]N/A[/dim]"
        table.add_row(str(key), display_val)
    console.print(table)


def print_df(df: pd.DataFrame, title: str = "", max_rows: int = 10) -> None:
    """DataFrame을 테이블 형태로 출력한다."""
    if title:
        console.print(f"\n[bold yellow]{title}[/bold yellow]")
    if df.empty:
        console.print("[dim]데이터 없음[/dim]")
        return
    console.print(f"  Shape: {df.shape}")
    console.print(df.head(max_rows).to_string())


# ================================================================== #
#  1. TickerMapper 테스트
# ================================================================== #

def test_ticker_mapper() -> None:
    """종목코드 매핑 변환을 테스트한다."""
    print_header("1. TickerMapper 테스트")

    from src.utils.ticker_mapper import TickerMapper

    mapper = TickerMapper()

    # KIS → yfinance 변환
    console.print("\n[bold]KIS → yfinance 변환[/bold]")
    test_cases = [
        ("AAPL", "NAS", "AAPL"),
        ("MSFT", "NAS", "MSFT"),
        ("7203", "TSE", "7203.T"),
        ("600519", "SHS", "600519.SS"),
        ("000858", "SZS", "000858.SZ"),
        ("0700", "HKS", "0700.HK"),
    ]
    for kis_code, exchange, expected in test_cases:
        result = mapper.kis_to_yfinance(kis_code, exchange)
        status = "[green]OK[/green]" if result == expected else f"[red]FAIL (got {result})[/red]"
        console.print(f"  {kis_code}({exchange}) → {result} {status}")

    # yfinance → KIS 역변환
    console.print("\n[bold]yfinance → KIS 역변환[/bold]")
    reverse_cases = [
        ("AAPL", ("AAPL", "NAS")),
        ("7203.T", ("7203", "TSE")),
        ("600519.SS", ("600519", "SHS")),
        ("0700.HK", ("0700", "HKS")),
    ]
    for yf_ticker, expected in reverse_cases:
        result = mapper.yfinance_to_kis(yf_ticker)
        status = "[green]OK[/green]" if result == expected else f"[red]FAIL (got {result})[/red]"
        console.print(f"  {yf_ticker} → {result[0]}({result[1]}) {status}")

    # 브라질 ADR 매핑
    console.print("\n[bold]브라질 ADR 매핑[/bold]")
    adr_cases = [
        ("PETR4.SA", "PBR"),
        ("VALE3.SA", "VALE"),
        ("ITUB4.SA", "ITUB"),
        ("BBDC4.SA", "BBD"),
    ]
    for b3_ticker, expected_adr in adr_cases:
        result = mapper.get_adr_mapping(b3_ticker)
        status = "[green]OK[/green]" if result == expected_adr else f"[red]FAIL (got {result})[/red]"
        console.print(f"  {b3_ticker} → ADR: {result} {status}")

    # 거래소 지원 확인
    console.print("\n[bold]거래소 지원 확인[/bold]")
    for exch in ["NAS", "NYS", "TSE", "SHS", "HKS", "B3", "UNKNOWN"]:
        supported = mapper.is_supported_exchange(exch)
        console.print(f"  {exch}: {'[green]지원[/green]' if supported else '[red]미지원[/red]'}")

    console.print("\n[green]TickerMapper 테스트 완료![/green]")


# ================================================================== #
#  2. KIS 해외 시세 테스트
# ================================================================== #

def test_kis_overseas() -> None:
    """KIS 해외주식 시세 조회를 테스트한다."""
    print_header("2. KIS 해외주식 시세 테스트")

    from src.collectors.kis_overseas import KISOverseasCollector

    collector = KISOverseasCollector()

    # Apple (AAPL, NAS)
    console.print("\n[bold]Apple (AAPL, NAS) 현재가 조회[/bold]")
    try:
        result = collector.get_overseas_price("AAPL", "NAS")
        print_dict(result, "AAPL 현재가")
    except Exception as e:
        console.print(f"[yellow]AAPL 조회 실패: {e}[/yellow]")
        console.print("[dim]모의투자 서버에서는 해외주식 조회가 제한될 수 있습니다.[/dim]")

    # 도요타 (7203, TSE)
    console.print("\n[bold]도요타 (7203, TSE) 현재가 조회[/bold]")
    try:
        result = collector.get_overseas_price("7203", "TSE")
        print_dict(result, "도요타 현재가")
    except Exception as e:
        console.print(f"[yellow]도요타 조회 실패: {e}[/yellow]")
        console.print("[dim]모의투자 서버에서는 해외주식 조회가 제한될 수 있습니다.[/dim]")

    # 일봉 차트
    console.print("\n[bold]AAPL 일봉 차트 조회 (최근 10일)[/bold]")
    try:
        df = collector.get_overseas_price_history("AAPL", "NAS", count=10)
        print_df(df, "AAPL 일봉")
    except Exception as e:
        console.print(f"[yellow]일봉 조회 실패: {e}[/yellow]")

    console.print("\n[green]KIS 해외 시세 테스트 완료![/green]")


# ================================================================== #
#  3. yfinance 테스트
# ================================================================== #

def test_yfinance() -> None:
    """yfinance 재무지표 및 현재가 조회를 테스트한다."""
    print_header("3. yfinance 재무지표 테스트")

    from src.collectors.yf_financial import YFinanceCollector

    collector = YFinanceCollector()

    # AAPL 재무지표
    console.print("\n[bold]AAPL 재무지표 조회[/bold]")
    try:
        info = collector.get_stock_info("AAPL")
        print_dict(info, "AAPL 재무지표")
    except Exception as e:
        console.print(f"[red]AAPL 재무지표 실패: {e}[/red]")

    # 7203.T (도요타) 재무지표
    console.print("\n[bold]7203.T (도요타) 재무지표 조회[/bold]")
    try:
        info = collector.get_stock_info("7203.T")
        print_dict(info, "도요타 재무지표")
    except Exception as e:
        console.print(f"[red]도요타 재무지표 실패: {e}[/red]")

    # PETR4.SA (Petrobras) 재무지표 + 현재가
    console.print("\n[bold]PETR4.SA (Petrobras) 재무지표 + 현재가[/bold]")
    try:
        info = collector.get_stock_info("PETR4.SA")
        print_dict(info, "Petrobras 재무지표")

        price = collector.get_current_price("PETR4.SA")
        print_dict(price, "Petrobras 현재가 (yfinance)")
    except Exception as e:
        console.print(f"[red]Petrobras 조회 실패: {e}[/red]")

    # AAPL 재무제표 3종
    console.print("\n[bold]AAPL 재무제표 3종 조회[/bold]")
    try:
        stmts = collector.get_financial_statements("AAPL")
        for key, df in stmts.items():
            count = len(df.columns) if df is not None and not df.empty else 0
            console.print(f"  {key}: {count}기")
            if df is not None and not df.empty:
                console.print(f"    컬럼: {list(df.columns[:4])}")
                console.print(f"    계정 수: {len(df)}")
    except Exception as e:
        console.print(f"[red]재무제표 조회 실패: {e}[/red]")

    # 복수 종목 조회
    console.print("\n[bold]복수 종목 재무지표 일괄 조회[/bold]")
    try:
        tickers = ["AAPL", "MSFT", "7203.T"]
        df = collector.get_multiple_stock_info(tickers)
        if not df.empty:
            cols = ["티커", "PER", "PBR", "ROE", "시가총액"]
            display_cols = [c for c in cols if c in df.columns]
            print_df(df[display_cols], "복수 종목 재무지표")
    except Exception as e:
        console.print(f"[red]복수 종목 조회 실패: {e}[/red]")

    console.print("\n[green]yfinance 테스트 완료![/green]")


# ================================================================== #
#  4. 통합 테스트
# ================================================================== #

def test_overseas_merger() -> None:
    """해외 데이터 통합을 테스트한다."""
    print_header("4. 해외 데이터 통합 테스트")

    from src.processors.overseas_merger import OverseasDataMerger

    merger = OverseasDataMerger()

    # Apple 통합 (KIS 시세 + yfinance 재무)
    console.print("\n[bold]Apple (AAPL/NAS) 통합 데이터[/bold]")
    try:
        result = merger.get_full_overseas_stock("AAPL", "NAS")
        print_dict(result, "Apple 통합")
    except Exception as e:
        console.print(f"[yellow]Apple 통합 실패: {e}[/yellow]")
        console.print("[dim]KIS 시세 실패 시 yfinance로 대체됩니다.[/dim]")

    # Petrobras 통합 (브라질 — yfinance 전담)
    console.print("\n[bold]Petrobras (PETR4.SA/B3) 통합 데이터[/bold]")
    try:
        result = merger.get_full_overseas_stock("PETR4.SA", "B3")
        print_dict(result, "Petrobras 통합")
    except Exception as e:
        console.print(f"[red]Petrobras 통합 실패: {e}[/red]")

    # 복수 종목 통합
    console.print("\n[bold]복수 종목 통합 조회[/bold]")
    try:
        stocks = [
            {"code": "AAPL", "exchange": "NAS"},
            {"code": "MSFT", "exchange": "NAS"},
        ]
        df = merger.get_multiple_full_overseas(stocks)
        if not df.empty:
            cols = ["종목코드", "거래소", "종목명", "현재가", "PER", "PBR", "ROE"]
            display_cols = [c for c in cols if c in df.columns]
            print_df(df[display_cols], "복수 종목 통합")
    except Exception as e:
        console.print(f"[yellow]복수 종목 통합 실패: {e}[/yellow]")

    console.print("\n[green]통합 테스트 완료![/green]")


# ================================================================== #
#  5. DB 저장 테스트
# ================================================================== #

def test_db_overseas() -> None:
    """해외주식 DB 저장/조회를 테스트한다."""
    print_header("5. DB 저장/조회 테스트")

    from src.storage.database import DatabaseManager
    from src.utils.ticker_mapper import TickerMapper

    db = DatabaseManager()
    mapper = TickerMapper()

    # 해외 종목 마스터 저장
    console.print("\n[bold]해외 종목 마스터 저장[/bold]")
    test_stocks = [
        {
            "stock_code": "AAPL", "exchange": "NAS",
            "stock_name": "Apple Inc.",
            "yfinance_ticker": "AAPL",
            "country": "US", "currency": "USD",
        },
        {
            "stock_code": "7203", "exchange": "TSE",
            "stock_name": "Toyota Motor Corp.",
            "yfinance_ticker": "7203.T",
            "country": "JP", "currency": "JPY",
        },
        {
            "stock_code": "PETR4.SA", "exchange": "B3",
            "stock_name": "Petrobras",
            "yfinance_ticker": "PETR4.SA",
            "country": "BR", "currency": "BRL",
        },
    ]
    for stock in test_stocks:
        count = db.save_overseas_stock(stock)
        console.print(
            f"  {stock['stock_code']}({stock['exchange']}): "
            f"{'[green]저장 완료[/green]' if count else '[yellow]건너뜀[/yellow]'}"
        )

    # 저장된 종목 조회
    df = db.get_overseas_stocks()
    print_df(df, "저장된 해외 종목 목록")

    # 해외 재무지표 저장
    console.print("\n[bold]해외 재무지표 저장[/bold]")
    test_metrics = {
        "fiscal_year": str(datetime.now().year),
        "PER": 28.5,
        "PBR": 45.2,
        "EPS": 6.13,
        "BPS": 3.95,
        "ROE": 160.58,
        "ROA": 28.3,
        "영업이익률": 30.74,
        "부채비율": 176.3,
        "시가총액": 2800000000000,
        "배당수익률": 0.55,
        "데이터소스": "yfinance",
    }
    count = db.save_overseas_financial_metrics("AAPL", "NAS", test_metrics)
    console.print(f"  AAPL 재무지표: {'[green]저장 완료[/green]' if count else '[yellow]실패[/yellow]'}")

    # 캐시 조회 테스트
    console.print("\n[bold]캐시 조회 테스트[/bold]")
    cached = db.get_overseas_financial_metrics_cached("AAPL", "NAS")
    if cached:
        console.print("[green]캐시 히트! 오늘 저장된 데이터 발견[/green]")
        print_dict(cached, "캐시된 AAPL 재무지표")
    else:
        console.print("[yellow]캐시 미스 (오늘 저장된 데이터 없음)[/yellow]")

    # 재무지표 조회
    fm_df = db.get_overseas_financial_metrics("AAPL", "NAS")
    print_df(fm_df, "AAPL 해외 재무지표 전체")

    console.print("\n[green]DB 테스트 완료![/green]")


# ================================================================== #
#  메인
# ================================================================== #

def main() -> None:
    """Phase 3.5 전체 테스트를 실행한다."""
    console.print(Panel(
        "[bold green]Phase 3.5 해외주식 수집기 통합 테스트[/bold green]\n"
        f"실행 시각: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        title="Stock Data Collector",
        expand=False,
    ))

    # 1. TickerMapper (API 호출 없음 — 항상 실행)
    test_ticker_mapper()

    # 2. KIS 해외 시세 (API 호출)
    console.print("\n[dim]KIS 해외 시세 테스트를 실행합니다...[/dim]")
    test_kis_overseas()

    # 3. yfinance (외부 API 호출)
    console.print("\n[dim]yfinance 테스트를 실행합니다...[/dim]")
    test_yfinance()

    # 4. 통합 테스트
    console.print("\n[dim]통합 테스트를 실행합니다...[/dim]")
    test_overseas_merger()

    # 5. DB 테스트
    console.print("\n[dim]DB 저장/조회 테스트를 실행합니다...[/dim]")
    test_db_overseas()

    # 완료
    console.print(Panel(
        "[bold green]Phase 3.5 전체 테스트 완료![/bold green]\n\n"
        "구현된 모듈:\n"
        "  - src/utils/ticker_mapper.py (종목코드 매핑)\n"
        "  - src/collectors/kis_overseas.py (KIS 해외 시세)\n"
        "  - src/collectors/yf_financial.py (yfinance 재무지표)\n"
        "  - src/processors/overseas_merger.py (데이터 통합)\n"
        "  - src/storage/database.py (해외 DB 스키마 확장)",
        title="Summary",
        expand=False,
    ))


if __name__ == "__main__":
    main()
