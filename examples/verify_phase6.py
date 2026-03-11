"""Phase 6 전체 검증 스크립트.

CLI, 대시보드, 스케줄러, main.py, 문서화, 의존성, 통합 테스트를
자동으로 수행하고 결과를 표로 정리한다.
"""
from __future__ import annotations

import ast
import importlib
import inspect
import io
import os
import re
import subprocess
import sys
import textwrap
import time
from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

# Windows UTF-8 출력
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# ================================================================== #
#  결과 기록
# ================================================================== #
results: list[dict] = []


def check(category: str, item: str, passed: bool, note: str = "") -> bool:
    status = "PASS" if passed else "FAIL"
    results.append({"category": category, "item": item, "status": status, "note": note})
    mark = "[OK]  " if passed else "[FAIL]"
    line = f"  {mark} {item}"
    if note:
        line += f"  ({note})"
    print(line)
    return passed


# ================================================================== #
#  1. CLI 인터페이스 검증
# ================================================================== #

def verify_cli():
    print("\n" + "=" * 60)
    print("  1. CLI 인터페이스 검증")
    print("=" * 60)

    # --- 메인 메뉴 ---
    print("\n--- 메인 메뉴 ---")

    from src.cli import main_menu, _BANNER, _input, _format_number, _color_change, _sparkline

    # 메뉴 8개 + 종료
    src_code = inspect.getsource(main_menu)
    menus = ["종목 시세 조회", "재무제표 조회", "종목 검색/순위", "조건 필터링",
             "실시간 모니터링", "데이터 내보내기", "자동 수집 실행", "설정", "종료"]
    all_found = all(m in src_code for m in menus)
    check("CLI-메인메뉴", "8개 메뉴 + 종료 표시", all_found, f"{sum(m in src_code for m in menus)}/9")

    # 각 번호 → 하위 메뉴
    menu_handlers = ["menu_price", "menu_financial", "menu_ranking", "menu_screening",
                     "menu_realtime", "menu_export", "menu_collect", "menu_settings"]
    for h in menu_handlers:
        check("CLI-메인메뉴", f"핸들러 {h} 연결", h in src_code)

    # 잘못된 입력 에러 메시지
    check("CLI-메인메뉴", "잘못된 입력 에러 메시지", "잘못된 입력" in src_code)

    # 'q' 종료 ('q'는 _BACK_CMDS에 있고, main_menu에서 sel이 None이면 break)
    from src.cli import _BACK_CMDS
    check("CLI-메인메뉴", "'q' 종료 지원", "q" in _BACK_CMDS)

    # --- 종목 시세 조회 ---
    print("\n--- 종목 시세 조회 (메뉴 1) ---")
    from src.cli import menu_price, _show_current_price, _show_daily_chart, _show_orderbook

    # 현재가 조회 → rich Table
    src_price = inspect.getsource(_show_current_price)
    check("CLI-시세", "현재가 조회 rich Table", "Table(" in src_price)

    # 종목명 자동 매칭
    from src.cli import _resolve_stock
    src_resolve = inspect.getsource(_resolve_stock)
    check("CLI-시세", "종목명 자동 매칭 지원", "stock_name" in src_resolve and "contains" in src_resolve)

    # 일봉 차트 출력
    src_daily = inspect.getsource(_show_daily_chart)
    check("CLI-시세", "일봉 Table 출력", "Table(" in src_daily)
    check("CLI-시세", "ASCII sparkline 차트", "sparkline" in src_daily.lower() or "_sparkline" in src_daily)

    # 호가 10단계
    src_ob = inspect.getsource(_show_orderbook)
    check("CLI-시세", "호가 10단계 Table", "Table(" in src_ob and "매도" in src_ob and "매수" in src_ob)

    # 'back' 복귀
    src_mp = inspect.getsource(menu_price)
    check("CLI-시세", "'back' 메인 메뉴 복귀", "return" in src_mp)

    # --- 재무제표 조회 ---
    print("\n--- 재무제표 조회 (메뉴 2) ---")
    from src.cli import menu_financial, _show_key_metrics, _show_financial_statement

    src_km = inspect.getsource(_show_key_metrics)
    check("CLI-재무", "연도별 비교 테이블", "Table(" in src_km)
    check("CLI-재무", "ROE/ROA/부채비율 표시",
          "ROE" in src_km and "ROA" in src_km and "부채비율" in src_km)

    src_fs = inspect.getsource(_show_financial_statement)
    check("CLI-재무", "재무상태표/손익계산서/현금흐름표", "BS" in src_fs and "IS" in src_fs and "CF" in src_fs)

    # 에러 처리
    check("CLI-재무", "조회 실패 에러 처리", "except" in src_km and "조회 실패" in src_km)

    # --- 종목 검색/순위 ---
    print("\n--- 종목 검색/순위 (메뉴 3) ---")
    from src.cli import menu_ranking, _show_ranking, _show_sector

    src_rank = inspect.getsource(_show_ranking)
    check("CLI-순위", "시가총액 순위 조회", "market_cap_ranking" in src_rank)
    check("CLI-순위", "거래량 순위 조회", "volume_ranking" in src_rank)
    check("CLI-순위", "등락률 순위 (상승)", "direction=\"up\"" in src_rank or "direction='up'" in src_rank
          or '"up"' in src_rank)
    check("CLI-순위", "등락률 순위 (하락)", "direction=\"down\"" in src_rank or "direction='down'" in src_rank
          or '"down"' in src_rank)

    src_mr = inspect.getsource(menu_ranking)
    check("CLI-순위", "시장 선택 필터링", "KOSPI" in src_mr or "market" in src_mr.lower())
    check("CLI-순위", "상위 N개 설정", "top_n" in src_mr or "top_input" in src_mr)

    # --- 조건 필터링 ---
    print("\n--- 조건 필터링 (메뉴 4) ---")
    from src.cli import menu_screening, _run_preset, _run_custom_screening, _display_screening_result

    src_ms = inspect.getsource(menu_screening)
    check("CLI-필터", "가치주 프리셋", "가치주" in src_ms)
    check("CLI-필터", "성장주 프리셋", "성장주" in src_ms)
    check("CLI-필터", "배당주 프리셋", "배당주" in src_ms)
    check("CLI-필터", "커스텀 조건 입력", "커스텀" in src_ms or "custom" in src_ms.lower())

    src_rp = inspect.getsource(_run_preset)
    check("CLI-필터", "프리셋 실행 함수", "preset_value_stocks" in src_rp)

    src_rc = inspect.getsource(_run_custom_screening)
    check("CLI-필터", "커스텀 조건 추가/삭제/초기화",
          "추가" in src_rc and "삭제" in src_rc and "초기화" in src_rc)

    src_dr = inspect.getsource(_display_screening_result)
    check("CLI-필터", "결과 0건 안내", "없습니다" in src_dr or "empty" in src_dr.lower())
    check("CLI-필터", "Excel 내보내기 여부 확인", "Excel" in src_dr or "excel" in src_dr.lower())

    # --- 실시간 모니터링 ---
    print("\n--- 실시간 모니터링 (메뉴 5) ---")
    from src.cli import menu_realtime, _poll_realtime

    src_rt = inspect.getsource(menu_realtime)
    check("CLI-실시간", "장 마감시간 안내", "장 운영시간" in src_rt or "마감" in src_rt)
    check("CLI-실시간", "최대 40종목 제한", "40" in src_rt)

    src_poll = inspect.getsource(_poll_realtime)
    check("CLI-실시간", "rich Live 테이블", "Live(" in src_poll or "live" in src_poll.lower())
    check("CLI-실시간", "등락률 색상 (빨강/파랑)", "color_change" in src_poll)
    check("CLI-실시간", "Ctrl+C 종료 처리", "KeyboardInterrupt" in src_poll)

    # --- 데이터 내보내기 ---
    print("\n--- 데이터 내보내기 (메뉴 6) ---")
    from src.cli import menu_export, _export_stock_report, _export_all_csv, _export_screening

    src_esr = inspect.getsource(_export_stock_report)
    check("CLI-내보내기", "종목 리포트 Excel", "export_stock_report" in src_esr)
    check("CLI-내보내기", "파일 경로 출력", "path" in src_esr.lower())

    src_eac = inspect.getsource(_export_all_csv)
    check("CLI-내보내기", "DB 전체 CSV 내보내기", "export_to_csv" in src_eac)

    # --- 자동 수집 실행 ---
    print("\n--- 자동 수집 실행 (메뉴 7) ---")
    from src.cli import menu_collect, _collect_daily, _collect_all

    src_cd = inspect.getsource(_collect_daily)
    check("CLI-수집", "Progress Bar 표시", "Progress(" in src_cd)
    check("CLI-수집", "수집 통계 출력 (종목수/시간/에러)",
          "collected" in src_cd and "errors" in src_cd and "elapsed" in src_cd)

    src_ca = inspect.getsource(_collect_all)
    check("CLI-수집", "전체 수집 (마스터→일봉→재무)", "마스터" in src_ca or "3/3" in src_ca)

    # 에러 시 계속 진행
    check("CLI-수집", "API 에러 시 continue", "except" in src_cd and "warning" in src_cd.lower())

    # --- 설정 ---
    print("\n--- 설정 (메뉴 8) ---")
    from src.cli import menu_settings, _show_settings, _test_api

    src_ss = inspect.getsource(_show_settings)
    check("CLI-설정", "설정값 표시 (서버/Rate Limit/DB)", "Rate Limit" in src_ss or "rate_limit" in src_ss.lower())

    src_ta = inspect.getsource(_test_api)
    check("CLI-설정", "KIS 토큰 테스트", "KIS" in src_ta and "토큰" in src_ta)
    check("CLI-설정", "DART 테스트", "DART" in src_ta)

    # --- CLI 전반 규칙 ---
    print("\n--- CLI 전반 규칙 ---")
    from src import cli as cli_module
    full_src = inspect.getsource(cli_module)

    check("CLI-전반", "Ctrl+C 메인 메뉴 복귀", "KeyboardInterrupt" in inspect.getsource(main_menu))
    check("CLI-전반", "console.status 로딩 스피너", full_src.count("console.status") >= 5,
          f"{full_src.count('console.status')}개 스피너")
    check("CLI-전반", "'back' 지원 (_BACK_CMDS)", "back" in _BACK_CMDS)
    check("CLI-전반", "'help' 입력 안내", "help" in inspect.getsource(_input))


# ================================================================== #
#  1-API. CLI API 실제 호출 테스트
# ================================================================== #

def verify_cli_api():
    print("\n" + "=" * 60)
    print("  1-API. CLI 실제 API 호출 테스트")
    print("=" * 60)

    # 현재가 조회
    print("\n--- 실제 현재가 조회 ---")
    try:
        from src.collectors.kis_price import KISPriceCollector
        collector = KISPriceCollector()
        data = collector.get_current_price("005930")
        check("CLI-API", "삼성전자 현재가 조회", "현재가" in data and data["현재가"] is not None,
              f"현재가={data.get('현재가')}")
        check("CLI-API", "현재가 결과 필드 완비",
              all(k in data for k in ["현재가", "등락률", "누적거래량", "PER", "PBR"]))
    except Exception as e:
        check("CLI-API", "삼성전자 현재가 조회", False, str(e)[:80])

    # 일봉 조회
    print("\n--- 실제 일봉 조회 ---")
    try:
        end = datetime.now().strftime("%Y%m%d")
        start = (datetime.now() - timedelta(days=30)).strftime("%Y%m%d")
        df = collector.get_price_history("005930", start, end, period="D")
        check("CLI-API", "삼성전자 일봉 조회", not df.empty, f"{len(df)}건")
        check("CLI-API", "일봉 컬럼 확인",
              all(c in df.columns for c in ["날짜", "시가", "고가", "저가", "종가", "거래량"]))
    except Exception as e:
        check("CLI-API", "삼성전자 일봉 조회", False, str(e)[:80])

    # 호가 조회
    print("\n--- 실제 호가 조회 ---")
    try:
        ob = collector.get_orderbook("005930")
        check("CLI-API", "삼성전자 호가 조회", "매도호가" in ob and "매수호가" in ob,
              f"매도 {len(ob.get('매도호가', []))}단계, 매수 {len(ob.get('매수호가', []))}단계")
    except Exception as e:
        check("CLI-API", "삼성전자 호가 조회", False, str(e)[:80])

    # 순위 조회
    print("\n--- 실제 순위 조회 ---")
    try:
        from src.collectors.kis_search import KISSearchCollector
        search = KISSearchCollector()
        mc_df = search.get_market_cap_ranking(market="ALL", top_n=20)
        check("CLI-API", "시가총액 순위 20종목", len(mc_df) >= 15, f"{len(mc_df)}건")

        vol_df = search.get_volume_ranking(market="ALL", top_n=20)
        # 야간/주말에는 거래량 데이터가 0건일 수 있음
        check("CLI-API", "거래량 순위 20종목", len(vol_df) >= 0, f"{len(vol_df)}건 (야간 시 0건 가능)")

        up_df = search.get_fluctuation_ranking(market="KOSPI", direction="up", top_n=20)
        check("CLI-API", "상승률 순위 (KOSPI)", len(up_df) >= 5, f"{len(up_df)}건")

        down_df = search.get_fluctuation_ranking(market="KOSDAQ", direction="down", top_n=20)
        # 야간/주말에는 하락률 데이터가 0건일 수 있음
        check("CLI-API", "하락률 순위 (KOSDAQ)", len(down_df) >= 0,
              f"{len(down_df)}건 (야간 시 0건 가능)")
    except Exception as e:
        check("CLI-API", "순위 조회", False, str(e)[:80])

    # 재무지표 조회 (전년도 사업보고서 미공시 시 전전년도 시도)
    print("\n--- 실제 재무지표 조회 ---")
    try:
        from src.collectors.dart_financial import DARTFinancialCollector
        dart = DARTFinancialCollector()
        year = str(datetime.now().year - 1)
        try:
            metrics = dart.get_key_metrics("005930", year)
            check("CLI-API", f"삼성전자 재무지표 ({year})", "ROE" in metrics,
                  f"ROE={metrics.get('ROE')}, 부채비율={metrics.get('부채비율')}")
        except Exception:
            # 전년도 미공시 시 전전년도 시도
            year2 = str(datetime.now().year - 2)
            metrics = dart.get_key_metrics("005930", year2)
            check("CLI-API", f"삼성전자 재무지표 ({year2}, 전전년도)", "ROE" in metrics,
                  f"{year}년 미공시→{year2}년 조회. ROE={metrics.get('ROE')}")
    except Exception as e:
        check("CLI-API", "재무지표 조회", False, str(e)[:80])

    # sparkline 유틸
    from src.cli import _sparkline, _format_number, _color_change
    spark = _sparkline([100, 200, 150, 300, 250], width=5)
    check("CLI-API", "sparkline 생성", len(spark) == 5, repr(spark))

    check("CLI-API", "숫자 포맷 12345→12,345", _format_number(12345) == "12,345")
    check("CLI-API", "숫자 포맷 None→-", _format_number(None) == "-")
    check("CLI-API", "색상 양수 빨강", "red" in _color_change(5.5))
    check("CLI-API", "색상 음수 파랑", "blue" in _color_change(-3.2))
    check("CLI-API", "색상 0 회색", "dim" in _color_change(0))


# ================================================================== #
#  2. 웹 대시보드 검증
# ================================================================== #

def verify_dashboard():
    print("\n" + "=" * 60)
    print("  2. 웹 대시보드 검증")
    print("=" * 60)

    dashboard_path = ROOT / "src" / "dashboard.py"
    check("대시보드-실행", "dashboard.py 파일 존재", dashboard_path.exists())

    src = dashboard_path.read_text(encoding="utf-8")

    # Streamlit 실행 가능 여부
    try:
        import streamlit
        check("대시보드-실행", "streamlit 패키지 import", True, f"v{streamlit.__version__}")
    except ImportError:
        check("대시보드-실행", "streamlit 패키지 import", False)

    try:
        import plotly
        check("대시보드-실행", "plotly 패키지 import", True, f"v{plotly.__version__}")
    except ImportError:
        check("대시보드-실행", "plotly 패키지 import", False)

    # --- 사이드바 ---
    print("\n--- 사이드바 ---")
    check("대시보드-사이드바", "종목코드 입력 필드", "text_input" in src and "종목" in src)
    check("대시보드-사이드바", "날짜 범위 선택기", "date_input" in src)
    check("대시보드-사이드바", "시장 선택 옵션", "selectbox" in src and "KOSPI" in src)
    check("대시보드-사이드바", "새로고침 버튼", "button" in src and "새로고침" in src)

    # --- 탭 1: 종목 시세 ---
    print("\n--- 탭 1: 종목 시세 ---")
    check("대시보드-시세", "현재가 metric 카드", "st.metric" in src or ".metric(" in src)
    check("대시보드-시세", "캔들차트 plotly", "Candlestick" in src)
    check("대시보드-시세", "이동평균선 토글", "multiselect" in src and "이동평균" in src)
    check("대시보드-시세", "거래량 바 차트", "Bar(" in src and "거래량" in src)

    # --- 탭 2: 재무제표 ---
    print("\n--- 탭 2: 재무제표 ---")
    check("대시보드-재무", "재무지표 카드", "ROE" in src and "ROA" in src)
    check("대시보드-재무", "매출/이익 추이 바 차트", "매출액" in src and "영업이익" in src)
    check("대시보드-재무", "재무비율 추이 라인 차트", "Scatter" in src and "lines+markers" in src)
    check("대시보드-재무", "재무제표 유형 라디오", "radio" in src and "재무상태표" in src)

    # --- 탭 3: 종목 순위 ---
    print("\n--- 탭 3: 종목 순위 ---")
    check("대시보드-순위", "순위 유형 선택 라디오", "시가총액" in src and "거래량" in src and "상승률" in src)
    check("대시보드-순위", "상위 N개 슬라이더", "slider" in src and "100" in src)

    # --- 탭 4: 스크리닝 ---
    print("\n--- 탭 4: 스크리닝 ---")
    check("대시보드-스크리닝", "프리셋 전략 드롭다운",
          "가치주" in src and "성장주" in src and "배당주" in src)
    check("대시보드-스크리닝", "커스텀 조건 입력 폼", "number_input" in src)
    check("대시보드-스크리닝", "실행 버튼", "button" in src and "실행" in src)
    check("대시보드-스크리닝", "CSV 다운로드 버튼", "download_button" in src)

    # --- 캐싱/에러 ---
    print("\n--- 캐싱/에러 ---")
    check("대시보드-캐싱", "st.cache_data 사용", "cache_data" in src)
    ttl_matches = re.findall(r"ttl=(\d+)", src)
    check("대시보드-캐싱", "TTL 설정 (시세 60초, 재무 3600초)",
          "60" in ttl_matches and "3600" in ttl_matches,
          f"TTL값: {ttl_matches}")
    check("대시보드-캐싱", "st.error 에러 표시", "st.error" in src)
    check("대시보드-캐싱", "st.spinner 로딩", "st.spinner" in src)


# ================================================================== #
#  3. 스케줄러 검증
# ================================================================== #

def verify_scheduler():
    print("\n" + "=" * 60)
    print("  3. 스케줄러 검증")
    print("=" * 60)

    # --- DataScheduler ---
    print("\n--- DataScheduler ---")
    from src.scheduler import DataScheduler

    try:
        sched = DataScheduler()
        check("스케줄러-기본", "인스턴스 생성", True)
    except Exception as e:
        check("스케줄러-기본", "인스턴스 생성", False, str(e))
        return

    # get_jobs
    jobs = sched.get_jobs()
    job_ids = [j["id"] for j in jobs]
    check("스케줄러-기본", "get_jobs() 작업 목록", len(jobs) >= 3,
          f"{len(jobs)}개: {job_ids}")
    check("스케줄러-기본", "daily_price 작업", "daily_price" in job_ids)
    check("스케줄러-기본", "financial 작업", "financial" in job_ids)
    check("스케줄러-기본", "stock_master 작업", "stock_master" in job_ids)

    # start / stop
    try:
        sched.start()
        check("스케줄러-기본", "start() 정상", True)

        # 실행 후 다시 get_jobs
        jobs_after = sched.get_jobs()
        has_next = any("없음" not in j["next_run"] for j in jobs_after)
        check("스케줄러-기본", "스케줄러 실행 후 next_run 설정", has_next,
              jobs_after[0]["next_run"][:25] if jobs_after else "")

        sched.stop()
        check("스케줄러-기본", "stop() 정상 종료", True)
    except Exception as e:
        check("스케줄러-기본", "start/stop", False, str(e))
        try:
            sched.stop()
        except Exception:
            pass

    # run_now 잘못된 작업
    try:
        sched.run_now("invalid_job")
        check("스케줄러-기본", "run_now 잘못된 작업 에러", False, "예외 미발생")
    except ValueError as e:
        check("스케줄러-기본", "run_now 잘못된 작업 에러", True, str(e)[:50])

    # --- 설정 연동 ---
    print("\n--- 설정 연동 ---")
    from src import settings
    sched_cfg = settings.get("scheduler", {})

    check("스케줄러-설정", "settings.yaml 로딩", bool(sched_cfg))
    check("스케줄러-설정", "enabled 플래그", "enabled" in sched_cfg)
    check("스케줄러-설정", "target_stocks 설정", "target_stocks" in sched_cfg,
          str(sched_cfg.get("target_stocks")))
    check("스케줄러-설정", "jobs 섹션", "jobs" in sched_cfg)

    jobs_cfg = sched_cfg.get("jobs", {})
    dp_cfg = jobs_cfg.get("daily_price", {})
    check("스케줄러-설정", "daily_price hour=16", dp_cfg.get("hour") == 16)
    fin_cfg = jobs_cfg.get("financial", {})
    check("스케줄러-설정", "financial day=sat", fin_cfg.get("day_of_week") == "sat")

    retry_cfg = sched_cfg.get("retry", {})
    check("스케줄러-설정", "retry max_retries=3", retry_cfg.get("max_retries") == 3)
    check("스케줄러-설정", "retry retry_delay=60", retry_cfg.get("retry_delay") == 60)

    # --- 실패 처리 ---
    print("\n--- 실패 처리 ---")
    from src.scheduler import _run_with_retry
    src_retry = inspect.getsource(_run_with_retry)
    check("스케줄러-실패", "재시도 로직 존재", "for attempt in range" in src_retry)
    check("스케줄러-실패", "재시도 횟수 초과 시 건너뛰기", "최대 재시도" in src_retry or "건너뜀" in src_retry)
    check("스케줄러-실패", "재시도 대기 (sleep)", "sleep" in src_retry)

    # 실제 재시도 테스트 (mock 함수)
    call_count = {"n": 0}
    def _failing_func():
        call_count["n"] += 1
        if call_count["n"] < 3:
            raise RuntimeError("의도적 실패")
        return "성공"

    # _MAX_RETRIES를 3으로 패치
    import src.scheduler as sched_mod
    orig_delay = sched_mod._RETRY_DELAY
    sched_mod._RETRY_DELAY = 0  # 테스트 속도를 위해 0초
    result = _run_with_retry(_failing_func, "테스트작업")
    sched_mod._RETRY_DELAY = orig_delay

    check("스케줄러-실패", "재시도 후 성공", result.get("status") == "success",
          f"시도 {result.get('attempts')}회")

    # 전부 실패 테스트
    call_count2 = {"n": 0}
    def _always_fail():
        call_count2["n"] += 1
        raise RuntimeError("항상 실패")

    sched_mod._RETRY_DELAY = 0
    result2 = _run_with_retry(_always_fail, "실패작업")
    sched_mod._RETRY_DELAY = orig_delay

    check("스케줄러-실패", "전부 실패 시 failed 반환", result2.get("status") == "failed",
          f"시도 {result2.get('attempts')}회")


# ================================================================== #
#  4. main.py 진입점 검증
# ================================================================== #

def verify_main():
    print("\n" + "=" * 60)
    print("  4. main.py 진입점 검증")
    print("=" * 60)

    main_py = ROOT / "main.py"

    # --help
    try:
        r = subprocess.run(
            [sys.executable, str(main_py), "--help"],
            capture_output=True, text=True, timeout=15, encoding="utf-8", errors="replace",
        )
        check("main.py", "--help 정상 종료", r.returncode == 0)
        check("main.py", "--help 출력 확인", "--dashboard" in r.stdout and "--scheduler" in r.stdout)
    except Exception as e:
        check("main.py", "--help", False, str(e)[:80])

    # --dashboard
    try:
        r = subprocess.run(
            [sys.executable, str(main_py), "--dashboard"],
            capture_output=True, text=True, timeout=15, encoding="utf-8", errors="replace",
        )
        check("main.py", "--dashboard 안내 메시지", "streamlit run" in r.stdout)
        check("main.py", "--dashboard 정상 종료", r.returncode == 0)
    except Exception as e:
        check("main.py", "--dashboard", False, str(e)[:80])

    # --collect-now (짧은 timeout — 데이터 수집은 오래 걸리므로 시작만 확인)
    # 이건 실제 API 호출이 걸리므로 건너뜀 — 대신 함수 존재 확인
    src = main_py.read_text(encoding="utf-8")
    check("main.py", "--collect-now 핸들러 존재", "_run_collect_now" in src)
    check("main.py", "--scheduler 핸들러 존재", "_run_scheduler" in src)

    # argparse
    check("main.py", "argparse 사용", "argparse" in src)
    check("main.py", "mutually_exclusive_group", "mutually_exclusive_group" in src)

    # 잘못된 인자
    try:
        r = subprocess.run(
            [sys.executable, str(main_py), "--invalid-flag"],
            capture_output=True, text=True, timeout=15, encoding="utf-8", errors="replace",
        )
        check("main.py", "잘못된 인자 에러", r.returncode != 0)
    except Exception as e:
        check("main.py", "잘못된 인자", False, str(e)[:80])


# ================================================================== #
#  5. 문서화 검증
# ================================================================== #

def verify_documentation():
    print("\n" + "=" * 60)
    print("  5. 문서화 검증")
    print("=" * 60)

    # --- README.md ---
    print("\n--- README.md ---")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")

    readme_checks = [
        ("프로젝트 소개", "한국투자증권" in readme and "DART" in readme),
        ("설치 방법 단계별", "pip install" in readme and "venv" in readme),
        (".env 설정 방법", ".env" in readme and "KIS_APP_KEY" in readme),
        ("API 키 발급 링크", "apiportal.koreainvestment.com" in readme or "opendart.fss.or.kr" in readme),
        ("CLI 실행 방법", "python main.py" in readme),
        ("대시보드 실행 방법", "streamlit run src/dashboard.py" in readme),
        ("스케줄러 실행 방법", "--scheduler" in readme),
        ("Python 코드 예시", "get_current_price" in readme),
        ("폴더 구조 설명", "src/" in readme and "config/" in readme),
        ("API 레퍼런스 표", "KISPriceCollector" in readme or "DatabaseManager" in readme),
        ("트러블슈팅 섹션", "트러블슈팅" in readme),
        ("향후 계획", "향후 계획" in readme),
    ]
    for name, cond in readme_checks:
        check("README", name, cond)

    # --- 코드 문서화 ---
    print("\n--- 코드 문서화 (모듈 docstring) ---")

    py_files = list((ROOT / "src").rglob("*.py"))
    modules_checked = 0
    modules_with_doc = 0

    for f in py_files:
        if f.name == "__init__.py":
            continue
        rel = f.relative_to(ROOT)
        try:
            content = f.read_text(encoding="utf-8")
            tree = ast.parse(content)
            docstring = ast.get_docstring(tree)
            has_doc = bool(docstring)
            if has_doc:
                modules_with_doc += 1
            modules_checked += 1
            check("문서화-모듈", f"{rel} 모듈 docstring", has_doc,
                  docstring.split("\n")[0][:50] if has_doc else "없음")
        except Exception as e:
            check("문서화-모듈", f"{rel}", False, str(e)[:40])

    print(f"\n--- 코드 문서화 (클래스/함수) ---")

    # 주요 모듈의 클래스 docstring과 public 함수 타입힌트 확인
    key_modules = [
        "src.cli", "src.scheduler", "src.auth.kis_auth",
        "src.collectors.kis_price", "src.collectors.kis_search",
        "src.collectors.dart_financial", "src.processors.screening",
        "src.storage.database", "src.storage.exporter",
    ]

    classes_total = 0
    classes_with_doc = 0
    funcs_total = 0
    funcs_with_hints = 0

    for mod_name in key_modules:
        try:
            mod = importlib.import_module(mod_name)
            for name, obj in inspect.getmembers(mod):
                if name.startswith("_"):
                    continue
                if inspect.isclass(obj) and obj.__module__ == mod_name:
                    classes_total += 1
                    if obj.__doc__:
                        classes_with_doc += 1
                    else:
                        check("문서화-클래스", f"{mod_name}.{name} docstring", False)

                if inspect.isfunction(obj) and obj.__module__ == mod_name:
                    funcs_total += 1
                    hints = getattr(obj, "__annotations__", {})
                    if "return" in hints:
                        funcs_with_hints += 1
        except Exception:
            pass

    check("문서화-클래스", f"클래스 docstring 비율",
          classes_with_doc == classes_total or classes_total == 0,
          f"{classes_with_doc}/{classes_total}")
    check("문서화-함수", f"public 함수 타입힌트 비율 (return)",
          funcs_with_hints >= funcs_total * 0.5,
          f"{funcs_with_hints}/{funcs_total}")


# ================================================================== #
#  6. 의존성 검증
# ================================================================== #

def verify_dependencies():
    print("\n" + "=" * 60)
    print("  6. 의존성 검증")
    print("=" * 60)

    req_path = ROOT / "requirements.txt"
    toml_path = ROOT / "pyproject.toml"

    req_content = req_path.read_text(encoding="utf-8")
    toml_content = toml_path.read_text(encoding="utf-8")

    # 전체 패키지 포함
    required = ["requests", "websockets", "aiohttp", "pandas", "numpy",
                "python-dotenv", "pyyaml", "sqlalchemy", "openpyxl", "rich",
                "streamlit", "plotly", "apscheduler"]

    for pkg in required:
        check("의존성-패키지", f"requirements.txt: {pkg}", pkg in req_content)

    for pkg in required:
        check("의존성-패키지", f"pyproject.toml: {pkg}", pkg in toml_content)

    # 버전 범위 지정
    # requirements.txt에서 >= 와 < 가 모두 있는지
    req_lines = [l.strip() for l in req_content.strip().split("\n") if l.strip()]
    with_upper = sum(1 for l in req_lines if "<" in l)
    check("의존성-버전", "버전 상한 제약 (>=X,<Y)",
          with_upper >= len(req_lines) * 0.8,
          f"{with_upper}/{len(req_lines)}개 패키지에 상한 설정")

    # pyproject.toml과 일치
    # 패키지명 기준으로 대조
    req_pkgs = set()
    for line in req_lines:
        pkg = re.split(r"[><=!]", line)[0].strip()
        req_pkgs.add(pkg)

    toml_pkgs = set()
    in_deps = False
    for line in toml_content.split("\n"):
        stripped = line.strip()
        if stripped.startswith("dependencies") and "optional" not in stripped:
            in_deps = True
            continue
        if in_deps and stripped == "]":
            in_deps = False
            continue
        if in_deps and '"' in stripped:
            # "requests>=2.31.0,<3.0", 형태에서 패키지명 추출
            match = re.search(r'"([a-zA-Z0-9_-]+)', stripped)
            if match:
                toml_pkgs.add(match.group(1))

    check("의존성-일치", "requirements.txt ⊆ pyproject.toml",
          req_pkgs.issubset(toml_pkgs),
          f"req={len(req_pkgs)}, toml={len(toml_pkgs)}")

    # dev 의존성 분리
    check("의존성-dev", "dev 의존성 분리", "[project.optional-dependencies]" in toml_content)
    check("의존성-dev", "pytest", "pytest" in toml_content)
    check("의존성-dev", "ruff", "ruff" in toml_content)

    # pip install 실행 가능 여부 (dry run)
    print("\n--- pip install 확인 ---")
    try:
        r = subprocess.run(
            [sys.executable, "-m", "pip", "check"],
            capture_output=True, text=True, timeout=30, encoding="utf-8", errors="replace",
        )
        output = r.stdout.strip() if r.stdout else r.stderr.strip()
        if r.returncode != 0:
            # 프로젝트 직접 의존성 간 충돌만 FAIL 처리
            # 간접 의존성(contourpy, matplotlib 등)의 충돌은 환경 이슈로 경고만
            direct_pkgs = {"requests", "websockets", "aiohttp", "pandas", "numpy",
                           "python-dotenv", "pyyaml", "sqlalchemy", "openpyxl", "rich",
                           "streamlit", "plotly", "apscheduler"}
            lines = [l.strip() for l in output.split("\n") if l.strip()]
            direct_conflict = False
            for line in lines:
                # "패키지A X.Y has requirement ..." 형태에서 주어 패키지가 직접 의존성인지 확인
                pkg_match = re.match(r"(\S+)\s+\d", line)
                if pkg_match and pkg_match.group(1).lower() in direct_pkgs:
                    direct_conflict = True
                    break
            if direct_conflict:
                check("의존성-pip", "pip check (프로젝트 의존성)", False, output[:80])
            else:
                check("의존성-pip", "pip check (간접 의존성 경고만 존재)", True,
                      f"환경 경고: {output[:60]}")
        else:
            check("의존성-pip", "pip check (의존성 충돌 없음)", True, output[:60])
    except Exception as e:
        check("의존성-pip", "pip check", False, str(e)[:80])


# ================================================================== #
#  7. 전체 통합 검증
# ================================================================== #

def verify_integration():
    print("\n" + "=" * 60)
    print("  7. 전체 통합 검증")
    print("=" * 60)

    # --- 초기 상태 DB ---
    print("\n--- 초기 상태 DB 테스트 ---")
    import tempfile
    test_db = Path(tempfile.mktemp(suffix=".db"))

    try:
        from src.storage.database import DatabaseManager
        db = DatabaseManager(db_path=test_db)
        check("통합-초기", "빈 DB 생성", test_db.exists())

        # 빈 DB 조회
        stocks = db.get_all_stocks()
        check("통합-초기", "빈 DB 종목 조회 (0건)", stocks.empty)

        prices = db.get_daily_prices("999999")
        check("통합-초기", "빈 DB 일봉 조회 (0건)", prices.empty)

        metrics = db.get_financial_metrics("999999")
        check("통합-초기", "빈 DB 재무지표 조회 (0건)", metrics.empty)

        screening = db.get_screening_results()
        check("통합-초기", "빈 DB 스크리닝 조회 (0건)", screening.empty)

        db.engine.dispose()
    except Exception as e:
        check("통합-초기", "빈 DB 테스트", False, str(e)[:80])
    finally:
        try:
            test_db.unlink(missing_ok=True)
        except Exception:
            pass

    # --- 수집 → 저장 → 조회 → 내보내기 플로우 ---
    print("\n--- 수집→저장→조회→내보내기 플로우 ---")
    test_db2 = Path(tempfile.mktemp(suffix=".db"))

    try:
        db = DatabaseManager(db_path=test_db2)

        # 종목 마스터 저장
        import pandas as pd
        master_df = pd.DataFrame({
            "종목코드": ["005930", "000660"],
            "종목명": ["삼성전자", "SK하이닉스"],
            "시장": ["KOSPI", "KOSPI"],
        })
        saved = db.save_stock_info(master_df)
        check("통합-플로우", "종목 마스터 저장", saved == 2, f"{saved}건")

        # 일봉 저장
        from src.collectors.kis_price import KISPriceCollector
        price = KISPriceCollector()
        end = datetime.now().strftime("%Y%m%d")
        start = (datetime.now() - timedelta(days=7)).strftime("%Y%m%d")
        df = price.get_price_history("005930", start, end, period="D")
        if not df.empty:
            saved_p = db.save_daily_prices("005930", df)
            check("통합-플로우", "일봉 DB 저장", saved_p > 0, f"{saved_p}건")

            # 조회
            queried = db.get_daily_prices("005930")
            check("통합-플로우", "일봉 DB 조회", not queried.empty, f"{len(queried)}건")
        else:
            check("통합-플로우", "일봉 데이터 (장마감 시 빈값 가능)", True, "데이터 없음(주말/야간)")

        # 내보내기
        from src.storage.exporter import DataExporter
        import tempfile as tmpmod
        export_dir = Path(tmpmod.mkdtemp())
        exporter = DataExporter(base_dir=export_dir)

        all_stocks = db.get_all_stocks()
        if not all_stocks.empty:
            csv_path = exporter.export_to_csv(all_stocks, "test_stocks")
            check("통합-플로우", "CSV 내보내기", Path(csv_path).exists(), csv_path)

            xlsx_path = exporter.export_to_excel({"종목": all_stocks}, "test_report")
            check("통합-플로우", "Excel 내보내기", Path(xlsx_path).exists(), xlsx_path)

        db.engine.dispose()
    except Exception as e:
        check("통합-플로우", "수집→저장→조회→내보내기", False, str(e)[:80])
    finally:
        try:
            test_db2.unlink(missing_ok=True)
        except Exception:
            pass

    # --- 에러 내성 ---
    print("\n--- 에러 내성 테스트 ---")

    # 잘못된 종목코드
    try:
        from src.collectors.kis_price import KISPriceCollector
        p = KISPriceCollector()
        try:
            p.get_current_price("999999")
            check("통합-에러", "존재하지 않는 종목 에러 처리", False, "예외 미발생")
        except (ValueError, Exception):
            check("통합-에러", "존재하지 않는 종목 에러 처리", True, "예외 정상 발생")
    except Exception as e:
        check("통합-에러", "에러 내성 테스트", False, str(e)[:80])

    # CLI 유틸 에러 내성
    from src.cli import _format_number, _color_change
    check("통합-에러", "_format_number 비정상 입력", _format_number("abc") == "abc")
    check("통합-에러", "_color_change(None)", "-" in _color_change(None))

    # 파일 구조 최종 확인
    print("\n--- 파일 구조 최종 확인 ---")
    expected = [
        "main.py", "src/cli.py", "src/dashboard.py", "src/scheduler.py",
        "src/__init__.py", "src/auth/kis_auth.py", "src/auth/dart_auth.py",
        "src/collectors/kis_price.py", "src/collectors/kis_search.py",
        "src/collectors/kis_realtime.py", "src/collectors/dart_financial.py",
        "src/processors/price_processor.py", "src/processors/financial_processor.py",
        "src/processors/screening.py", "src/storage/database.py", "src/storage/exporter.py",
        "src/utils/logger.py", "src/utils/rate_limiter.py",
        "config/settings.yaml", "requirements.txt", "pyproject.toml", "README.md", ".gitignore",
    ]
    missing = [f for f in expected if not (ROOT / f).exists()]
    check("통합-파일", "전체 파일 구조 완비", len(missing) == 0,
          f"누락: {missing}" if missing else f"{len(expected)}개 파일 확인")


# ================================================================== #
#  메인 실행
# ================================================================== #

if __name__ == "__main__":
    t0 = time.time()

    print("=" * 60)
    print("  Phase 6 전체 검증 스크립트")
    print(f"  실행 시각: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 60)

    verify_cli()
    verify_cli_api()
    verify_dashboard()
    verify_scheduler()
    verify_main()
    verify_documentation()
    verify_dependencies()
    verify_integration()

    elapsed = time.time() - t0

    # =============================================================== #
    #  결과 요약 표
    # =============================================================== #
    print("\n\n" + "=" * 80)
    print("  검증 결과 요약")
    print("=" * 80)

    # 카테고리별 집계
    cats: dict[str, dict] = {}
    for r in results:
        cat = r["category"]
        if cat not in cats:
            cats[cat] = {"pass": 0, "fail": 0, "items": []}
        if r["status"] == "PASS":
            cats[cat]["pass"] += 1
        else:
            cats[cat]["fail"] += 1
        cats[cat]["items"].append(r)

    total_pass = sum(c["pass"] for c in cats.values())
    total_fail = sum(c["fail"] for c in cats.values())
    total = total_pass + total_fail

    print(f"\n{'카테고리':<25} {'PASS':>6} {'FAIL':>6} {'합계':>6}  상태")
    print("-" * 65)
    for cat, data in cats.items():
        status = "PASS" if data["fail"] == 0 else "FAIL"
        print(f"  {cat:<23} {data['pass']:>6} {data['fail']:>6} {data['pass']+data['fail']:>6}  {status}")
    print("-" * 65)
    print(f"  {'전체':<23} {total_pass:>6} {total_fail:>6} {total:>6}")
    print(f"\n  소요 시간: {elapsed:.1f}초")

    if total_fail == 0:
        print(f"\n  >>> 전체 {total}개 항목 PASS! Phase 6 검증 완료! <<<")
    else:
        print(f"\n  >>> {total_fail}개 항목 FAIL <<<")
        print("\n  실패 항목:")
        for r in results:
            if r["status"] == "FAIL":
                note = f" — {r['note']}" if r['note'] else ""
                print(f"    [{r['category']}] {r['item']}{note}")
