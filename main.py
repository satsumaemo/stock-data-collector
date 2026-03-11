"""Stock Data Collector 메인 진입점.

사용법::

    # CLI 모드 (기본)
    python main.py

    # 대시보드 실행 안내
    python main.py --dashboard

    # 스케줄러 모드
    python main.py --scheduler

    # 즉시 데이터 수집 후 종료
    python main.py --collect-now
"""

from __future__ import annotations

import argparse
import sys


def main() -> None:
    """명령줄 인자에 따라 실행 모드를 분기한다."""
    parser = argparse.ArgumentParser(
        description="Stock Data Collector - 한국 주식 데이터 수집/분석 도구",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "사용 예시:\n"
            "  python main.py              CLI 대화형 모드\n"
            "  python main.py --dashboard  Streamlit 대시보드 안내\n"
            "  python main.py --scheduler  자동 수집 스케줄러 실행\n"
            "  python main.py --collect-now 즉시 데이터 수집\n"
        ),
    )

    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--dashboard", action="store_true",
        help="Streamlit 웹 대시보드 실행 안내 메시지 표시",
    )
    group.add_argument(
        "--scheduler", action="store_true",
        help="자동 데이터 수집 스케줄러를 실행 (Ctrl+C로 종료)",
    )
    group.add_argument(
        "--collect-now", action="store_true",
        help="즉시 전체 데이터 수집 후 종료",
    )

    args = parser.parse_args()

    if args.dashboard:
        _run_dashboard_info()
    elif args.scheduler:
        _run_scheduler()
    elif args.collect_now:
        _run_collect_now()
    else:
        _run_cli()


def _run_cli() -> None:
    """CLI 대화형 모드를 실행한다."""
    from src.cli import main_menu
    main_menu()


def _run_dashboard_info() -> None:
    """Streamlit 대시보드 실행 방법을 안내한다."""
    print(
        "\n"
        "=== Streamlit 웹 대시보드 ===\n"
        "\n"
        "대시보드는 별도 프로세스로 실행해야 합니다.\n"
        "아래 명령어를 터미널에서 실행하세요:\n"
        "\n"
        "  streamlit run src/dashboard.py\n"
        "\n"
        "실행 후 브라우저에서 http://localhost:8501 로 접속합니다.\n"
    )


def _run_scheduler() -> None:
    """스케줄러 모드를 실행한다."""
    print("\n=== 자동 수집 스케줄러 ===\n")
    from src.scheduler import run_scheduler_main
    run_scheduler_main()


def _run_collect_now() -> None:
    """즉시 전체 데이터를 수집한다."""
    import time

    from rich.console import Console
    from rich.progress import BarColumn, Progress, SpinnerColumn, TextColumn, TimeElapsedColumn

    console = Console()
    console.print("\n[bold]즉시 데이터 수집을 시작합니다.[/bold]\n")

    start_time = time.time()
    results = {}

    # 1. 종목 마스터
    console.print("[bold cyan]1/3 종목 마스터 갱신[/bold cyan]")
    try:
        from src.scheduler import job_update_stock_master
        results["stock_master"] = job_update_stock_master()
        console.print("[green]  완료[/green]")
    except Exception as e:
        console.print(f"[red]  실패: {e}[/red]")
        results["stock_master"] = {"status": "error", "error": str(e)}

    # 2. 일봉 시세
    console.print("[bold cyan]2/3 일봉 시세 수집[/bold cyan]")
    try:
        from src.scheduler import job_collect_daily_prices
        results["daily_prices"] = job_collect_daily_prices()
        console.print("[green]  완료[/green]")
    except Exception as e:
        console.print(f"[red]  실패: {e}[/red]")
        results["daily_prices"] = {"status": "error", "error": str(e)}

    # 3. 재무제표
    console.print("[bold cyan]3/3 재무제표 수집[/bold cyan]")
    try:
        from src.scheduler import job_collect_financials
        results["financials"] = job_collect_financials()
        console.print("[green]  완료[/green]")
    except Exception as e:
        console.print(f"[red]  실패: {e}[/red]")
        results["financials"] = {"status": "error", "error": str(e)}

    elapsed = time.time() - start_time
    console.print(f"\n[bold green]전체 수집 완료: {elapsed:.1f}초[/bold green]")
    for job_name, result in results.items():
        status = result.get("status", "unknown")
        console.print(f"  {job_name}: {status}")


if __name__ == "__main__":
    main()
