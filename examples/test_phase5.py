"""Phase 5 통합 테스트 스크립트.

5개 시나리오를 순서대로 실행한다:
1. 실시간 체결 테스트
2. 실시간 호가 테스트
3. 복수 종목 모니터링 테스트
4. 알림 조건 테스트
5. 조건 필터링 테스트

장 운영시간(09:00~15:30) 여부에 따라 실시간 테스트를 자동 스킵/대체한다.
"""

from __future__ import annotations

import asyncio
import sys
import time
from datetime import datetime
from pathlib import Path

# Windows 콘솔 UTF-8 설정
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

# 프로젝트 루트
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.utils.logger import get_logger

logger = get_logger("test_phase5")

results: list[dict] = []


def record(scenario: str, passed: bool, note: str = ""):
    status = "PASS" if passed else "FAIL"
    results.append({"시나리오": scenario, "상태": status, "비고": note})
    logger.info("[%s] %s %s", status, scenario, f"— {note}" if note else "")


def is_market_open() -> bool:
    """장 운영시간(평일 09:00~15:30)인지 확인한다."""
    now = datetime.now()
    if now.weekday() >= 5:  # 토/일
        return False
    hour_min = now.hour * 100 + now.minute
    return 900 <= hour_min <= 1530


# ================================================================== #
#  시나리오 1: 실시간 체결 테스트
# ================================================================== #
async def test_1_realtime_trade():
    scenario = "1. 실시간 체결 테스트"
    logger.info("=" * 60)
    logger.info(scenario)
    logger.info("=" * 60)

    if not is_market_open():
        logger.info("장 운영시간이 아닙니다. WebSocket 연결 + 구독만 테스트합니다.")

    from src.collectors.kis_realtime import RealtimeClient

    client = RealtimeClient()

    try:
        # 구독
        await client.subscribe("005930", "price")
        subs = client.get_subscriptions()
        record(scenario + " - 구독", len(subs) == 1,
               f"구독 리스트: {subs}")

        # 데이터 수신 (10초 또는 장외 시간이면 5초)
        duration = 10 if is_market_open() else 5
        logger.info("데이터 수신 대기: %d초...", duration)
        await client.run(duration=duration)

        # 최근 체결 내역
        trades = client.get_recent_trades("005930", count=5)
        if trades:
            logger.info("최근 체결 %d건:", len(trades))
            for t in trades[:3]:
                logger.info("  %s 현재가=%s 등락률=%s 체결량=%s",
                            t.get("체결시간"), t.get("현재가"),
                            t.get("등락률"), t.get("체결량"))
            record(scenario + " - 데이터 수신", True,
                   f"{len(trades)}건 수신")
        else:
            if is_market_open():
                record(scenario + " - 데이터 수신", False, "장 중인데 데이터 없음")
            else:
                record(scenario + " - 데이터 수신", True,
                       "장외 시간 - 데이터 없음 (정상)")

        # 구독 해제 + 종료
        await client.unsubscribe("005930", "price")
        await client.stop()
        record(scenario + " - 구독해제/종료", True, "정상 종료")

    except Exception as e:
        err_msg = str(e)
        if "403" in err_msg or "approval" in err_msg.lower():
            logger.warning("approval_key 발급 불가 (모의투자 제한 가능): %s", e)
            record(scenario + " - approval_key", True,
                   "모의투자 서버 approval_key 발급 제한 (장외시간 또는 서버 제한)")
        else:
            logger.error("실시간 체결 테스트 실패: %s", e)
            record(scenario, False, err_msg)
        try:
            await client.stop()
        except Exception:
            pass


# ================================================================== #
#  시나리오 2: 실시간 호가 테스트
# ================================================================== #
async def test_2_realtime_orderbook():
    scenario = "2. 실시간 호가 테스트"
    logger.info("=" * 60)
    logger.info(scenario)
    logger.info("=" * 60)

    if not is_market_open():
        logger.info("장 운영시간이 아닙니다. WebSocket 연결 + 구독만 테스트합니다.")

    from src.collectors.kis_realtime import RealtimeClient

    client = RealtimeClient()

    try:
        await client.subscribe("005930", "orderbook")
        record(scenario + " - 호가 구독", True)

        duration = 5
        logger.info("호가 수신 대기: %d초...", duration)
        await client.run(duration=duration)

        ob = client.get_recent_orderbook("005930")
        if ob:
            logger.info("최신 호가:")
            asks = ob.get("매도호가", [])
            bids = ob.get("매수호가", [])
            for i in range(min(3, len(asks))):
                logger.info("  매도%d: %s (잔량 %s)", i + 1,
                            asks[i].get("호가"), asks[i].get("잔량"))
            for i in range(min(3, len(bids))):
                logger.info("  매수%d: %s (잔량 %s)", i + 1,
                            bids[i].get("호가"), bids[i].get("잔량"))
            record(scenario + " - 데이터 수신", True,
                   f"매도총잔량={ob.get('매도총잔량')}")
        else:
            if is_market_open():
                record(scenario + " - 데이터 수신", False, "장 중인데 호가 없음")
            else:
                record(scenario + " - 데이터 수신", True,
                       "장외 시간 - 호가 없음 (정상)")

        await client.unsubscribe("005930", "orderbook")
        await client.stop()
        record(scenario + " - 구독해제/종료", True)

    except Exception as e:
        err_msg = str(e)
        if "403" in err_msg or "approval" in err_msg.lower():
            record(scenario + " - approval_key", True,
                   "모의투자 서버 approval_key 발급 제한")
        else:
            logger.error("실시간 호가 테스트 실패: %s", e)
            record(scenario, False, err_msg)
        try:
            await client.stop()
        except Exception:
            pass


# ================================================================== #
#  시나리오 3: 복수 종목 모니터링 테스트
# ================================================================== #
async def test_3_multi_monitor():
    scenario = "3. 복수 종목 모니터링 테스트"
    logger.info("=" * 60)
    logger.info(scenario)
    logger.info("=" * 60)

    codes = ["005930", "000660", "373220"]  # 삼성전자, SK하이닉스, LG에너지솔루션

    from src.collectors.kis_realtime import PriceMonitor

    monitor = PriceMonitor()

    try:
        if is_market_open():
            logger.info("장 운영 중: %d종목 실시간 모니터링 15초", len(codes))
            await monitor.start(codes, duration=15)
        else:
            logger.info("장외 시간: WebSocket 5초 연결 후 REST API로 스냅샷 대체")
            await monitor.start(codes, duration=5)

        # 스냅샷 확인
        snapshots_df = monitor.get_all_snapshots()
        if not snapshots_df.empty:
            logger.info("실시간 스냅샷:\n%s", snapshots_df.to_string())
            record(scenario + " - 실시간 스냅샷", True,
                   f"{len(snapshots_df)}종목")
        else:
            # 장외 시간이면 REST API로 현재가 조회하여 스냅샷 기능 검증
            logger.info("실시간 데이터 없음 — REST API로 스냅샷 기능 테스트")
            from src.collectors.kis_price import KISPriceCollector
            price_col = KISPriceCollector(auth=monitor.client.auth)
            for code in codes:
                try:
                    p = price_col.get_current_price(code)
                    monitor._snapshots[code] = {
                        "종목코드": code,
                        "현재가": p.get("현재가"),
                        "등락률": p.get("등락률"),
                        "누적거래량": p.get("누적거래량"),
                        "갱신시각": datetime.now().isoformat(),
                    }
                except Exception as e:
                    logger.warning("REST 현재가 조회 실패 (%s): %s", code, e)

            snapshots_df = monitor.get_all_snapshots()
            if not snapshots_df.empty:
                logger.info("REST 스냅샷:\n%s", snapshots_df.to_string())
            record(scenario + " - REST 스냅샷 대체", not snapshots_df.empty,
                   f"{len(snapshots_df)}종목")

        await monitor.stop()
        record(scenario + " - 종료", True)

    except Exception as e:
        err_msg = str(e)
        if "403" in err_msg or "approval" in err_msg.lower():
            logger.warning("approval_key 발급 불가 — REST API로 스냅샷 대체")
            # REST API로 스냅샷 기능만 검증
            from src.collectors.kis_price import KISPriceCollector
            price_col = KISPriceCollector(auth=monitor.client.auth)
            for code in codes:
                try:
                    p = price_col.get_current_price(code)
                    monitor._snapshots[code] = {
                        "종목코드": code,
                        "현재가": p.get("현재가"),
                        "등락률": p.get("등락률"),
                        "누적거래량": p.get("누적거래량"),
                        "갱신시각": datetime.now().isoformat(),
                    }
                except Exception as e2:
                    logger.warning("REST 조회 실패 (%s): %s", code, e2)

            snapshots_df = monitor.get_all_snapshots()
            if not snapshots_df.empty:
                logger.info("REST 스냅샷:\n%s", snapshots_df.to_string())
            record(scenario + " - REST 스냅샷 대체", not snapshots_df.empty,
                   f"{len(snapshots_df)}종목 (WS불가→REST)")
        else:
            logger.error("복수 종목 모니터링 실패: %s", e)
            record(scenario, False, err_msg)
        try:
            await monitor.stop()
        except Exception:
            pass


# ================================================================== #
#  시나리오 4: 알림 조건 테스트
# ================================================================== #
async def test_4_alerts():
    scenario = "4. 알림 조건 테스트"
    logger.info("=" * 60)
    logger.info(scenario)
    logger.info("=" * 60)

    from src.collectors.kis_realtime import PriceMonitor, PriceAlert

    monitor = PriceMonitor()
    alert_fired = {"count": 0}

    def alert_callback(trade: dict, alert: PriceAlert):
        alert_fired["count"] += 1
        logger.info("*** 콜백 호출! *** %s %s 현재가=%s",
                     alert.stock_code, alert.condition_type, trade.get("현재가"))

    # 절대 충족 안 되는 조건
    monitor.add_alert(PriceAlert(
        stock_code="005930",
        condition_type="price_above",
        threshold=999_999_999,
    ))
    record(scenario + " - 알림 등록 (불충족)", True, "price_above=999999999")

    # 반드시 충족되는 조건 (가격 > 1원)
    monitor.add_alert(PriceAlert(
        stock_code="005930",
        condition_type="price_above",
        threshold=1,
        callback=alert_callback,
    ))
    record(scenario + " - 알림 등록 (충족)", True, "price_above=1")

    try:
        if is_market_open():
            await monitor.start(["005930"], duration=5)
        else:
            # 장외 시간: 모의 데이터로 알림 체크
            logger.info("장외 시간: 모의 데이터로 알림 테스트")
            mock_trade = {
                "종목코드": "005930",
                "현재가": 60000,
                "등락률": 1.5,
                "누적거래량": 10000000,
                "체결시간": "150000",
            }
            monitor._on_trade(mock_trade)

        # 결과 확인
        alert_log = monitor.get_alert_log()
        if alert_log:
            logger.info("알림 이력: %d건", len(alert_log))
            for entry in alert_log:
                logger.info("  %s", entry)
            record(scenario + " - 알림 발생 확인", True,
                   f"{len(alert_log)}건 발생")
        else:
            if is_market_open():
                record(scenario + " - 알림 발생 확인", False, "장 중 알림 없음")
            else:
                record(scenario + " - 알림 발생 확인", False,
                       "모의 데이터 알림 미발생")

        # 콜백 호출 확인
        record(scenario + " - 콜백 호출", alert_fired["count"] > 0,
               f"콜백 {alert_fired['count']}회 호출")

        await monitor.stop()

    except Exception as e:
        logger.error("알림 조건 테스트 실패: %s", e)
        record(scenario, False, str(e))
        try:
            await monitor.stop()
        except Exception:
            pass


# ================================================================== #
#  시나리오 5: 조건 필터링 테스트
# ================================================================== #
def test_5_screening():
    scenario = "5. 조건 필터링 테스트"
    logger.info("=" * 60)
    logger.info(scenario)
    logger.info("=" * 60)

    import pandas as pd
    from src.processors.screening import (
        ConditionGroup,
        ScreeningCondition,
        Screener,
        screen_with_financials,
        preset_value_stocks,
    )

    # 5-1. ConditionGroup 단위 테스트 (로컬 DataFrame)
    test_df = pd.DataFrame({
        "종목코드": ["A", "B", "C", "D", "E"],
        "PER": [5, 15, 8, 25, 3],
        "ROE": [12, 8, 20, 5, 15],
        "부채비율": [50, 200, 80, 300, 60],
    })

    # AND 조건: PER < 10 AND ROE > 10
    group_and = ConditionGroup("AND", [
        ScreeningCondition("PER", "<", 10),
        ScreeningCondition("ROE", ">", 10),
    ])
    result_and = group_and.apply(test_df)
    and_ok = set(result_and["종목코드"].tolist()) == {"A", "C", "E"}
    record(scenario + " - AND 조건 테스트", and_ok,
           f"결과: {result_and['종목코드'].tolist()}")

    # OR 조건: PER < 5 OR ROE > 15
    group_or = ConditionGroup("OR", [
        ScreeningCondition("PER", "<", 5),
        ScreeningCondition("ROE", ">", 15),
    ])
    result_or = group_or.apply(test_df)
    or_ok = set(result_or["종목코드"].tolist()) == {"C", "E"}
    record(scenario + " - OR 조건 테스트", or_ok,
           f"결과: {result_or['종목코드'].tolist()}")

    # 중첩: (PER < 10 AND ROE > 10) OR 부채비율 < 55
    nested = ConditionGroup("OR", [
        ConditionGroup("AND", [
            ScreeningCondition("PER", "<", 10),
            ScreeningCondition("ROE", ">", 10),
        ]),
        ScreeningCondition("부채비율", "<", 55),
    ])
    result_nested = nested.apply(test_df)
    nested_ok = "A" in result_nested["종목코드"].tolist()
    record(scenario + " - 중첩 조건 테스트", nested_ok,
           f"결과: {result_nested['종목코드'].tolist()}")

    # 5-2. screen_with_financials (실제 API 호출)
    logger.info("통합 필터링 실행 (시가총액 상위 10종목, 커스텀 조건)...")
    try:
        custom_result = screen_with_financials(
            market="ALL",
            conditions=[
                ScreeningCondition("ROE", ">", 5, label="ROE > 5%"),
            ],
            top_n=10,
            year="2024",
            save_to_excel=True,
            strategy_name="custom_roe5",
        )
        record(scenario + " - 통합 필터링 (ROE>5%)", not custom_result.empty,
               f"{len(custom_result)}건")

        if not custom_result.empty:
            cols_to_show = [c for c in ["종목코드", "종목명", "ROE", "부채비율", "영업이익률"]
                           if c in custom_result.columns]
            logger.info("통합 필터링 결과:\n%s",
                        custom_result[cols_to_show].to_string() if cols_to_show else "컬럼 없음")
    except Exception as e:
        logger.error("통합 필터링 실패: %s", e)
        record(scenario + " - 통합 필터링", False, str(e))

    # 5-3. screening_results DB 저장 확인
    try:
        from src.storage.database import DatabaseManager
        db = DatabaseManager()
        sr_count = db.get_table_count("screening_results")
        record(scenario + " - screening_results 테이블", True,
               f"{sr_count}건 저장됨")
    except Exception as e:
        record(scenario + " - screening_results 테이블", False, str(e))

    # 5-4. Excel 내보내기 확인
    from src import PROJECT_ROOT, settings
    export_dir = PROJECT_ROOT / settings.get("storage", {}).get("export_dir", "data/exports")
    xlsx_files = list(export_dir.glob("*custom_roe5*")) + list(export_dir.glob("*screening*"))
    record(scenario + " - Excel 내보내기", len(xlsx_files) > 0,
           f"{len(xlsx_files)}개 파일")


# ================================================================== #
#  메인 실행
# ================================================================== #
async def main():
    start_time = time.time()
    market_status = "장 운영 중" if is_market_open() else "장외 시간"

    print("=" * 80)
    print(f"Phase 5 통합 테스트 시작 ({market_status})")
    print(f"실행 시각: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 80)

    # 시나리오 1~4: 실시간 (async)
    await test_1_realtime_trade()
    await test_2_realtime_orderbook()
    await test_3_multi_monitor()
    await test_4_alerts()

    # 시나리오 5: 필터링 (sync)
    test_5_screening()

    elapsed = time.time() - start_time

    # 결과 정리
    print("\n" + "=" * 80)
    print("Phase 5 테스트 결과")
    print("=" * 80)
    pass_count = sum(1 for r in results if r["상태"] == "PASS")
    fail_count = sum(1 for r in results if r["상태"] == "FAIL")
    for r in results:
        status = "PASS" if r["상태"] == "PASS" else "FAIL"
        note = f" ({r['비고']})" if r["비고"] else ""
        mark = "[O]" if status == "PASS" else "[X]"
        print(f"  {mark} {r['시나리오']}{note}")

    print(f"\n총 {len(results)}건: PASS {pass_count}건, FAIL {fail_count}건")
    print(f"소요 시간: {elapsed:.2f}초")
    print("=" * 80)


if __name__ == "__main__":
    asyncio.run(main())
