"""KIS WebSocket 실시간 시세 수신 모듈.

실시간 체결가(H0STCNT0) 및 호가(H0STASP0) 데이터를 WebSocket으로 수신하고,
PriceMonitor로 스냅샷/알림 기능을 제공한다.
"""

from __future__ import annotations

import asyncio
import json
import os
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Callable

import pandas as pd
import requests
import websockets

from src import CONFIG_DIR, settings
from src.auth.kis_auth import KISAuth
from src.utils.logger import get_logger

logger = get_logger(__name__)

_kis_cfg = settings.get("kis", {})
_ws_cfg = _kis_cfg.get("websocket", {})

# approval_key 캐시 파일
_APPROVAL_CACHE_PATH = CONFIG_DIR / "approval_key_cache.json"

# 체결 데이터 필드 (H0STCNT0 — ^(캐럿) 구분, 총 46개 필드)
_TRADE_FIELDS = [
    "유가증권단축종목코드", "주식체결시간", "주식현재가", "전일대비부호",
    "전일대비", "전일대비율", "가중평균주식가격", "주식시가", "주식최고가",
    "주식최저가", "매도호가1", "매수호가1", "체결거래량", "누적거래량",
    "누적거래대금", "매도체결건수", "매수체결건수", "순매수체결건수",
    "체결강도", "총매도수량", "총매수수량", "체결구분", "매수비율",
    "전일거래량대비등락율", "시가시간", "시가대비구분", "시가대비",
    "최고가시간", "고가대비구분", "고가대비", "최저가시간", "저가대비구분",
    "저가대비", "영업일자", "신장운영구분코드", "거래정지여부",
    "매도호가잔량", "매수호가잔량", "총매도호가잔량", "총매수호가잔량",
    "거래량회전율", "전일동시간누적거래량", "전일동시간누적거래량비율",
    "시간구분코드", "임의종료구분코드", "정적VI발동기준가",
]

# 호가 데이터 필드 (H0STASP0 — ^(캐럿) 구분, 총 59개 필드)
_ORDERBOOK_FIELDS = [
    "유가증권단축종목코드", "영업시간", "시간구분코드",
    "매도호가01", "매도호가02", "매도호가03", "매도호가04", "매도호가05",
    "매도호가06", "매도호가07", "매도호가08", "매도호가09", "매도호가10",
    "매수호가01", "매수호가02", "매수호가03", "매수호가04", "매수호가05",
    "매수호가06", "매수호가07", "매수호가08", "매수호가09", "매수호가10",
    "매도호가잔량01", "매도호가잔량02", "매도호가잔량03", "매도호가잔량04",
    "매도호가잔량05", "매도호가잔량06", "매도호가잔량07", "매도호가잔량08",
    "매도호가잔량09", "매도호가잔량10",
    "매수호가잔량01", "매수호가잔량02", "매수호가잔량03", "매수호가잔량04",
    "매수호가잔량05", "매수호가잔량06", "매수호가잔량07", "매수호가잔량08",
    "매수호가잔량09", "매수호가잔량10",
    "총매도호가잔량", "총매수호가잔량",
    "시간외총매도호가잔량", "시간외총매수호가잔량",
    "예상체결가", "예상체결량", "예상거래량대비율",
    "매도호가잔량증감01", "매도호가잔량증감02", "매도호가잔량증감03",
    "매도호가잔량증감04", "매도호가잔량증감05",
    "매수호가잔량증감01", "매수호가잔량증감02", "매수호가잔량증감03",
    "매수호가잔량증감04", "매수호가잔량증감05",
]


def _safe_num(value: str) -> int | float | None:
    """문자열 숫자를 적절한 타입으로 변환한다."""
    if not value or value == "":
        return None
    try:
        return float(value) if "." in value else int(value)
    except (ValueError, TypeError):
        return None


# ================================================================== #
#  WebSocket 접속 키 (approval_key) 관리
# ================================================================== #

def _load_approval_cache() -> dict | None:
    """캐시된 approval_key를 로드한다."""
    if not _APPROVAL_CACHE_PATH.exists():
        return None
    try:
        data = json.loads(_APPROVAL_CACHE_PATH.read_text(encoding="utf-8"))
        expires_at = data.get("expires_at", "")
        if expires_at and datetime.fromisoformat(expires_at) > datetime.now():
            return data
    except (json.JSONDecodeError, ValueError):
        pass
    return None


def _save_approval_cache(key: str, expires_at: str) -> None:
    """approval_key를 캐시 파일에 저장한다."""
    try:
        _APPROVAL_CACHE_PATH.write_text(
            json.dumps({"approval_key": key, "expires_at": expires_at},
                       ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except OSError:
        pass


def get_approval_key(auth: KISAuth) -> str:
    """WebSocket 접속 키(approval_key)를 발급받는다.

    캐시된 키가 유효하면 재사용하고, 만료됐으면 새로 발급한다.

    Note:
        approval_key는 모의투자/실전투자 모두 **실전 서버** URL에서 발급받는다.

    Args:
        auth: KISAuth 인스턴스.

    Returns:
        approval_key 문자열.
    """
    cached = _load_approval_cache()
    if cached:
        logger.info("캐시된 approval_key 사용")
        return cached["approval_key"]

    # approval_key는 항상 실전 서버에서 발급
    real_base = _kis_cfg.get("real", {}).get("base_url",
                                             "https://openapi.koreainvestment.com:9443")
    endpoint = auth.endpoints.get("approval_key", "/oauth2/Approval")
    url = f"{real_base}{endpoint}"
    payload = {
        "grant_type": "client_credentials",
        "appkey": auth.app_key,
        "appsecret": auth.app_secret,
    }
    logger.info("WebSocket approval_key 발급 요청: %s", url)
    try:
        resp = requests.post(url, json=payload, timeout=10)
        resp.raise_for_status()
        data = resp.json()
    except requests.RequestException as e:
        logger.error("approval_key 발급 실패: %s", e)
        raise

    key = data.get("approval_key", "")
    if not key:
        raise ValueError(f"approval_key 발급 응답 오류: {data}")

    expires_at = (datetime.now() + timedelta(hours=24)).isoformat()
    _save_approval_cache(key, expires_at)
    logger.info("approval_key 발급 완료")
    return key


# ================================================================== #
#  체결/호가 데이터 파싱
# ================================================================== #

def parse_trade_data(raw: str) -> dict:
    """파이프(|) 구분 체결 데이터를 딕셔너리로 파싱한다.

    KIS WebSocket 메시지 형식:
        ``암호화여부|tr_id|데이터건수|필드1^필드2^...``
    """
    parts = raw.split("|")
    # parts[3] 이후가 실제 데이터
    data_part = parts[3] if len(parts) >= 4 else raw

    fields = data_part.split("^")
    result: dict[str, str] = {}
    for i, name in enumerate(_TRADE_FIELDS):
        result[name] = fields[i] if i < len(fields) else ""

    return {
        "종목코드": result.get("유가증권단축종목코드", ""),
        "체결시간": result.get("주식체결시간", ""),
        "현재가": _safe_num(result.get("주식현재가", "")),
        "전일대비부호": result.get("전일대비부호", ""),
        "전일대비": _safe_num(result.get("전일대비", "")),
        "등락률": _safe_num(result.get("전일대비율", "")),
        "체결량": _safe_num(result.get("체결거래량", "")),
        "누적거래량": _safe_num(result.get("누적거래량", "")),
        "누적거래대금": _safe_num(result.get("누적거래대금", "")),
        "시가": _safe_num(result.get("주식시가", "")),
        "고가": _safe_num(result.get("주식최고가", "")),
        "저가": _safe_num(result.get("주식최저가", "")),
        "체결강도": _safe_num(result.get("체결강도", "")),
        "수신시각": datetime.now().isoformat(),
    }


def parse_orderbook_data(raw: str) -> dict:
    """파이프(|) 구분 호가 데이터를 딕셔너리로 파싱한다."""
    parts = raw.split("|")
    data_part = parts[3] if len(parts) >= 4 else raw

    fields = data_part.split("^")
    result: dict[str, str] = {}
    for i, name in enumerate(_ORDERBOOK_FIELDS):
        result[name] = fields[i] if i < len(fields) else ""

    asks: list[dict] = []
    bids: list[dict] = []
    for i in range(1, 11):
        idx = f"{i:02d}"
        asks.append({
            "단계": i,
            "호가": _safe_num(result.get(f"매도호가{idx}", "")),
            "잔량": _safe_num(result.get(f"매도호가잔량{idx}", "")),
        })
        bids.append({
            "단계": i,
            "호가": _safe_num(result.get(f"매수호가{idx}", "")),
            "잔량": _safe_num(result.get(f"매수호가잔량{idx}", "")),
        })

    return {
        "종목코드": result.get("유가증권단축종목코드", ""),
        "시간": result.get("영업시간", ""),
        "매도호가": asks,
        "매수호가": bids,
        "매도총잔량": _safe_num(result.get("총매도호가잔량", "")),
        "매수총잔량": _safe_num(result.get("총매수호가잔량", "")),
        "수신시각": datetime.now().isoformat(),
    }


# ================================================================== #
#  RealtimeClient — 비동기 WebSocket 클라이언트
# ================================================================== #

class RealtimeClient:
    """KIS WebSocket 실시간 시세 클라이언트.

    async 기반으로 실시간 체결/호가 데이터를 수신한다.

    Args:
        auth: KISAuth 인스턴스. None이면 새로 생성.
    """

    def __init__(self, auth: KISAuth | None = None) -> None:
        self.auth = auth or KISAuth()
        self._approval_key: str = ""
        self._ws: Any = None
        self._connected = False
        self._running = False

        # 구독 관리: {("종목코드", "price"|"orderbook"): True}
        self._subscriptions: dict[tuple[str, str], bool] = {}
        self._max_subs = _ws_cfg.get("max_subscriptions", 40)

        # 수신 데이터 버퍼
        _buf_size = _ws_cfg.get("buffer_size", 1000)
        self._trade_buffer: dict[str, deque] = {}
        self._orderbook_buffer: dict[str, deque] = {}
        self._buffer_size = _buf_size

        # 콜백 함수
        self._price_callbacks: list[Callable[[dict], None]] = []
        self._orderbook_callbacks: list[Callable[[dict], None]] = []

        # 재접속 설정
        self._max_retries = _ws_cfg.get("reconnect_max_retries", 5)
        self._base_delay = _ws_cfg.get("reconnect_base_delay", 1.0)

        # WebSocket URL
        is_paper = self.auth.is_paper
        if is_paper:
            self._ws_url = _ws_cfg.get("paper_url", "ws://ops.koreainvestment.com:31000")
        else:
            self._ws_url = _ws_cfg.get("real_url", "ws://ops.koreainvestment.com:21000")

        self._tr_price = _ws_cfg.get("tr_price", "H0STCNT0")
        self._tr_orderbook = _ws_cfg.get("tr_orderbook", "H0STASP0")

    @property
    def is_connected(self) -> bool:
        """WebSocket 연결 상태."""
        return self._connected

    def get_subscriptions(self) -> list[dict[str, str]]:
        """구독 중인 종목/유형 리스트를 반환한다."""
        return [
            {"종목코드": code, "유형": dtype}
            for (code, dtype) in self._subscriptions
        ]

    def on_price_update(self, callback: Callable[[dict], None]) -> None:
        """체결 데이터 수신 콜백을 등록한다."""
        self._price_callbacks.append(callback)

    def on_orderbook_update(self, callback: Callable[[dict], None]) -> None:
        """호가 데이터 수신 콜백을 등록한다."""
        self._orderbook_callbacks.append(callback)

    def get_recent_trades(self, stock_code: str, count: int = 100) -> list[dict]:
        """최근 체결 데이터를 조회한다.

        Args:
            stock_code: 종목코드.
            count: 조회 건수.

        Returns:
            최근 체결 리스트 (최신 순).
        """
        buf = self._trade_buffer.get(stock_code, deque())
        items = list(buf)[-count:]
        return list(reversed(items))

    def get_recent_orderbook(self, stock_code: str) -> dict | None:
        """최근 호가 데이터를 조회한다."""
        buf = self._orderbook_buffer.get(stock_code, deque())
        return buf[-1] if buf else None

    # ------------------------------------------------------------------ #
    #  WebSocket 접속/구독
    # ------------------------------------------------------------------ #

    def _build_subscribe_msg(
        self, stock_code: str, tr_id: str, tr_type: str = "1",
    ) -> str:
        """구독/해제 요청 JSON 메시지를 생성한다.

        Args:
            stock_code: 종목코드.
            tr_id: 거래 ID (H0STCNT0 또는 H0STASP0).
            tr_type: ``"1"`` 구독, ``"2"`` 해제.
        """
        msg = {
            "header": {
                "approval_key": self._approval_key,
                "custtype": "P",
                "tr_type": tr_type,
                "content-type": "utf-8",
            },
            "body": {
                "input": {
                    "tr_id": tr_id,
                    "tr_key": stock_code,
                },
            },
        }
        return json.dumps(msg)

    async def _ensure_connected(self) -> None:
        """WebSocket 연결이 없으면 새로 생성한다."""
        if self._ws and self._connected:
            return

        if not self._approval_key:
            self._approval_key = get_approval_key(self.auth)

        url = self._ws_url
        logger.info("WebSocket 연결 시도: %s", url)

        self._ws = await websockets.connect(url, ping_interval=30, ping_timeout=10)
        self._connected = True
        logger.info("WebSocket 연결 성공")

    async def subscribe(self, stock_code: str, data_type: str = "price") -> None:
        """종목을 구독한다.

        Args:
            stock_code: 종목코드 6자리.
            data_type: ``"price"`` (체결) 또는 ``"orderbook"`` (호가).

        Raises:
            ValueError: 최대 구독 수 초과 시.
        """
        key = (stock_code, data_type)
        if key in self._subscriptions:
            logger.warning("이미 구독 중: %s %s", stock_code, data_type)
            return

        current_count = len(self._subscriptions)
        if current_count >= self._max_subs:
            raise ValueError(
                f"최대 구독 종목 수({self._max_subs})를 초과했습니다. "
                f"현재 {current_count}개 구독 중."
            )

        await self._ensure_connected()

        tr_id = self._tr_price if data_type == "price" else self._tr_orderbook
        msg = self._build_subscribe_msg(stock_code, tr_id, tr_type="1")
        await self._ws.send(msg)
        self._subscriptions[key] = True

        if data_type == "price" and stock_code not in self._trade_buffer:
            self._trade_buffer[stock_code] = deque(maxlen=self._buffer_size)
        elif data_type == "orderbook" and stock_code not in self._orderbook_buffer:
            self._orderbook_buffer[stock_code] = deque(maxlen=self._buffer_size)

        logger.info("구독 시작: %s (%s)", stock_code, data_type)

    async def unsubscribe(self, stock_code: str, data_type: str = "price") -> None:
        """종목 구독을 해제한다."""
        key = (stock_code, data_type)
        if key not in self._subscriptions:
            return

        if self._ws and self._connected:
            tr_id = self._tr_price if data_type == "price" else self._tr_orderbook
            msg = self._build_subscribe_msg(stock_code, tr_id, tr_type="2")
            try:
                await self._ws.send(msg)
            except Exception:
                pass

        del self._subscriptions[key]
        logger.info("구독 해제: %s (%s)", stock_code, data_type)

    async def _handle_message(self, raw: str) -> None:
        """수신 메시지를 처리한다."""
        # JSON 응답 (구독 확인, 에러, PINGPONG 등)
        if raw.startswith("{"):
            try:
                data = json.loads(raw)
                header = data.get("header", {})
                tr_id = header.get("tr_id", "")
                msg_cd = data.get("body", {}).get("msg_cd", "")
                msg = data.get("body", {}).get("msg1", "")
                if tr_id:
                    logger.debug("WebSocket 응답: tr_id=%s, msg_cd=%s, msg=%s",
                                 tr_id, msg_cd, msg)
                # PINGPONG 처리
                if tr_id == "PINGPONG":
                    await self._ws.send(raw)
                    logger.debug("PINGPONG 응답 전송")
            except json.JSONDecodeError:
                logger.warning("WebSocket JSON 파싱 실패: %s", raw[:100])
            return

        # 파이프(|) 구분 실시간 데이터
        parts = raw.split("|")
        if len(parts) < 4:
            return

        encrypted = parts[0]  # 0=평문, 1=암호화
        tr_id = parts[1]

        if encrypted == "1":
            logger.debug("암호화된 데이터 수신 (tr_id=%s) — 평문 모드만 지원", tr_id)
            return

        if tr_id == self._tr_price:
            trade = parse_trade_data(raw)
            code = trade.get("종목코드", "")
            if code and code in self._trade_buffer:
                self._trade_buffer[code].append(trade)
            for cb in self._price_callbacks:
                try:
                    cb(trade)
                except Exception as e:
                    logger.error("체결 콜백 에러: %s", e)

        elif tr_id == self._tr_orderbook:
            ob = parse_orderbook_data(raw)
            code = ob.get("종목코드", "")
            if code and code in self._orderbook_buffer:
                self._orderbook_buffer[code].append(ob)
            for cb in self._orderbook_callbacks:
                try:
                    cb(ob)
                except Exception as e:
                    logger.error("호가 콜백 에러: %s", e)

    async def run(self, duration: float | None = None) -> None:
        """메시지 수신 루프를 실행한다.

        Args:
            duration: 수신 시간 (초). None이면 무한 루프.
        """
        self._running = True
        retry_count = 0

        while self._running:
            try:
                await self._ensure_connected()
                start = asyncio.get_event_loop().time()

                async for message in self._ws:
                    await self._handle_message(message)
                    retry_count = 0

                    if duration is not None:
                        elapsed = asyncio.get_event_loop().time() - start
                        if elapsed >= duration:
                            self._running = False
                            break

            except websockets.ConnectionClosed as e:
                self._connected = False
                logger.warning("WebSocket 연결 끊김: %s", e)

                if not self._running:
                    break

                retry_count += 1
                if retry_count > self._max_retries:
                    logger.error("최대 재접속 횟수(%d) 초과", self._max_retries)
                    break

                delay = self._base_delay * (2 ** (retry_count - 1))
                logger.info("재접속 시도 %d/%d (%.1f초 후)",
                            retry_count, self._max_retries, delay)
                await asyncio.sleep(delay)

                # 기존 구독 재등록
                subs_copy = list(self._subscriptions.keys())
                self._subscriptions.clear()
                try:
                    await self._ensure_connected()
                    for code, dtype in subs_copy:
                        await self.subscribe(code, dtype)
                except Exception as e:
                    logger.error("재접속 후 구독 복원 실패: %s", e)

            except asyncio.CancelledError:
                break
            except Exception as e:
                if not self._running:
                    break
                logger.error("WebSocket 수신 에러: %s", e)
                await asyncio.sleep(1)

    async def stop(self) -> None:
        """수신 루프를 중지하고 연결을 종료한다."""
        self._running = False
        if self._ws:
            try:
                await self._ws.close()
            except Exception:
                pass
        self._connected = False
        self._subscriptions.clear()
        logger.info("WebSocket 연결 종료")


# ================================================================== #
#  PriceAlert — 알림 조건
# ================================================================== #

@dataclass
class PriceAlert:
    """실시간 가격 알림 조건.

    Args:
        stock_code: 종목코드.
        condition_type: 조건 유형.
            ``"price_above"``, ``"price_below"``,
            ``"change_rate_above"``, ``"volume_above"``.
        threshold: 임계값.
        callback: 조건 충족 시 호출할 함수. None이면 로거 출력만.
    """

    stock_code: str
    condition_type: str
    threshold: float
    callback: Callable[[dict, "PriceAlert"], None] | None = None
    triggered: bool = field(default=False, repr=False)

    def check(self, trade: dict) -> bool:
        """체결 데이터가 조건을 충족하는지 확인한다."""
        if self.triggered:
            return False
        if trade.get("종목코드") != self.stock_code:
            return False

        if self.condition_type == "price_above":
            price = trade.get("현재가")
            return price is not None and price >= self.threshold
        elif self.condition_type == "price_below":
            price = trade.get("현재가")
            return price is not None and price <= self.threshold
        elif self.condition_type == "change_rate_above":
            rate = trade.get("등락률")
            return rate is not None and abs(rate) >= self.threshold
        elif self.condition_type == "volume_above":
            vol = trade.get("누적거래량")
            return vol is not None and vol >= self.threshold
        return False


# ================================================================== #
#  PriceMonitor — 실시간 모니터링
# ================================================================== #

class PriceMonitor:
    """실시간 가격 모니터링 + 알림.

    RealtimeClient를 내부적으로 사용하여 종목별 스냅샷과 알림을 관리한다.

    Args:
        auth: KISAuth 인스턴스.
    """

    def __init__(self, auth: KISAuth | None = None) -> None:
        self.client = RealtimeClient(auth=auth)
        self._snapshots: dict[str, dict] = {}
        self._alerts: list[PriceAlert] = []
        self._alert_log: list[dict] = []

        # 내부 콜백 등록
        self.client.on_price_update(self._on_trade)

    def _on_trade(self, trade: dict) -> None:
        """체결 수신 시 스냅샷 갱신 + 알림 체크."""
        code = trade.get("종목코드", "")
        if not code:
            return

        self._snapshots[code] = {
            "종목코드": code,
            "현재가": trade.get("현재가"),
            "전일대비": trade.get("전일대비"),
            "등락률": trade.get("등락률"),
            "누적거래량": trade.get("누적거래량"),
            "체결시간": trade.get("체결시간"),
            "시가": trade.get("시가"),
            "고가": trade.get("고가"),
            "저가": trade.get("저가"),
            "갱신시각": datetime.now().isoformat(),
        }

        for alert in self._alerts:
            if alert.check(trade):
                alert.triggered = True
                log_entry = {
                    "종목코드": code,
                    "조건": alert.condition_type,
                    "임계값": alert.threshold,
                    "현재가": trade.get("현재가"),
                    "시각": datetime.now().isoformat(),
                }
                self._alert_log.append(log_entry)
                logger.warning(
                    "*** 알림 발생 *** %s %s (임계값=%.2f, 현재가=%s)",
                    code, alert.condition_type, alert.threshold,
                    trade.get("현재가"),
                )
                if alert.callback:
                    try:
                        alert.callback(trade, alert)
                    except Exception as e:
                        logger.error("알림 콜백 에러: %s", e)

    def add_alert(self, alert: PriceAlert) -> None:
        """알림 조건을 등록한다."""
        self._alerts.append(alert)
        logger.info("알림 등록: %s %s >= %.2f",
                     alert.stock_code, alert.condition_type, alert.threshold)

    def remove_alert(self, stock_code: str, condition_type: str) -> None:
        """알림 조건을 해제한다."""
        self._alerts = [
            a for a in self._alerts
            if not (a.stock_code == stock_code and a.condition_type == condition_type)
        ]
        logger.info("알림 해제: %s %s", stock_code, condition_type)

    def get_alert_log(self) -> list[dict]:
        """발생한 알림 이력을 반환한다."""
        return list(self._alert_log)

    def get_snapshot(self, stock_code: str) -> dict:
        """종목의 최신 스냅샷을 반환한다."""
        return self._snapshots.get(stock_code, {})

    def get_all_snapshots(self) -> pd.DataFrame:
        """전체 스냅샷을 DataFrame으로 반환한다."""
        if not self._snapshots:
            return pd.DataFrame()
        return pd.DataFrame(list(self._snapshots.values()))

    async def start(
        self,
        stock_codes: list[str],
        duration: float | None = None,
        data_type: str = "price",
    ) -> None:
        """모니터링을 시작한다.

        Args:
            stock_codes: 구독할 종목코드 리스트.
            duration: 모니터링 시간 (초). None이면 무한.
            data_type: ``"price"`` 또는 ``"orderbook"``.
        """
        for code in stock_codes:
            await self.client.subscribe(code, data_type)

        await self.client.run(duration=duration)

    async def stop(self) -> None:
        """모니터링을 중지한다."""
        await self.client.stop()
