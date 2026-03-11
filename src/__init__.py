"""Stock Data Collector - 한국투자증권/DART API 기반 주식 데이터 수집 패키지."""

from __future__ import annotations

import sys
from pathlib import Path

import yaml
from dotenv import load_dotenv

# 프로젝트 루트 경로
PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = PROJECT_ROOT / "config"


def _load_env() -> None:
    """환경 변수(.env)를 로드한다.

    .env 파일이 없으면 안내 메시지를 출력하고 종료한다.
    """
    env_path = CONFIG_DIR / ".env"
    if not env_path.exists():
        example_path = CONFIG_DIR / ".env.example"
        print(
            "\n[오류] .env 파일을 찾을 수 없습니다.\n"
            f"  위치: {env_path}\n\n"
            "아래 단계를 따라 환경 변수를 설정해 주세요:\n"
            f"  1. {example_path} 파일을 복사하여 {env_path} 로 저장\n"
            "  2. 각 항목에 실제 API 키와 계좌 정보를 입력\n"
            "  3. 프로그램을 다시 실행\n"
        )
        sys.exit(1)
    load_dotenv(env_path)


def load_settings() -> dict:
    """settings.yaml 설정을 로드하여 딕셔너리로 반환한다."""
    settings_path = CONFIG_DIR / "settings.yaml"
    with open(settings_path, encoding="utf-8") as f:
        return yaml.safe_load(f)


_load_env()
settings = load_settings()
