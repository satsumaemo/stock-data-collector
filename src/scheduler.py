"""APScheduler 기반 자동 데이터 수집 스케줄러.

영업일 일봉 시세, 주간 재무제표, 일간 종목 마스터 갱신을
자동으로 실행한다.
"""

from __future__ import annotations

import signal
import time
from datetime import datetime
from typing import Callable

from apscheduler.events import EVENT_JOB_ERROR, EVENT_JOB_EXECUTED, JobExecutionEvent
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from src import settings
from src.utils.logger import get_logger

logger = get_logger(__name__)

_SCHED_CFG = settings.get("scheduler", {})
_RETRY_CFG = _SCHED_CFG.get("retry", {})
_MAX_RETRIES = _RETRY_CFG.get("max_retries", 3)
_RETRY_DELAY = _RETRY_CFG.get("retry_delay", 60)


def _is_weekday() -> bool:
    """오늘이 영업일(월~금)인지 확인한다."""
    return datetime.now().weekday() < 5


def _get_target_stock_codes() -> list[str]:
    """설정에서 수집 대상 종목코드 리스트를 반환한다."""
    target = _SCHED_CFG.get("target_stocks", "top_50_market_cap")

    if isinstance(target, list):
        return target

    if isinstance(target, str) and "top" in target and "market_cap" in target:
        top_n = _SCHED_CFG.get("top_n", 50)
        market = _SCHED_CFG.get("market", "ALL")
        try:
            from src.collectors.kis_search import KISSearchCollector
            search = KISSearchCollector()
            df = search.get_market_cap_ranking(market=market, top_n=top_n)
            codes = df["종목코드"].tolist() if not df.empty else []
            logger.info("시가총액 상위 %d종목 조회: %d건", top_n, len(codes))
            return codes
        except Exception as e:
            logger.error("대상 종목 조회 실패: %s", e)
            return []

    return []


def _run_with_retry(func: Callable, job_name: str) -> dict:
    """함수를 최대 N회 재시도하며 실행한다.

    Returns:
        실행 결과 통계 딕셔너리.
    """
    for attempt in range(1, _MAX_RETRIES + 1):
        try:
            result = func()
            logger.info("[%s] 성공 (시도 %d/%d)", job_name, attempt, _MAX_RETRIES)
            return {"status": "success", "attempts": attempt, "result": result}
        except Exception as e:
            logger.error("[%s] 실패 (시도 %d/%d): %s", job_name, attempt, _MAX_RETRIES, e)
            if attempt < _MAX_RETRIES:
                logger.info("[%s] %d초 후 재시도...", job_name, _RETRY_DELAY)
                time.sleep(_RETRY_DELAY)

    logger.error("[%s] 최대 재시도 횟수 초과. 다음 스케줄까지 건너뜀.", job_name)
    return {"status": "failed", "attempts": _MAX_RETRIES}


# ================================================================== #
#  수집 작업 함수
# ================================================================== #

def job_collect_daily_prices() -> dict:
    """일봉 시세를 수집하여 DB에 저장한다."""
    if not _is_weekday():
        logger.info("[일봉수집] 주말 — 건너뜀")
        return {"status": "skipped", "reason": "weekend"}

    def _collect():
        from src.collectors.kis_price import KISPriceCollector
        from src.storage.database import DatabaseManager

        codes = _get_target_stock_codes()
        if not codes:
            return {"collected": 0, "errors": 0}

        price = KISPriceCollector()
        db = DatabaseManager()
        today = datetime.now().strftime("%Y%m%d")
        start = datetime.now().strftime("%Y%m%d")  # 당일 1일만

        collected, errors = 0, 0
        for code in codes:
            try:
                df = price.get_price_history(code, start, today, period="D")
                if not df.empty:
                    db.save_daily_prices(code, df)
                    collected += 1
            except Exception as e:
                logger.warning("일봉 수집 실패 (%s): %s", code, e)
                errors += 1

        logger.info("[일봉수집] 완료: %d/%d 성공, %d 에러", collected, len(codes), errors)
        return {"collected": collected, "total": len(codes), "errors": errors}

    return _run_with_retry(_collect, "일봉수집")


def job_collect_financials() -> dict:
    """재무제표를 수집하여 DB에 저장한다."""
    def _collect():
        from src.collectors.dart_financial import DARTFinancialCollector
        from src.storage.database import DatabaseManager

        codes = _get_target_stock_codes()
        if not codes:
            return {"collected": 0, "errors": 0}

        dart = DARTFinancialCollector()
        db = DatabaseManager()
        year = str(datetime.now().year - 1)

        collected, errors = 0, 0
        for code in codes:
            try:
                metrics = dart.get_key_metrics(code, year)
                db.save_financial_metrics(code, metrics)
                collected += 1
            except Exception as e:
                logger.warning("재무제표 수집 실패 (%s): %s", code, e)
                errors += 1

        logger.info("[재무제표] 완료: %d/%d 성공, %d 에러", collected, len(codes), errors)
        return {"collected": collected, "total": len(codes), "errors": errors}

    return _run_with_retry(_collect, "재무제표")


def job_update_stock_master() -> dict:
    """종목 마스터를 갱신한다."""
    def _collect():
        from src.collectors.kis_search import KISSearchCollector
        from src.storage.database import DatabaseManager

        market = _SCHED_CFG.get("market", "ALL")
        search = KISSearchCollector()
        db = DatabaseManager()

        df = search.get_stock_list(market=market)
        if df.empty:
            return {"saved": 0}

        saved = db.save_stock_info(df)
        logger.info("[종목마스터] 갱신 완료: %d건", saved)
        return {"saved": saved}

    return _run_with_retry(_collect, "종목마스터")


# ================================================================== #
#  DataScheduler 클래스
# ================================================================== #

class DataScheduler:
    """APScheduler 기반 자동 데이터 수집 스케줄러.

    Args:
        auto_start: True이면 인스턴스 생성 시 자동 시작하지 않는다.

    Example::

        scheduler = DataScheduler()
        scheduler.start()
        # ... (프로세스 유지)
        scheduler.stop()
    """

    def __init__(self) -> None:
        self._scheduler = BackgroundScheduler(timezone="Asia/Seoul")
        self._scheduler.add_listener(self._on_job_event, EVENT_JOB_EXECUTED | EVENT_JOB_ERROR)
        self._job_log: list[dict] = []
        self._register_jobs()

    def _register_jobs(self) -> None:
        """settings.yaml에 따라 작업을 등록한다."""
        jobs_cfg = _SCHED_CFG.get("jobs", {})

        # 일봉 시세: 매 영업일 지정 시각
        dp_cfg = jobs_cfg.get("daily_price", {})
        if dp_cfg.get("enabled", True):
            self._scheduler.add_job(
                job_collect_daily_prices,
                trigger=CronTrigger(
                    day_of_week="mon-fri",
                    hour=dp_cfg.get("hour", 16),
                    minute=dp_cfg.get("minute", 0),
                ),
                id="daily_price",
                name="일봉 시세 수집",
                replace_existing=True,
            )

        # 재무제표: 매주 토요일
        fin_cfg = jobs_cfg.get("financial", {})
        if fin_cfg.get("enabled", True):
            self._scheduler.add_job(
                job_collect_financials,
                trigger=CronTrigger(
                    day_of_week=fin_cfg.get("day_of_week", "sat"),
                    hour=fin_cfg.get("hour", 10),
                    minute=fin_cfg.get("minute", 0),
                ),
                id="financial",
                name="재무제표 수집",
                replace_existing=True,
            )

        # 종목 마스터: 매일
        sm_cfg = jobs_cfg.get("stock_master", {})
        if sm_cfg.get("enabled", True):
            self._scheduler.add_job(
                job_update_stock_master,
                trigger=CronTrigger(
                    hour=sm_cfg.get("hour", 8),
                    minute=sm_cfg.get("minute", 0),
                ),
                id="stock_master",
                name="종목 마스터 갱신",
                replace_existing=True,
            )

    def _on_job_event(self, event: JobExecutionEvent) -> None:
        """작업 실행 결과를 로그에 기록한다."""
        entry = {
            "job_id": event.job_id,
            "scheduled_time": str(event.scheduled_run_time),
            "executed_at": datetime.now().isoformat(),
        }
        if event.exception:
            entry["status"] = "error"
            entry["error"] = str(event.exception)
            logger.error("스케줄 작업 에러 [%s]: %s", event.job_id, event.exception)
        else:
            entry["status"] = "success"
            entry["result"] = event.retval
        self._job_log.append(entry)

    def start(self) -> None:
        """스케줄러를 시작한다."""
        if self._scheduler.running:
            logger.warning("스케줄러가 이미 실행 중입니다.")
            return
        self._scheduler.start()
        logger.info("스케줄러 시작됨. 등록된 작업: %d개", len(self._scheduler.get_jobs()))
        for job in self._scheduler.get_jobs():
            nrt = getattr(job, "next_run_time", None)
            logger.info("  - [%s] %s → 다음 실행: %s", job.id, job.name, nrt)

    def stop(self) -> None:
        """스케줄러를 중지한다."""
        if self._scheduler.running:
            self._scheduler.shutdown(wait=False)
            logger.info("스케줄러 중지됨.")

    def get_jobs(self) -> list[dict]:
        """등록된 작업 목록을 반환한다.

        Returns:
            작업 정보 딕셔너리 리스트.
        """
        jobs = []
        for job in self._scheduler.get_jobs():
            jobs.append({
                "id": job.id,
                "name": job.name,
                "next_run": str(getattr(job, "next_run_time", None) or "없음"),
                "trigger": str(job.trigger),
            })
        return jobs

    def get_job_log(self) -> list[dict]:
        """작업 실행 로그를 반환한다."""
        return list(self._job_log)

    def run_now(self, job_name: str) -> dict:
        """특정 작업을 즉시 실행한다.

        Args:
            job_name: 작업 ID (``"daily_price"``, ``"financial"``, ``"stock_master"``).

        Returns:
            실행 결과.
        """
        job_map: dict[str, Callable] = {
            "daily_price": job_collect_daily_prices,
            "financial": job_collect_financials,
            "stock_master": job_update_stock_master,
        }

        func = job_map.get(job_name)
        if func is None:
            available = ", ".join(job_map.keys())
            raise ValueError(f"알 수 없는 작업: '{job_name}'. 사용 가능: {available}")

        logger.info("작업 즉시 실행: %s", job_name)
        start_time = time.time()
        result = func()
        elapsed = time.time() - start_time

        log_entry = {
            "job_id": job_name,
            "executed_at": datetime.now().isoformat(),
            "status": "manual",
            "result": result,
            "elapsed_sec": round(elapsed, 2),
        }
        self._job_log.append(log_entry)
        logger.info("작업 완료 [%s]: %.1f초", job_name, elapsed)
        return log_entry


def run_scheduler_main() -> None:
    """스케줄러를 메인 프로세스로 실행한다. Ctrl+C로 종료."""
    scheduler = DataScheduler()
    scheduler.start()

    # Graceful shutdown
    def _signal_handler(sig, frame):
        logger.info("종료 시그널 수신. 스케줄러를 중지합니다...")
        scheduler.stop()
        raise SystemExit(0)

    signal.signal(signal.SIGINT, _signal_handler)
    signal.signal(signal.SIGTERM, _signal_handler)

    print("\n스케줄러가 실행 중입니다. Ctrl+C로 종료합니다.")
    print("등록된 작업:")
    for job in scheduler.get_jobs():
        print(f"  [{job['id']}] {job['name']} → 다음 실행: {job['next_run']}")
    print()

    try:
        while True:
            time.sleep(1)
    except (KeyboardInterrupt, SystemExit):
        scheduler.stop()
        print("스케줄러가 종료되었습니다.")
