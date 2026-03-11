"""Phase 6 통합 테스트 스크립트.

CLI, 대시보드, 스케줄러, main.py 진입점, README, 의존성 등을 검증한다.
"""

from __future__ import annotations

import importlib
import os
import subprocess
import sys

# Windows 한글 출력 지원
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# 프로젝트 루트를 sys.path에 추가
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


PASS = "PASS"
FAIL = "FAIL"
results: list[tuple[str, str, str]] = []


def check(category: str, name: str, condition: bool, detail: str = "") -> None:
    """검증 결과를 기록한다."""
    status = PASS if condition else FAIL
    results.append((category, name, status))
    mark = "[OK]" if condition else "[FAIL]"
    msg = f"  {mark} {name}"
    if detail:
        msg += f" — {detail}"
    print(msg)


def test_imports():
    """1. 모듈 임포트 테스트."""
    print("\n=== 1. 모듈 임포트 테스트 ===")

    # CLI
    try:
        from src.cli import main_menu, menu_price, menu_financial, menu_ranking
        from src.cli import menu_screening, menu_realtime, menu_export, menu_collect, menu_settings
        check("임포트", "src.cli 주요 함수", True, "9개 메뉴 함수")
    except Exception as e:
        check("임포트", "src.cli", False, str(e))

    # Dashboard
    try:
        # dashboard는 streamlit을 import하므로 모듈 존재 확인만
        import importlib.util
        spec = importlib.util.find_spec("src.dashboard")
        # streamlit이 설치되어 있으면 import 시도
        try:
            import streamlit
            has_streamlit = True
        except ImportError:
            has_streamlit = False

        check("임포트", "src.dashboard 모듈 존재", spec is not None)
        check("임포트", "streamlit 패키지", has_streamlit,
              "설치됨" if has_streamlit else "미설치 (pip install streamlit)")
    except Exception as e:
        check("임포트", "src.dashboard", False, str(e))

    # Scheduler
    try:
        from src.scheduler import DataScheduler, job_collect_daily_prices
        from src.scheduler import job_collect_financials, job_update_stock_master
        check("임포트", "src.scheduler", True, "DataScheduler + 3개 작업 함수")
    except Exception as e:
        check("임포트", "src.scheduler", False, str(e))

    # main.py
    try:
        import main as main_module
        check("임포트", "main.py", hasattr(main_module, "main"))
    except Exception as e:
        check("임포트", "main.py", False, str(e))

    # plotly
    try:
        import plotly
        check("임포트", "plotly 패키지", True, f"v{plotly.__version__}")
    except ImportError:
        check("임포트", "plotly 패키지", False, "미설치 (pip install plotly)")

    # apscheduler
    try:
        import apscheduler
        check("임포트", "apscheduler 패키지", True, f"v{apscheduler.__version__}")
    except ImportError:
        check("임포트", "apscheduler 패키지", False, "미설치 (pip install apscheduler)")


def test_cli_structure():
    """2. CLI 구조 테스트."""
    print("\n=== 2. CLI 구조 테스트 ===")

    from src.cli import (
        _BANNER,
        _sparkline,
        _format_number,
        _color_change,
        _resolve_stock,
    )

    # 배너 (ASCII 아트이므로 "Collector" 키워드로 확인)
    check("CLI", "배너 문자열 존재", "Collector" in _BANNER)

    # 유틸 함수
    check("CLI", "_format_number(12345)", _format_number(12345) == "12,345")
    check("CLI", "_format_number(None)", _format_number(None) == "-")
    check("CLI", "_format_number(12.34)", _format_number(12.34) == "12.34")

    # 색상
    red = _color_change(5.5)
    blue = _color_change(-3.2)
    gray = _color_change(0)
    check("CLI", "_color_change(양수) 빨강", "red" in red)
    check("CLI", "_color_change(음수) 파랑", "blue" in blue)
    check("CLI", "_color_change(0) 회색", "dim" in gray)

    # 스파크라인
    spark = _sparkline([1, 3, 5, 7, 5, 3, 1], width=7)
    check("CLI", "sparkline 생성", len(spark) == 7, f"'{spark}'")

    # 메뉴 핸들러 존재
    from src.cli import main_menu
    import inspect
    src = inspect.getsource(main_menu)
    menus = ["종목 시세 조회", "재무제표 조회", "종목 검색/순위", "조건 필터링",
             "실시간 모니터링", "데이터 내보내기", "자동 수집 실행", "설정", "종료"]
    for menu in menus:
        check("CLI", f"메뉴 '{menu}' 존재", menu in src)


def test_scheduler():
    """3. 스케줄러 테스트."""
    print("\n=== 3. 스케줄러 테스트 ===")

    from src.scheduler import DataScheduler, _is_weekday, _get_target_stock_codes

    # _is_weekday
    from datetime import datetime
    is_wd = _is_weekday()
    day_name = datetime.now().strftime("%A")
    check("스케줄러", f"_is_weekday() ({day_name})", isinstance(is_wd, bool))

    # DataScheduler 생성
    try:
        scheduler = DataScheduler()
        check("스케줄러", "DataScheduler 인스턴스 생성", True)
    except Exception as e:
        check("스케줄러", "DataScheduler 인스턴스 생성", False, str(e))
        return

    # 작업 등록 확인
    jobs = scheduler.get_jobs()
    job_ids = [j["id"] for j in jobs]
    check("스케줄러", "daily_price 작업 등록", "daily_price" in job_ids)
    check("스케줄러", "financial 작업 등록", "financial" in job_ids)
    check("스케줄러", "stock_master 작업 등록", "stock_master" in job_ids)

    # start/stop
    try:
        scheduler.start()
        check("스케줄러", "start()", True)
        scheduler.stop()
        check("스케줄러", "stop()", True)
    except Exception as e:
        check("스케줄러", "start/stop", False, str(e))

    # run_now 에러 처리
    try:
        scheduler.run_now("nonexistent_job")
        check("스케줄러", "run_now 잘못된 작업 에러", False, "예외 미발생")
    except ValueError:
        check("스케줄러", "run_now 잘못된 작업 에러", True)

    # 작업 로그
    log = scheduler.get_job_log()
    check("스케줄러", "get_job_log() 반환", isinstance(log, list))


def test_main_py():
    """4. main.py 테스트."""
    print("\n=== 4. main.py 인자 파싱 테스트 ===")

    # --help 실행 (서브프로세스)
    try:
        result = subprocess.run(
            [sys.executable, os.path.join(ROOT, "main.py"), "--help"],
            capture_output=True, text=True, timeout=10, encoding="utf-8", errors="replace",
        )
        output = result.stdout
        check("main.py", "--help 실행", result.returncode == 0)
        check("main.py", "--dashboard 옵션 존재", "--dashboard" in output)
        check("main.py", "--scheduler 옵션 존재", "--scheduler" in output)
        check("main.py", "--collect-now 옵션 존재", "--collect-now" in output)
    except Exception as e:
        check("main.py", "--help 실행", False, str(e))

    # --dashboard 실행
    try:
        result = subprocess.run(
            [sys.executable, os.path.join(ROOT, "main.py"), "--dashboard"],
            capture_output=True, text=True, timeout=10, encoding="utf-8", errors="replace",
        )
        check("main.py", "--dashboard 안내 메시지",
              "streamlit run" in result.stdout, "streamlit run 안내 포함")
    except Exception as e:
        check("main.py", "--dashboard 안내 메시지", False, str(e))


def test_settings():
    """5. settings.yaml 스케줄러 설정 테스트."""
    print("\n=== 5. settings.yaml 스케줄러 설정 테스트 ===")

    from src import settings

    sched = settings.get("scheduler", {})
    check("설정", "scheduler 섹션 존재", bool(sched))
    check("설정", "scheduler.enabled 존재", "enabled" in sched)
    check("설정", "scheduler.target_stocks", "target_stocks" in sched)
    check("설정", "scheduler.top_n", "top_n" in sched)
    check("설정", "scheduler.market", "market" in sched)

    jobs = sched.get("jobs", {})
    check("설정", "jobs.daily_price", "daily_price" in jobs)
    check("설정", "jobs.financial", "financial" in jobs)
    check("설정", "jobs.stock_master", "stock_master" in jobs)

    dp = jobs.get("daily_price", {})
    check("설정", "daily_price.hour=16", dp.get("hour") == 16)

    fin = jobs.get("financial", {})
    check("설정", "financial.day_of_week=sat", fin.get("day_of_week") == "sat")

    retry = sched.get("retry", {})
    check("설정", "retry.max_retries=3", retry.get("max_retries") == 3)


def test_dependencies():
    """6. 의존성 파일 테스트."""
    print("\n=== 6. 의존성 파일 테스트 ===")

    # requirements.txt
    req_path = os.path.join(ROOT, "requirements.txt")
    check("의존성", "requirements.txt 존재", os.path.exists(req_path))

    with open(req_path, encoding="utf-8") as f:
        req_content = f.read()

    required_pkgs = ["streamlit", "plotly", "apscheduler", "rich", "pandas",
                     "sqlalchemy", "requests", "openpyxl"]
    for pkg in required_pkgs:
        check("의존성", f"requirements.txt: {pkg}", pkg in req_content)

    # pyproject.toml
    toml_path = os.path.join(ROOT, "pyproject.toml")
    check("의존성", "pyproject.toml 존재", os.path.exists(toml_path))

    with open(toml_path, encoding="utf-8") as f:
        toml_content = f.read()

    for pkg in required_pkgs:
        check("의존성", f"pyproject.toml: {pkg}", pkg in toml_content)

    # 버전 범위 지정 확인
    check("의존성", "버전 상한 지정 (<)", toml_content.count("<") >= 5,
          f"{toml_content.count('<')}개 상한 제약")

    # dev 의존성
    check("의존성", "dev 의존성 분리", "[project.optional-dependencies]" in toml_content)
    check("의존성", "dev: pytest", "pytest" in toml_content)
    check("의존성", "dev: ruff", "ruff" in toml_content)


def test_readme():
    """7. README.md 검증."""
    print("\n=== 7. README.md 검증 ===")

    readme_path = os.path.join(ROOT, "README.md")
    check("README", "README.md 존재", os.path.exists(readme_path))

    with open(readme_path, encoding="utf-8") as f:
        content = f.read()

    sections = [
        "주요 기능", "요구 사항", "설치 방법", "환경 설정",
        "사용 방법", "CLI 모드", "웹 대시보드", "스케줄러",
        "폴더 구조", "API 레퍼런스", "트러블슈팅", "향후 계획",
    ]
    for section in sections:
        check("README", f"섹션: {section}", section in content)

    # 코드 예시
    check("README", "python main.py 예시", "python main.py" in content)
    check("README", "streamlit run 예시", "streamlit run" in content)
    check("README", "Python 코드 예시", "get_current_price" in content)


def test_docstrings():
    """8. 인라인 문서화 점검."""
    print("\n=== 8. 인라인 문서화 점검 ===")

    modules_to_check = [
        "src.cli",
        "src.scheduler",
        "src.auth.kis_auth",
        "src.auth.dart_auth",
        "src.collectors.kis_price",
        "src.collectors.kis_search",
        "src.collectors.dart_financial",
        "src.processors.price_processor",
        "src.processors.financial_processor",
        "src.processors.screening",
        "src.storage.database",
        "src.storage.exporter",
        "src.utils.logger",
        "src.utils.rate_limiter",
    ]

    for mod_name in modules_to_check:
        try:
            mod = importlib.import_module(mod_name)
            has_doc = bool(mod.__doc__)
            check("문서화", f"{mod_name} 모듈 docstring", has_doc,
                  mod.__doc__.split("\n")[0].strip() if has_doc else "없음")
        except Exception as e:
            check("문서화", f"{mod_name} 임포트", False, str(e))


def test_file_structure():
    """9. 파일 구조 확인."""
    print("\n=== 9. 파일 구조 확인 ===")

    expected_files = [
        "main.py",
        "src/cli.py",
        "src/dashboard.py",
        "src/scheduler.py",
        "src/__init__.py",
        "src/auth/kis_auth.py",
        "src/auth/dart_auth.py",
        "src/collectors/kis_price.py",
        "src/collectors/kis_search.py",
        "src/collectors/kis_realtime.py",
        "src/collectors/dart_financial.py",
        "src/processors/price_processor.py",
        "src/processors/financial_processor.py",
        "src/processors/screening.py",
        "src/storage/database.py",
        "src/storage/exporter.py",
        "src/utils/logger.py",
        "src/utils/rate_limiter.py",
        "config/settings.yaml",
        "requirements.txt",
        "pyproject.toml",
        "README.md",
        ".gitignore",
    ]

    for f in expected_files:
        path = os.path.join(ROOT, f)
        check("파일구조", f, os.path.exists(path))


# ================================================================== #
#  메인
# ================================================================== #

if __name__ == "__main__":
    print("=" * 60)
    print("  Phase 6 통합 테스트")
    print("=" * 60)

    test_imports()
    test_cli_structure()
    test_scheduler()
    test_main_py()
    test_settings()
    test_dependencies()
    test_readme()
    test_docstrings()
    test_file_structure()

    # 결과 요약
    print("\n" + "=" * 60)
    print("  결과 요약")
    print("=" * 60)

    total = len(results)
    passed = sum(1 for _, _, s in results if s == PASS)
    failed = sum(1 for _, _, s in results if s == FAIL)

    # 카테고리별 집계
    categories: dict[str, list] = {}
    for cat, name, status in results:
        categories.setdefault(cat, []).append(status)

    for cat, statuses in categories.items():
        p = sum(1 for s in statuses if s == PASS)
        f = sum(1 for s in statuses if s == FAIL)
        mark = "PASS" if f == 0 else "FAIL"
        print(f"  [{mark}] {cat}: {p}/{len(statuses)}")

    print(f"\n  총 {total}개 항목: {passed} PASS / {failed} FAIL")

    if failed == 0:
        print("\n  >>> Phase 6 통합 테스트 전체 통과! <<<")
    else:
        print(f"\n  >>> {failed}개 항목 실패 <<<")
        print("\n  실패 항목:")
        for cat, name, status in results:
            if status == FAIL:
                print(f"    [{cat}] {name}")
