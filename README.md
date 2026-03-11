# Stock Data Collector

한국투자증권(KIS) Open API와 DART Open API를 활용하여 주식 시세 및 재무 데이터를 수집·분석하는 Python 도구입니다.

## 주요 기능

- **주식 시세 수집**: 현재가, 일봉/주봉/월봉 차트, 호가 10단계 조회
- **재무제표 수집**: DART 전자공시 기반 재무상태표, 손익계산서, 현금흐름표, 주요 재무지표
- **종목 검색/순위**: 시가총액·거래량·등락률 순위, 업종별 조회
- **조건 필터링**: 커스텀 조건(AND/OR/중첩) 스크리닝, 프리셋 전략(가치주/성장주/배당주)
- **실시간 모니터링**: KIS WebSocket 체결/호가 실시간 수신, 가격 알림
- **데이터 저장**: SQLite DB, Excel/CSV 내보내기
- **CLI 인터페이스**: rich 기반 대화형 터미널 메뉴
- **웹 대시보드**: Streamlit 기반 차트·테이블·필터링 대시보드
- **자동 수집**: APScheduler 기반 스케줄러 (일봉/재무/종목마스터)

## 요구 사항

- Python 3.10 이상
- 한국투자증권 Open API 계정
- DART Open API 인증키

## 설치 방법

```bash
# 1. 저장소 클론
git clone <repository-url>
cd stock-data-collector

# 2. 가상 환경 생성 및 활성화
python -m venv .venv

# Windows
.venv\Scripts\activate
# macOS/Linux
source .venv/bin/activate

# 3. 의존성 설치
pip install -r requirements.txt

# 또는 개발 의존성 포함
pip install -e ".[dev]"
```

## 환경 설정

### 1. 환경 변수 파일 생성

```bash
cp config/.env.example config/.env
```

### 2. API 키 입력

`config/.env` 파일을 열어 실제 값을 입력합니다:

```env
KIS_APP_KEY=발급받은_앱키
KIS_APP_SECRET=발급받은_시크릿키
KIS_ACCOUNT_NO=12345678-01
KIS_IS_PAPER_TRADING=true
DART_API_KEY=발급받은_DART_API_키
```

### 3. 상세 설정

`config/settings.yaml`에서 API 엔드포인트, Rate Limit, 로그 레벨, 스케줄러 설정 등을 조정할 수 있습니다.

## 사용 방법

### CLI 모드 (대화형 터미널)

```bash
python main.py
```

```
  ____  _             _      ____        _
 / ___|| |_ ___   ___| | __ |  _ \  __ _| |_ __ _
 \___ \| __/ _ \ / __| |/ / | | | |/ _` | __/ _` |
  ___) | || (_) | (__|   <  | |_| | (_| | || (_| |
 |____/ \__\___/ \___|_|\_\ |____/ \__,_|\__\__,_|
              Collector v0.1.0

== 메인 메뉴 ==
  1. 종목 시세 조회
  2. 재무제표 조회
  3. 종목 검색/순위
  4. 조건 필터링 (스크리닝)
  5. 실시간 모니터링
  6. 데이터 내보내기
  7. 자동 수집 실행
  8. 설정
  0. 종료
```

- 어디서든 `q` 또는 `back` 입력 시 이전 메뉴로 돌아갑니다
- `Ctrl+C`는 현재 작업 취소 후 메인 메뉴로 복귀합니다

### 웹 대시보드

```bash
streamlit run src/dashboard.py
```

브라우저에서 `http://localhost:8501`로 접속합니다.

- 사이드바에서 종목코드/기간/시장 선택
- 탭 1: 캔들차트 + 이동평균선 + 거래량 (plotly)
- 탭 2: 재무지표 카드 + 매출/이익 추이 + 비율 차트
- 탭 3: 순위 테이블 (시가총액/거래량/등락률)
- 탭 4: 프리셋·커스텀 스크리닝 + CSV 다운로드

### 스케줄러 모드

```bash
python main.py --scheduler
```

백그라운드에서 자동 데이터 수집을 실행합니다:
- 일봉 시세: 매 영업일 16:00
- 재무제표: 매주 토요일 10:00
- 종목 마스터: 매일 08:00

`Ctrl+C`로 종료합니다. 서비스로 실행하려면 `nohup` 또는 시스템 서비스로 등록하세요.

### 즉시 수집

```bash
python main.py --collect-now
```

종목 마스터 갱신 → 일봉 시세 수집 → 재무제표 수집을 순차 실행 후 종료합니다.

### Python 코드로 직접 사용

```python
from src.auth.kis_auth import KISAuth
from src.collectors.kis_price import KISPriceCollector
from src.collectors.dart_financial import DARTFinancialCollector
from src.storage.database import DatabaseManager

# 현재가 조회
price = KISPriceCollector()
data = price.get_current_price("005930")
print(data)

# 일봉 차트
df = price.get_price_history("005930", "20250101", "20250225")
print(df)

# 재무지표
dart = DARTFinancialCollector()
metrics = dart.get_key_metrics("005930", "2024")
print(metrics)

# DB 저장/조회
db = DatabaseManager()
db.save_daily_prices("005930", df)
saved = db.get_daily_prices("005930")

# 스크리닝
from src.processors.screening import screen_with_financials, ScreeningCondition
conditions = [
    ScreeningCondition("ROE", ">", 10),
    ScreeningCondition("부채비율", "<", 100),
]
result = screen_with_financials(conditions=conditions, top_n=30)
```

## 폴더 구조

```
stock-data-collector/
├── config/                      # 설정 파일
│   ├── .env.example             # 환경 변수 템플릿
│   └── settings.yaml            # API URL, Rate Limit, 스케줄러 등 설정
├── src/                         # 소스 코드
│   ├── __init__.py              # 패키지 초기화, 환경변수/설정 로드
│   ├── cli.py                   # CLI 대화형 인터페이스 (rich)
│   ├── dashboard.py             # Streamlit 웹 대시보드
│   ├── scheduler.py             # APScheduler 자동 수집
│   ├── auth/                    # API 인증
│   │   ├── kis_auth.py          # KIS OAuth2 토큰 관리
│   │   └── dart_auth.py         # DART API 키 관리
│   ├── collectors/              # 데이터 수집
│   │   ├── kis_price.py         # 주가 시세 (현재가, 일봉, 호가)
│   │   ├── kis_realtime.py      # WebSocket 실시간 시세
│   │   ├── kis_search.py        # 종목 검색/순위
│   │   └── dart_financial.py    # DART 재무제표 수집
│   ├── processors/              # 데이터 가공
│   │   ├── price_processor.py   # 이동평균, 수익률 등 기술적 지표
│   │   ├── financial_processor.py # 재무비율 계산
│   │   └── screening.py         # 종목 스크리닝 (AND/OR/프리셋)
│   ├── storage/                 # 데이터 저장
│   │   ├── database.py          # SQLite ORM (SQLAlchemy)
│   │   └── exporter.py          # CSV/Excel 내보내기
│   └── utils/                   # 유틸리티
│       ├── logger.py            # 로깅 (콘솔 + 파일)
│       └── rate_limiter.py      # API 호출 속도 제한
├── examples/                    # 예제 및 테스트 스크립트
├── data/                        # 수집 데이터 (런타임 생성)
│   ├── stock_data.db            # SQLite 데이터베이스
│   ├── logs/                    # 날짜별 로그 파일
│   └── exports/                 # CSV/Excel 내보내기
├── main.py                      # 메인 진입점
├── requirements.txt             # Python 의존성
├── pyproject.toml               # 프로젝트 메타데이터
└── .gitignore
```

## 주요 API 레퍼런스

### 인증

| 클래스 | 메서드 | 설명 |
|--------|--------|------|
| `KISAuth` | `get_access_token()` | OAuth2 토큰 발급/갱신 |
| `KISAuth` | `get_headers(tr_id)` | API 요청 헤더 생성 |
| `DARTAuth` | `get_params(**extra)` | DART API 쿼리 파라미터 생성 |

### 데이터 수집

| 클래스 | 메서드 | 설명 |
|--------|--------|------|
| `KISPriceCollector` | `get_current_price(code)` | 단일 종목 현재가 |
| `KISPriceCollector` | `get_price_history(code, start, end)` | 일봉/주봉/월봉 차트 |
| `KISPriceCollector` | `get_orderbook(code)` | 호가 10단계 |
| `KISSearchCollector` | `get_market_cap_ranking(market, top_n)` | 시가총액 순위 |
| `KISSearchCollector` | `get_volume_ranking(market, top_n)` | 거래량 순위 |
| `KISSearchCollector` | `get_fluctuation_ranking(market, dir)` | 등락률 순위 |
| `DARTFinancialCollector` | `get_financial_statement(code, year)` | 재무제표 전체 |
| `DARTFinancialCollector` | `get_key_metrics(code, year)` | 주요 재무지표 |
| `RealtimeClient` | `subscribe(code, type)` | WebSocket 실시간 구독 |
| `PriceMonitor` | `start(codes, duration)` | 실시간 모니터링 |

### 데이터 가공

| 함수/클래스 | 설명 |
|-------------|------|
| `process_price_data(df)` | 이동평균, 수익률 일괄 계산 |
| `calculate_financial_ratios(metrics)` | ROE, ROA, 부채비율 등 계산 |
| `Screener` | 조건 기반 종목 필터링 |
| `ConditionGroup` | AND/OR 복합 조건 |
| `screen_with_financials(...)` | KIS시세 + DART재무 병합 필터링 |

### 저장/내보내기

| 클래스 | 메서드 | 설명 |
|--------|--------|------|
| `DatabaseManager` | `save_daily_prices(code, df)` | 일봉 DB 저장 (upsert) |
| `DatabaseManager` | `save_financial_metrics(code, m)` | 재무지표 DB 저장 |
| `DatabaseManager` | `get_daily_prices(code)` | 일봉 조회 |
| `DataExporter` | `export_to_excel(data, name)` | 다중 시트 Excel |
| `DataExporter` | `export_to_csv(df, name)` | CSV 내보내기 |

### 스케줄러

| 클래스 | 메서드 | 설명 |
|--------|--------|------|
| `DataScheduler` | `start()` | 스케줄러 시작 |
| `DataScheduler` | `stop()` | 스케줄러 중지 |
| `DataScheduler` | `run_now(job_name)` | 작업 즉시 실행 |
| `DataScheduler` | `get_jobs()` | 등록 작업 목록 |

## 트러블슈팅

### "KIS API 오류: [-1] ... " 토큰 관련 에러

토큰이 만료되었거나 잘못된 API 키를 사용 중입니다.

1. `config/.env`에서 `KIS_APP_KEY`와 `KIS_APP_SECRET`을 확인하세요
2. `config/token_cache.json`을 삭제하고 다시 실행하세요
3. 모의투자/실전 서버 설정(`KIS_IS_PAPER_TRADING`)을 확인하세요

### "DART API 오류: [010] ..." 잘못된 API 키

`DART_API_KEY`가 유효한지 확인하세요. [DART Open API](https://opendart.fss.or.kr/)에서 인증키를 재발급받을 수 있습니다.

### WebSocket 접속 실패 / approval_key 403

- KIS WebSocket approval_key는 **실전 서버**에서만 발급됩니다
- 야간 시간대에는 서버 점검으로 발급이 불가할 수 있습니다
- 장 운영시간(평일 09:00~15:30)에 다시 시도하세요

### Windows에서 한글 깨짐

터미널의 코드 페이지를 UTF-8로 변경하세요:

```bash
chcp 65001
```

또는 Windows Terminal이나 VS Code 터미널 사용을 권장합니다.

### 종목코드를 찾을 수 없음

DART 기업 고유번호 매핑이 오래되었을 수 있습니다. 아래 코드로 강제 갱신하세요:

```python
from src.collectors.dart_financial import DARTFinancialCollector
dart = DARTFinancialCollector()
dart.get_corp_code_map(force_refresh=True)
```

## API 키 발급 방법

### 한국투자증권 Open API

1. [한국투자증권 Open API 포털](https://apiportal.koreainvestment.com/) 접속
2. 회원가입 후 로그인
3. **KIS Developers** > **앱 관리** > **앱 생성**
4. 생성된 `APP_KEY`와 `APP_SECRET`을 `.env` 파일에 입력
5. 모의투자를 사용하려면 모의투자 계좌 개설 필요 (포털에서 신청 가능)

### DART Open API

1. [DART Open API](https://opendart.fss.or.kr/) 접속
2. 회원가입 후 로그인
3. **인증키 신청/관리** 메뉴에서 인증키 발급
4. 발급된 API 키를 `.env` 파일에 입력

## 향후 계획

- 자동매매 시스템 연동 (KIS 주문 API)
- 기술적 분석 지표 확장 (MACD, RSI, 볼린저밴드 등)
- 백테스팅 엔진
- 포트폴리오 관리 기능
- 알림 시스템 (텔레그램/이메일)
- Docker 컨테이너 배포 지원

## 라이선스

MIT License
