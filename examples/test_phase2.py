"""Phase 2 통합 테스트 스크립트.

KIS 토큰 발급 → 삼성전자 현재가 조회,
DART 기업코드 로딩 → 삼성전자 재무제표 조회를 순서대로 실행한다.

실행 방법:
    프로젝트 루트에서 실행:
    $ python examples/test_phase2.py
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

logger = get_logger("test_phase2")
console = Console()

SAMSUNG = "005930"


def test_kis_current_price() -> bool:
    """KIS API: 토큰 발급 → 삼성전자 현재가 조회."""
    console.rule("[bold blue]1. KIS API - 현재가 조회 테스트")

    try:
        from src.auth.kis_auth import KISAuth

        logger.info("KIS 인증 관리자 생성 중...")
        auth = KISAuth()
        logger.info("KIS 토큰 발급 시도...")
        token = auth.get_access_token()
        logger.info("토큰 발급 성공: %s...%s", token[:10], token[-6:])
    except Exception as e:
        logger.error("KIS 인증 실패: %s", e)
        console.print(f"[red]KIS 인증 실패: {e}[/red]")
        return False

    try:
        from src.collectors.kis_price import KISPriceCollector

        collector = KISPriceCollector(auth=auth)
        logger.info("삼성전자(%s) 현재가 조회 중...", SAMSUNG)
        result = collector.get_current_price(SAMSUNG)

        # 결과를 테이블로 출력
        table = Table(title=f"삼성전자({SAMSUNG}) 현재가")
        table.add_column("항목", style="cyan")
        table.add_column("값", style="green", justify="right")

        for key, value in result.items():
            display_value = f"{value:,}" if isinstance(value, (int, float)) and value is not None else str(value)
            table.add_row(key, display_value)

        console.print(table)
        logger.info("KIS 현재가 조회 테스트 성공")
        return True

    except Exception as e:
        logger.error("KIS 현재가 조회 실패: %s", e)
        console.print(f"[red]현재가 조회 실패: {e}[/red]")
        return False


def test_dart_financial() -> bool:
    """DART API: 기업코드 로딩 → 삼성전자 재무제표 조회."""
    console.rule("[bold blue]2. DART API - 재무제표 조회 테스트")

    try:
        from src.auth.dart_auth import DARTAuth

        logger.info("DART 인증 관리자 생성 중...")
        auth = DARTAuth()
    except Exception as e:
        logger.error("DART 인증 실패: %s", e)
        console.print(f"[red]DART 인증 실패: {e}[/red]")
        return False

    try:
        from src.collectors.dart_financial import DARTFinancialCollector

        collector = DARTFinancialCollector(auth=auth)

        # 기업 고유번호 로딩
        logger.info("기업 고유번호 매핑 로딩 중...")
        corp_map = collector.get_corp_code_map()
        samsung_corp_code = corp_map.get(SAMSUNG, "?")
        logger.info(
            "기업 고유번호 로딩 완료: 총 %d개 기업, 삼성전자=%s",
            len(corp_map), samsung_corp_code,
        )
        console.print(
            f"기업 고유번호 매핑: [cyan]{len(corp_map):,}[/cyan]개 기업 로드, "
            f"삼성전자 corp_code = [green]{samsung_corp_code}[/green]"
        )

        # 재무제표 조회 (2024년 사업보고서)
        logger.info("삼성전자 2024년 사업보고서 재무제표 조회 중...")
        df = collector.get_key_financials(SAMSUNG, "2024", report_type="11011")

        if df.empty:
            console.print("[yellow]재무제표 데이터가 비어 있습니다. 해당 연도 보고서가 아직 공시되지 않았을 수 있습니다.[/yellow]")
            logger.warning("재무제표 데이터가 비어 있음 — 2023년으로 재시도")

            # 2023년으로 재시도
            df = collector.get_key_financials(SAMSUNG, "2023", report_type="11011")

        if not df.empty:
            # 결과 테이블 출력
            display_cols = [c for c in ["계정명", "당기금액", "전기금액", "전전기금액"] if c in df.columns]
            table = Table(title="삼성전자 주요 재무제표")
            for col in display_cols:
                justify = "right" if "금액" in col else "left"
                table.add_column(col, justify=justify)

            for _, row in df[display_cols].iterrows():
                values = []
                for col in display_cols:
                    val = row[col]
                    if isinstance(val, float) and val == val:  # not NaN
                        values.append(f"{val:,.0f}")
                    else:
                        values.append(str(val) if val == val else "-")
                table.add_row(*values)

            console.print(table)

        logger.info("DART 재무제표 조회 테스트 성공")
        return True

    except Exception as e:
        logger.error("DART 재무제표 조회 실패: %s", e)
        console.print(f"[red]재무제표 조회 실패: {e}[/red]")
        return False


def main() -> None:
    """Phase 2 통합 테스트를 실행한다."""
    console.print(
        Panel(
            "[bold]Phase 2 통합 테스트[/bold]\n"
            "KIS API + DART API 인증 및 기본 조회 기능을 검증합니다.",
            title="Stock Data Collector",
            border_style="blue",
        )
    )

    results: dict[str, bool] = {}

    # 1. KIS 현재가 조회 테스트
    results["KIS 현재가 조회"] = test_kis_current_price()

    console.print()

    # 2. DART 재무제표 조회 테스트
    results["DART 재무제표 조회"] = test_dart_financial()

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
        console.print("[bold red]일부 테스트가 실패했습니다. 로그를 확인해 주세요.[/bold red]")
        sys.exit(1)


if __name__ == "__main__":
    main()
