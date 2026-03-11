"""로깅 유틸리티 모듈.

Python logging 모듈을 기반으로 콘솔(rich 포맷)과 파일 로그를 동시에 출력한다.
로그 파일은 data/logs/ 아래에 날짜별로 생성된다.
"""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

from rich.logging import RichHandler

from src import PROJECT_ROOT, settings

# 설정에서 로그 관련 값 읽기
_log_cfg = settings.get("logging", {})
_LOG_LEVEL = getattr(logging, _log_cfg.get("level", "INFO").upper(), logging.INFO)
_LOG_DIR = PROJECT_ROOT / _log_cfg.get("log_dir", "data/logs")

# 로그 디렉토리 자동 생성
_LOG_DIR.mkdir(parents=True, exist_ok=True)

# 오늘 날짜 기반 로그 파일 경로
_LOG_FILE = _LOG_DIR / f"{datetime.now():%Y-%m-%d}.log"

# 파일 핸들러 (모든 로거가 공유)
_file_handler = logging.FileHandler(_LOG_FILE, encoding="utf-8")
_file_handler.setLevel(_LOG_LEVEL)
_file_handler.setFormatter(
    logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
)

# Rich 콘솔 핸들러
_console_handler = RichHandler(
    level=_LOG_LEVEL,
    rich_tracebacks=True,
    tracebacks_show_locals=True,
    show_time=True,
    show_path=False,
)


def get_logger(name: str) -> logging.Logger:
    """모듈별 로거를 생성하여 반환한다.

    Args:
        name: 로거 이름. 일반적으로 ``__name__`` 을 전달한다.

    Returns:
        설정이 완료된 ``logging.Logger`` 인스턴스.

    Example:
        >>> from src.utils.logger import get_logger
        >>> logger = get_logger(__name__)
        >>> logger.info("데이터 수집을 시작합니다.")
    """
    logger = logging.getLogger(name)
    logger.setLevel(_LOG_LEVEL)

    # 핸들러 중복 등록 방지
    if not logger.handlers:
        logger.addHandler(_file_handler)
        logger.addHandler(_console_handler)

    # 상위 로거로 전파하지 않음
    logger.propagate = False
    return logger
