"""rich 기반 대화형 CLI 인터페이스.

메인 메뉴에서 종목 시세, 재무제표, 검색/순위, 조건 필터링,
실시간 모니터링, 데이터 내보내기, 자동 수집, 설정 기능을 제공한다.
"""

from __future__ import annotations

import asyncio
import sys
import time
from datetime import datetime, timedelta

from rich.console import Console
from rich.live import Live
from rich.panel import Panel
from rich.progress import BarColumn, Progress, SpinnerColumn, TextColumn, TimeElapsedColumn
from rich.prompt import Prompt
from rich.table import Table
from rich.text import Text

from src.utils.logger import get_logger

logger = get_logger(__name__)
console = Console()

# ================================================================== #
#  유틸
# ================================================================== #

_BACK_CMDS = {"q", "back", "뒤로", "돌아가기"}


def _input(prompt_text: str = "> ", allow_back: bool = True) -> str | None:
    """사용자 입력을 받는다. back 명령 시 None을 반환한다."""
    try:
        val = Prompt.ask(prompt_text).strip()
    except (EOFError, KeyboardInterrupt):
        return None

    if allow_back and val.lower() in _BACK_CMDS:
        return None
    if val.lower() == "help":
        console.print("[dim]'q' 또는 'back' 입력 시 이전 메뉴로 돌아갑니다.[/dim]")
        return _input(prompt_text, allow_back)
    return val


def _resolve_stock(code_or_name: str) -> str:
    """종목코드 또는 종목명을 입력받아 종목코드를 반환한다."""
    code = code_or_name.strip()
    if code.isdigit() and len(code) == 6:
        return code

    # 종목명으로 검색
    try:
        from src.storage.database import DatabaseManager
        db = DatabaseManager()
        stocks = db.get_all_stocks()
        if not stocks.empty:
            match = stocks[stocks["stock_name"].str.contains(code, na=False)]
            if len(match) == 1:
                found = match.iloc[0]
                console.print(f"[green]종목 발견: {found['stock_name']} ({found['stock_code']})[/green]")
                return found["stock_code"]
            elif len(match) > 1:
                table = Table(title="검색 결과")
                table.add_column("종목코드")
                table.add_column("종목명")
                for _, row in match.head(10).iterrows():
                    table.add_row(row["stock_code"], row["stock_name"])
                console.print(table)
                sel = _input("종목코드를 선택하세요")
                if sel and sel.isdigit() and len(sel) == 6:
                    return sel
                return code
    except Exception:
        pass

    return code


def _sparkline(values: list[float | int], width: int = 30) -> str:
    """간단한 ASCII 스파크라인을 생성한다."""
    if not values:
        return ""
    blocks = " ▁▂▃▄▅▆▇█"
    mn, mx = min(values), max(values)
    rng = mx - mn if mx != mn else 1

    # 값을 width 크기로 리샘플링
    if len(values) > width:
        step = len(values) / width
        sampled = [values[int(i * step)] for i in range(width)]
    else:
        sampled = values

    return "".join(blocks[min(int((v - mn) / rng * 8), 8)] for v in sampled)


def _format_number(val) -> str:
    """숫자를 천단위 콤마 형식으로 포맷한다."""
    if val is None:
        return "-"
    try:
        n = float(val)
        if n == int(n):
            return f"{int(n):,}"
        return f"{n:,.2f}"
    except (ValueError, TypeError):
        return str(val)


def _color_change(val) -> str:
    """등락률에 색상을 적용한다."""
    if val is None:
        return "[dim]-[/dim]"
    try:
        n = float(val)
        if n > 0:
            return f"[red]+{n:.2f}%[/red]"
        elif n < 0:
            return f"[blue]{n:.2f}%[/blue]"
        return f"[dim]{n:.2f}%[/dim]"
    except (ValueError, TypeError):
        return str(val)


# ================================================================== #
#  1. 종목 시세 조회
# ================================================================== #

def menu_price() -> None:
    """종목 시세 조회 메뉴."""
    code_input = _input("종목코드 또는 종목명 입력")
    if not code_input:
        return

    stock_code = _resolve_stock(code_input)

    while True:
        console.print("\n[bold]종목 시세 조회[/bold]")
        console.print("  1. 현재가 조회")
        console.print("  2. 일봉 차트 (기간 지정)")
        console.print("  3. 호가 10단계")
        console.print("  0. 돌아가기")

        sel = _input()
        if sel is None or sel == "0":
            return

        if sel == "1":
            _show_current_price(stock_code)
        elif sel == "2":
            _show_daily_chart(stock_code)
        elif sel == "3":
            _show_orderbook(stock_code)


def _show_current_price(stock_code: str) -> None:
    """현재가를 조회하여 표시한다."""
    with console.status("현재가 조회 중..."):
        try:
            from src.collectors.kis_price import KISPriceCollector
            price = KISPriceCollector()
            data = price.get_current_price(stock_code)
        except Exception as e:
            console.print(f"[red]조회 실패: {e}[/red]")
            return

    table = Table(title=f"현재가 - {stock_code}", show_header=False, padding=(0, 2))
    table.add_column("항목", style="bold")
    table.add_column("값", justify="right")

    for key, val in data.items():
        if key == "종목코드":
            continue
        if key == "등락률":
            table.add_row(key, _color_change(val))
        else:
            table.add_row(key, _format_number(val))

    console.print(table)


def _show_daily_chart(stock_code: str) -> None:
    """일봉 데이터를 조회하여 표시한다."""
    days_input = _input("최근 N일 (기본 30)")
    if days_input is None:
        return
    days = int(days_input) if days_input.isdigit() else 30

    end = datetime.now().strftime("%Y%m%d")
    start = (datetime.now() - timedelta(days=days + 10)).strftime("%Y%m%d")

    with console.status("일봉 데이터 조회 중..."):
        try:
            from src.collectors.kis_price import KISPriceCollector
            collector = KISPriceCollector()
            df = collector.get_price_history(stock_code, start, end, period="D")
        except Exception as e:
            console.print(f"[red]조회 실패: {e}[/red]")
            return

    if df.empty:
        console.print("[yellow]데이터가 없습니다.[/yellow]")
        return

    df = df.tail(days)

    # 요약 테이블
    table = Table(title=f"일봉 시세 - {stock_code} (최근 {len(df)}일)")
    table.add_column("날짜", style="cyan")
    table.add_column("시가", justify="right")
    table.add_column("고가", justify="right")
    table.add_column("저가", justify="right")
    table.add_column("종가", justify="right")
    table.add_column("거래량", justify="right")

    for _, row in df.iterrows():
        date_str = row["날짜"].strftime("%Y-%m-%d") if hasattr(row["날짜"], "strftime") else str(row["날짜"])[:10]
        table.add_row(
            date_str,
            _format_number(row.get("시가")),
            _format_number(row.get("고가")),
            _format_number(row.get("저가")),
            _format_number(row.get("종가")),
            _format_number(row.get("거래량")),
        )

    console.print(table)

    # ASCII 차트
    close_prices = df["종가"].dropna().tolist()
    if close_prices:
        spark = _sparkline(close_prices, width=min(len(close_prices), 50))
        console.print(f"\n  종가 추이: {spark}")
        console.print(f"  최저 {_format_number(min(close_prices))} → 최고 {_format_number(max(close_prices))}")


def _show_orderbook(stock_code: str) -> None:
    """호가 10단계를 표시한다."""
    with console.status("호가 조회 중..."):
        try:
            from src.collectors.kis_price import KISPriceCollector
            collector = KISPriceCollector()
            data = collector.get_orderbook(stock_code)
        except Exception as e:
            console.print(f"[red]조회 실패: {e}[/red]")
            return

    table = Table(title=f"호가 10단계 - {stock_code}")
    table.add_column("매도잔량", justify="right", style="blue")
    table.add_column("매도호가", justify="right", style="blue")
    table.add_column("매수호가", justify="right", style="red")
    table.add_column("매수잔량", justify="right", style="red")

    asks = data.get("매도호가", [])
    bids = data.get("매수호가", [])

    # 매도 호가는 역순(10→1)
    for i in range(min(10, len(asks)) - 1, -1, -1):
        ask = asks[i] if i < len(asks) else {}
        bid = bids[i] if i < len(bids) else {}
        table.add_row(
            _format_number(ask.get("잔량")),
            _format_number(ask.get("호가")),
            _format_number(bid.get("호가")),
            _format_number(bid.get("잔량")),
        )

    console.print(table)
    console.print(
        f"  매도총잔량: {_format_number(data.get('매도총잔량'))}  "
        f"매수총잔량: {_format_number(data.get('매수총잔량'))}"
    )


# ================================================================== #
#  2. 재무제표 조회
# ================================================================== #

def menu_financial() -> None:
    """재무제표 조회 메뉴."""
    code_input = _input("종목코드 또는 종목명 입력")
    if not code_input:
        return

    stock_code = _resolve_stock(code_input)

    while True:
        console.print("\n[bold]재무제표 조회[/bold]")
        console.print("  1. 주요 재무지표")
        console.print("  2. 재무상태표")
        console.print("  3. 손익계산서")
        console.print("  4. 현금흐름표")
        console.print("  5. 전체 재무제표")
        console.print("  0. 돌아가기")

        sel = _input()
        if sel is None or sel == "0":
            return

        year_input = _input("조회 연도 (기본: 최근 3년)")
        if year_input and year_input.isdigit():
            years = [year_input]
        else:
            current_year = datetime.now().year
            years = [str(y) for y in range(current_year - 3, current_year)]

        if sel == "1":
            _show_key_metrics(stock_code, years)
        elif sel in ("2", "3", "4", "5"):
            sj_map = {"2": "BS", "3": "IS", "4": "CF", "5": None}
            _show_financial_statement(stock_code, years[-1], sj_map[sel])


def _show_key_metrics(stock_code: str, years: list[str]) -> None:
    """주요 재무지표를 연도별로 표시한다."""
    with console.status("재무지표 조회 중..."):
        try:
            from src.collectors.dart_financial import DARTFinancialCollector
            dart = DARTFinancialCollector()
            rows = []
            for year in years:
                try:
                    m = dart.get_key_metrics(stock_code, year)
                    rows.append(m)
                except Exception:
                    pass
        except Exception as e:
            console.print(f"[red]조회 실패: {e}[/red]")
            return

    if not rows:
        console.print("[yellow]데이터가 없습니다.[/yellow]")
        return

    table = Table(title=f"주요 재무지표 - {stock_code}")
    table.add_column("항목", style="bold")
    for row in rows:
        table.add_column(str(row.get("연도", "")), justify="right")

    metrics_keys = [
        ("매출액", "매출액"), ("영업이익", "영업이익"), ("당기순이익", "당기순이익"),
        ("자산총계", "자산총계"), ("부채총계", "부채총계"), ("자본총계", "자본총계"),
        ("ROE", "ROE"), ("ROA", "ROA"), ("부채비율", "부채비율"),
        ("영업이익률", "영업이익률"), ("순이익률", "순이익률"),
    ]

    for label, key in metrics_keys:
        vals = []
        for row in rows:
            v = row.get(key)
            if key in ("ROE", "ROA", "부채비율", "영업이익률", "순이익률"):
                vals.append(f"{v:.2f}%" if v is not None else "-")
            else:
                vals.append(_format_number(v))
        table.add_row(label, *vals)

    console.print(table)


def _show_financial_statement(stock_code: str, year: str, sj_div: str | None) -> None:
    """재무제표를 표시한다."""
    label = {"BS": "재무상태표", "IS": "손익계산서", "CF": "현금흐름표"}.get(sj_div, "전체")

    with console.status(f"{label} 조회 중..."):
        try:
            from src.collectors.dart_financial import DARTFinancialCollector
            dart = DARTFinancialCollector()
            df = dart.get_financial_statement(stock_code, year, sj_div=sj_div)
        except Exception as e:
            console.print(f"[red]조회 실패: {e}[/red]")
            return

    if df.empty:
        console.print("[yellow]데이터가 없습니다.[/yellow]")
        return

    table = Table(title=f"{label} - {stock_code} ({year})")
    table.add_column("계정명", style="bold")
    if "당기금액" in df.columns:
        table.add_column("당기금액", justify="right")
    if "전기금액" in df.columns:
        table.add_column("전기금액", justify="right")
    if "전전기금액" in df.columns:
        table.add_column("전전기금액", justify="right")

    for _, row in df.iterrows():
        vals = [str(row.get("계정명", ""))]
        for col in ("당기금액", "전기금액", "전전기금액"):
            if col in df.columns:
                vals.append(_format_number(row.get(col)))
        table.add_row(*vals)

    console.print(table)


# ================================================================== #
#  3. 종목 검색/순위
# ================================================================== #

def menu_ranking() -> None:
    """종목 검색/순위 메뉴."""
    while True:
        console.print("\n[bold]종목 검색/순위[/bold]")
        console.print("  1. 시가총액 순위")
        console.print("  2. 거래량 순위")
        console.print("  3. 등락률 순위 (상승)")
        console.print("  4. 등락률 순위 (하락)")
        console.print("  5. 업종별 조회")
        console.print("  0. 돌아가기")

        sel = _input()
        if sel is None or sel == "0":
            return

        market = _input("시장 선택 (KOSPI/KOSDAQ/ALL, 기본 ALL)")
        market = market.upper() if market else "ALL"

        top_input = _input("상위 N개 (기본 20)")
        top_n = int(top_input) if top_input and top_input.isdigit() else 20

        if sel in ("1", "2", "3", "4"):
            _show_ranking(sel, market, top_n)
        elif sel == "5":
            sector = _input("업종코드 입력 (예: 0001)")
            if sector:
                _show_sector(sector)


def _show_ranking(rank_type: str, market: str, top_n: int) -> None:
    """순위 데이터를 표시한다."""
    label_map = {"1": "시가총액", "2": "거래량", "3": "상승률", "4": "하락률"}
    label = label_map.get(rank_type, "")

    with console.status(f"{label} 순위 조회 중..."):
        try:
            from src.collectors.kis_search import KISSearchCollector
            search = KISSearchCollector()

            if rank_type == "1":
                df = search.get_market_cap_ranking(market=market, top_n=top_n)
            elif rank_type == "2":
                df = search.get_volume_ranking(market=market, top_n=top_n)
            elif rank_type == "3":
                df = search.get_fluctuation_ranking(market=market, direction="up", top_n=top_n)
            else:
                df = search.get_fluctuation_ranking(market=market, direction="down", top_n=top_n)
        except Exception as e:
            console.print(f"[red]조회 실패: {e}[/red]")
            return

    if df.empty:
        console.print("[yellow]데이터가 없습니다.[/yellow]")
        return

    table = Table(title=f"{label} 순위 ({market}, 상위 {len(df)})")
    for col in df.columns:
        justify = "right" if col not in ("종목코드", "종목명") else "left"
        table.add_column(col, justify=justify)

    for _, row in df.iterrows():
        vals = []
        for col in df.columns:
            if col == "등락률":
                vals.append(_color_change(row[col]))
            else:
                vals.append(_format_number(row[col]) if col not in ("종목코드", "종목명") else str(row[col]))
        table.add_row(*vals)

    console.print(table)


def _show_sector(sector_code: str) -> None:
    """업종별 종목을 표시한다."""
    with console.status("업종 종목 조회 중..."):
        try:
            from src.collectors.kis_search import KISSearchCollector
            search = KISSearchCollector()
            df = search.get_sector_stocks(sector_code)
        except Exception as e:
            console.print(f"[red]조회 실패: {e}[/red]")
            return

    if df.empty:
        console.print("[yellow]데이터가 없습니다.[/yellow]")
        return

    table = Table(title=f"업종 {sector_code}")
    for col in df.columns:
        table.add_column(col)

    for _, row in df.iterrows():
        table.add_row(*[str(row[col]) for col in df.columns])

    console.print(table)


# ================================================================== #
#  4. 조건 필터링
# ================================================================== #

def menu_screening() -> None:
    """조건 필터링(스크리닝) 메뉴."""
    while True:
        console.print("\n[bold]조건 필터링[/bold]")
        console.print("  1. 가치주 프리셋 (PER<10, PBR<1, ROE>10%)")
        console.print("  2. 성장주 프리셋 (영업이익률>15%, ROE>10%)")
        console.print("  3. 배당주 프리셋 (ROE>5%, 부채비율<150%)")
        console.print("  4. 거래 활발 종목")
        console.print("  5. 커스텀 조건 입력")
        console.print("  0. 돌아가기")

        sel = _input()
        if sel is None or sel == "0":
            return

        if sel in ("1", "2", "3", "4"):
            _run_preset(sel)
        elif sel == "5":
            _run_custom_screening()


def _run_preset(preset_num: str) -> None:
    """프리셋 스크리닝을 실행한다."""
    from src.processors.screening import (
        preset_dividend_stocks,
        preset_growth_stocks,
        preset_high_volume,
        preset_value_stocks,
    )

    presets = {
        "1": ("가치주", preset_value_stocks),
        "2": ("성장주", preset_growth_stocks),
        "3": ("배당주", preset_dividend_stocks),
        "4": ("거래활발", preset_high_volume),
    }

    label, func = presets[preset_num]

    market = _input("시장 (KOSPI/KOSDAQ/ALL, 기본 ALL)")
    market = market.upper() if market else "ALL"

    top_input = _input("조회 종목 수 (기본 50)")
    top_n = int(top_input) if top_input and top_input.isdigit() else 50

    with console.status(f"{label} 필터링 중... (시간이 걸릴 수 있습니다)"):
        try:
            if preset_num == "4":
                df = func(market=market, top_n=top_n)
            else:
                df = func(market=market, top_n=top_n)
        except Exception as e:
            console.print(f"[red]필터링 실패: {e}[/red]")
            return

    _display_screening_result(df, label)


def _run_custom_screening() -> None:
    """커스텀 조건 스크리닝을 실행한다."""
    from src.processors.screening import ScreeningCondition, screen_with_financials

    conditions: list[ScreeningCondition] = []
    console.print("[dim]조건을 추가하세요. 완료하면 '실행' 입력.[/dim]")

    available_cols = ["PER", "PBR", "ROE", "ROA", "부채비율", "영업이익률", "순이익률",
                      "현재가", "시가총액", "거래량", "등락률"]
    available_ops = [">", ">=", "<", "<=", "==", "!=", "between"]

    while True:
        console.print(f"\n현재 조건 수: {len(conditions)}")
        console.print(f"  사용 가능 항목: {', '.join(available_cols)}")
        console.print(f"  연산자: {', '.join(available_ops)}")

        action = _input("항목명 입력 (또는 '실행'/'삭제'/'초기화')")
        if action is None:
            return
        if action == "실행":
            break
        if action == "초기화":
            conditions.clear()
            console.print("[yellow]조건이 초기화되었습니다.[/yellow]")
            continue
        if action == "삭제" and conditions:
            conditions.pop()
            console.print("[yellow]마지막 조건이 삭제되었습니다.[/yellow]")
            continue

        column = action
        op = _input("연산자 (>, <, >=, <=, ==, !=, between)")
        if not op:
            continue

        if op == "between":
            min_val = _input("최소값")
            max_val = _input("최대값")
            if min_val and max_val:
                try:
                    conditions.append(ScreeningCondition(
                        column=column, operator="between",
                        value=(float(min_val), float(max_val)),
                    ))
                    console.print(f"[green]조건 추가: {column} between {min_val}~{max_val}[/green]")
                except ValueError:
                    console.print("[red]숫자를 입력해주세요.[/red]")
        else:
            val = _input("값")
            if val:
                try:
                    conditions.append(ScreeningCondition(
                        column=column, operator=op, value=float(val),
                    ))
                    console.print(f"[green]조건 추가: {column} {op} {val}[/green]")
                except ValueError:
                    console.print("[red]숫자를 입력해주세요.[/red]")

    if not conditions:
        console.print("[yellow]조건이 없어 필터링을 건너뜁니다.[/yellow]")
        return

    market = _input("시장 (KOSPI/KOSDAQ/ALL, 기본 ALL)")
    market = market.upper() if market else "ALL"

    with console.status("커스텀 필터링 중..."):
        try:
            df = screen_with_financials(
                market=market, conditions=conditions, strategy_name="custom",
            )
        except Exception as e:
            console.print(f"[red]필터링 실패: {e}[/red]")
            return

    _display_screening_result(df, "커스텀")


def _display_screening_result(df, label: str) -> None:
    """스크리닝 결과를 테이블로 표시한다."""
    if df is None or df.empty:
        console.print("[yellow]조건을 만족하는 종목이 없습니다.[/yellow]")
        return

    table = Table(title=f"{label} 필터링 결과 ({len(df)}건)")
    display_cols = [c for c in df.columns if c not in ("순위",)]
    for col in display_cols:
        justify = "right" if col not in ("종목코드", "종목명") else "left"
        table.add_column(col, justify=justify, overflow="fold")

    for _, row in df.head(30).iterrows():
        vals = []
        for col in display_cols:
            if col == "등락률":
                vals.append(_color_change(row.get(col)))
            elif col in ("종목코드", "종목명"):
                vals.append(str(row.get(col, "")))
            else:
                vals.append(_format_number(row.get(col)))
        table.add_row(*vals)

    console.print(table)

    # Excel 내보내기
    export = _input("Excel로 내보내기? (y/n, 기본 n)")
    if export and export.lower() in ("y", "yes"):
        try:
            from src.storage.exporter import export_screening_result
            path = export_screening_result(df, f"{label} 필터링")
            console.print(f"[green]내보내기 완료: {path}[/green]")
        except Exception as e:
            console.print(f"[red]내보내기 실패: {e}[/red]")


# ================================================================== #
#  5. 실시간 모니터링
# ================================================================== #

def menu_realtime() -> None:
    """실시간 모니터링 메뉴."""
    # 장 운영시간 체크
    now = datetime.now()
    is_market = now.weekday() < 5 and 9 <= now.hour < 16

    if not is_market:
        console.print("[yellow]현재 장 운영시간이 아닙니다 (평일 09:00~15:30).[/yellow]")
        console.print("[yellow]REST API 폴링 모드로 실행합니다.[/yellow]")

    codes_input = _input("종목코드 입력 (쉼표로 구분, 최대 40종목)")
    if not codes_input:
        return

    codes = [c.strip() for c in codes_input.split(",") if c.strip()]
    if len(codes) > 40:
        console.print("[yellow]최대 40종목까지 가능합니다. 처음 40종목만 사용합니다.[/yellow]")
        codes = codes[:40]

    console.print(f"\n모니터링 종목: {', '.join(codes)}")
    console.print("[dim]Ctrl+C로 종료[/dim]\n")

    _poll_realtime(codes)


def _poll_realtime(codes: list[str]) -> None:
    """REST API 폴링으로 실시간 시세를 표시한다."""
    from src.collectors.kis_price import KISPriceCollector
    collector = KISPriceCollector()

    try:
        with Live(console=console, refresh_per_second=1) as live:
            while True:
                table = Table(title=f"실시간 시세 ({datetime.now().strftime('%H:%M:%S')})")
                table.add_column("종목코드", style="cyan")
                table.add_column("현재가", justify="right")
                table.add_column("전일대비", justify="right")
                table.add_column("등락률", justify="right")
                table.add_column("거래량", justify="right")
                table.add_column("시가", justify="right")
                table.add_column("고가", justify="right")
                table.add_column("저가", justify="right")

                for code in codes:
                    try:
                        data = collector.get_current_price(code)
                        change_rate = data.get("등락률")
                        table.add_row(
                            code,
                            _format_number(data.get("현재가")),
                            _format_number(data.get("전일대비")),
                            _color_change(change_rate),
                            _format_number(data.get("누적거래량")),
                            _format_number(data.get("시가")),
                            _format_number(data.get("고가")),
                            _format_number(data.get("저가")),
                        )
                    except Exception:
                        table.add_row(code, "[red]조회실패[/red]", "", "", "", "", "", "")

                live.update(table)
                time.sleep(3)  # 3초 간격 갱신

    except KeyboardInterrupt:
        console.print("\n[yellow]모니터링을 종료합니다.[/yellow]")


# ================================================================== #
#  6. 데이터 내보내기
# ================================================================== #

def menu_export() -> None:
    """데이터 내보내기 메뉴."""
    while True:
        console.print("\n[bold]데이터 내보내기[/bold]")
        console.print("  1. 특정 종목 리포트 (Excel)")
        console.print("  2. DB 전체 데이터 (CSV)")
        console.print("  3. 필터링 결과 내보내기")
        console.print("  0. 돌아가기")

        sel = _input()
        if sel is None or sel == "0":
            return

        if sel == "1":
            _export_stock_report()
        elif sel == "2":
            _export_all_csv()
        elif sel == "3":
            _export_screening()


def _export_stock_report() -> None:
    """종목 리포트를 Excel로 내보낸다."""
    code_input = _input("종목코드 입력")
    if not code_input:
        return

    stock_code = _resolve_stock(code_input)

    with console.status("리포트 생성 중..."):
        try:
            from src.storage.database import DatabaseManager
            from src.storage.exporter import export_stock_report
            db = DatabaseManager()
            path = export_stock_report(stock_code, db)
            console.print(f"[green]리포트 생성 완료: {path}[/green]")
        except Exception as e:
            console.print(f"[red]생성 실패: {e}[/red]")


def _export_all_csv() -> None:
    """DB 전체 데이터를 CSV로 내보낸다."""
    with console.status("CSV 내보내기 중..."):
        try:
            from src.storage.database import DatabaseManager
            from src.storage.exporter import DataExporter
            db = DatabaseManager()
            exporter = DataExporter()
            paths = []

            for table_name, query in [
                ("stocks", "SELECT * FROM stocks"),
                ("daily_prices", "SELECT * FROM daily_prices ORDER BY stock_code, trade_date"),
                ("financial_metrics", "SELECT * FROM financial_metrics ORDER BY stock_code"),
                ("screening_results", "SELECT * FROM screening_results ORDER BY run_date DESC"),
            ]:
                import pandas as pd
                from sqlalchemy import text as sa_text
                df = pd.read_sql(sa_text(query), db.engine)
                if not df.empty:
                    path = exporter.export_to_csv(df, table_name)
                    paths.append(path)

            for p in paths:
                console.print(f"[green]  {p}[/green]")
            console.print(f"[green]CSV 내보내기 완료: {len(paths)}개 파일[/green]")
        except Exception as e:
            console.print(f"[red]내보내기 실패: {e}[/red]")


def _export_screening() -> None:
    """저장된 필터링 결과를 내보낸다."""
    with console.status("필터링 결과 조회 중..."):
        try:
            from src.storage.database import DatabaseManager
            db = DatabaseManager()
            df = db.get_screening_results()
        except Exception as e:
            console.print(f"[red]조회 실패: {e}[/red]")
            return

    if df.empty:
        console.print("[yellow]저장된 필터링 결과가 없습니다.[/yellow]")
        return

    strategies = df["strategy_name"].unique().tolist()
    console.print(f"저장된 전략: {', '.join(strategies)}")

    name = _input("전략명 입력 (전체: enter)")
    filtered = db.get_screening_results(strategy_name=name if name else None)

    if filtered.empty:
        console.print("[yellow]결과가 없습니다.[/yellow]")
        return

    try:
        from src.storage.exporter import DataExporter
        exporter = DataExporter()
        path = exporter.export_to_excel({"스크리닝결과": filtered}, f"screening_{name or 'all'}")
        console.print(f"[green]내보내기 완료: {path}[/green]")
    except Exception as e:
        console.print(f"[red]내보내기 실패: {e}[/red]")


# ================================================================== #
#  7. 자동 수집 실행
# ================================================================== #

def menu_collect() -> None:
    """자동 수집 실행 메뉴."""
    while True:
        console.print("\n[bold]자동 수집 실행[/bold]")
        console.print("  1. 지금 바로 전체 수집")
        console.print("  2. 일봉 시세만 수집")
        console.print("  3. 재무제표만 수집")
        console.print("  4. 종목 마스터만 갱신")
        console.print("  0. 돌아가기")

        sel = _input()
        if sel is None or sel == "0":
            return

        if sel == "1":
            _collect_all()
        elif sel == "2":
            _collect_daily()
        elif sel == "3":
            _collect_financials()
        elif sel == "4":
            _collect_master()


def _get_collection_codes() -> list[str]:
    """수집 대상 종목을 선택한다."""
    console.print("  1. 시가총액 상위 N종목 (기본)")
    console.print("  2. 직접 지정")

    sel = _input("선택")
    if sel == "2":
        codes_input = _input("종목코드 (쉼표 구분)")
        if codes_input:
            return [c.strip() for c in codes_input.split(",") if c.strip()]
        return []

    top_input = _input("상위 N종목 (기본 50)")
    top_n = int(top_input) if top_input and top_input.isdigit() else 50

    market = _input("시장 (KOSPI/KOSDAQ/ALL, 기본 ALL)")
    market = market.upper() if market else "ALL"

    with console.status("종목 리스트 조회 중..."):
        try:
            from src.collectors.kis_search import KISSearchCollector
            search = KISSearchCollector()
            df = search.get_market_cap_ranking(market=market, top_n=top_n)
            codes = df["종목코드"].tolist() if not df.empty else []
            console.print(f"  {len(codes)}개 종목 선택됨")
            return codes
        except Exception as e:
            console.print(f"[red]종목 조회 실패: {e}[/red]")
            return []


def _collect_daily() -> None:
    """일봉 시세를 수집한다."""
    codes = _get_collection_codes()
    if not codes:
        return

    from src.collectors.kis_price import KISPriceCollector
    from src.storage.database import DatabaseManager

    collector = KISPriceCollector()
    db = DatabaseManager()
    today = datetime.now().strftime("%Y%m%d")
    start = (datetime.now() - timedelta(days=7)).strftime("%Y%m%d")

    collected, errors = 0, 0
    start_time = time.time()

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TextColumn("{task.completed}/{task.total}"),
        TimeElapsedColumn(),
        console=console,
    ) as progress:
        task = progress.add_task("일봉 수집", total=len(codes))
        for code in codes:
            try:
                df = collector.get_price_history(code, start, today, period="D")
                if not df.empty:
                    db.save_daily_prices(code, df)
                    collected += 1
            except Exception as e:
                logger.warning("일봉 수집 실패 (%s): %s", code, e)
                errors += 1
            progress.advance(task)

    elapsed = time.time() - start_time
    console.print(f"\n[green]일봉 수집 완료[/green]")
    console.print(f"  수집 종목: {collected}/{len(codes)}")
    console.print(f"  에러: {errors}건")
    console.print(f"  소요 시간: {elapsed:.1f}초")


def _collect_financials() -> None:
    """재무제표를 수집한다."""
    codes = _get_collection_codes()
    if not codes:
        return

    from src.collectors.dart_financial import DARTFinancialCollector
    from src.storage.database import DatabaseManager

    dart = DARTFinancialCollector()
    db = DatabaseManager()
    year = str(datetime.now().year - 1)

    collected, errors = 0, 0
    start_time = time.time()

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TextColumn("{task.completed}/{task.total}"),
        TimeElapsedColumn(),
        console=console,
    ) as progress:
        task = progress.add_task(f"재무제표 수집 ({year})", total=len(codes))
        for code in codes:
            try:
                metrics = dart.get_key_metrics(code, year)
                db.save_financial_metrics(code, metrics)
                collected += 1
            except Exception as e:
                logger.warning("재무제표 수집 실패 (%s): %s", code, e)
                errors += 1
            progress.advance(task)

    elapsed = time.time() - start_time
    console.print(f"\n[green]재무제표 수집 완료[/green]")
    console.print(f"  수집 종목: {collected}/{len(codes)}")
    console.print(f"  에러: {errors}건")
    console.print(f"  소요 시간: {elapsed:.1f}초")


def _collect_master() -> None:
    """종목 마스터를 갱신한다."""
    market = _input("시장 (KOSPI/KOSDAQ/ALL, 기본 ALL)")
    market = market.upper() if market else "ALL"

    with console.status("종목 마스터 갱신 중..."):
        try:
            from src.collectors.kis_search import KISSearchCollector
            from src.storage.database import DatabaseManager
            search = KISSearchCollector()
            db = DatabaseManager()
            df = search.get_stock_list(market=market)
            saved = db.save_stock_info(df)
            console.print(f"[green]종목 마스터 갱신 완료: {saved}건[/green]")
        except Exception as e:
            console.print(f"[red]갱신 실패: {e}[/red]")


def _collect_all() -> None:
    """전체 데이터를 순차 수집한다."""
    console.print("[bold]전체 데이터 수집을 시작합니다.[/bold]\n")

    console.print("[bold cyan]1/3 종목 마스터 갱신[/bold cyan]")
    _collect_master()

    console.print("\n[bold cyan]2/3 일봉 시세 수집[/bold cyan]")
    _collect_daily()

    console.print("\n[bold cyan]3/3 재무제표 수집[/bold cyan]")
    _collect_financials()

    console.print("\n[bold green]전체 데이터 수집이 완료되었습니다.[/bold green]")


# ================================================================== #
#  8. 설정
# ================================================================== #

def menu_settings() -> None:
    """설정 메뉴."""
    while True:
        console.print("\n[bold]설정[/bold]")
        console.print("  1. 현재 설정값 표시")
        console.print("  2. API 연결 테스트")
        console.print("  0. 돌아가기")

        sel = _input()
        if sel is None or sel == "0":
            return

        if sel == "1":
            _show_settings()
        elif sel == "2":
            _test_api()


def _show_settings() -> None:
    """현재 설정값을 표시한다."""
    from src import settings as cfg

    table = Table(title="현재 설정값")
    table.add_column("항목", style="bold")
    table.add_column("값")

    kis_cfg = cfg.get("kis", {})
    import os
    is_paper = os.getenv("KIS_IS_PAPER_TRADING", "true").lower() == "true"
    base_url = kis_cfg.get("paper" if is_paper else "real", {}).get("base_url", "")

    table.add_row("KIS 서버", f"{'모의투자' if is_paper else '실전'} ({base_url})")
    table.add_row("KIS Rate Limit", f"{kis_cfg.get('rate_limit', {}).get('requests_per_second', 20)}/초")
    table.add_row("DART Base URL", cfg.get("dart", {}).get("base_url", ""))
    table.add_row("DART Rate Limit", f"{cfg.get('dart', {}).get('rate_limit', {}).get('requests_per_day', 10000)}/일")
    table.add_row("DB 경로", cfg.get("storage", {}).get("database_path", ""))
    table.add_row("내보내기 경로", cfg.get("storage", {}).get("export_dir", ""))
    table.add_row("로그 레벨", cfg.get("logging", {}).get("level", "INFO"))

    sched_cfg = cfg.get("scheduler", {})
    table.add_row("스케줄러", "ON" if sched_cfg.get("enabled") else "OFF")
    table.add_row("수집 대상", str(sched_cfg.get("target_stocks", "")))

    console.print(table)


def _test_api() -> None:
    """API 연결을 테스트한다."""
    console.print("\n[bold]API 연결 테스트[/bold]\n")

    # KIS
    with console.status("KIS API 테스트 중..."):
        try:
            from src.auth.kis_auth import KISAuth
            auth = KISAuth()
            token = auth.get_access_token()
            if token:
                console.print("[green]KIS API: 연결 성공 (토큰 발급 완료)[/green]")
            else:
                console.print("[red]KIS API: 토큰 발급 실패[/red]")
        except Exception as e:
            console.print(f"[red]KIS API: 연결 실패 - {e}[/red]")

    # DART
    with console.status("DART API 테스트 중..."):
        try:
            from src.collectors.dart_financial import DARTFinancialCollector
            dart = DARTFinancialCollector()
            dart.get_corp_code_map()
            console.print("[green]DART API: 연결 성공 (기업코드 로드 완료)[/green]")
        except Exception as e:
            console.print(f"[red]DART API: 연결 실패 - {e}[/red]")


# ================================================================== #
#  메인 메뉴
# ================================================================== #

_BANNER = r"""
  ____  _             _      ____        _
 / ___|| |_ ___   ___| | __ |  _ \  __ _| |_ __ _
 \___ \| __/ _ \ / __| |/ / | | | |/ _` | __/ _` |
  ___) | || (_) | (__|   <  | |_| | (_| | || (_| |
 |____/ \__\___/ \___|_|\_\ |____/ \__,_|\__\__,_|
              Collector v0.1.0
"""


def main_menu() -> None:
    """CLI 메인 루프."""
    console.print(_BANNER, style="bold cyan")

    while True:
        console.print("\n[bold]== 메인 메뉴 ==[/bold]")
        console.print("  1. 종목 시세 조회")
        console.print("  2. 재무제표 조회")
        console.print("  3. 종목 검색/순위")
        console.print("  4. 조건 필터링 (스크리닝)")
        console.print("  5. 실시간 모니터링")
        console.print("  6. 데이터 내보내기")
        console.print("  7. 자동 수집 실행")
        console.print("  8. 설정")
        console.print("  0. 종료")

        try:
            sel = _input("메뉴 선택", allow_back=False)
        except (EOFError, KeyboardInterrupt):
            break

        if sel is None or sel == "0":
            console.print("\n[bold]프로그램을 종료합니다.[/bold]")
            break

        menu_map = {
            "1": menu_price,
            "2": menu_financial,
            "3": menu_ranking,
            "4": menu_screening,
            "5": menu_realtime,
            "6": menu_export,
            "7": menu_collect,
            "8": menu_settings,
        }

        handler = menu_map.get(sel)
        if handler:
            try:
                handler()
            except KeyboardInterrupt:
                console.print("\n[yellow]작업이 취소되었습니다.[/yellow]")
            except Exception as e:
                console.print(f"\n[red]오류가 발생했습니다: {e}[/red]")
                logger.exception("메뉴 실행 오류")
        else:
            console.print("[red]잘못된 입력입니다. 0~8 중 선택해주세요.[/red]")
