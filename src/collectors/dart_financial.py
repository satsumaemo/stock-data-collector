"""DART Open API를 통한 재무제표 수집 모듈.

기업 고유번호(corp_code) 매핑 관리와 단일회사 전체 재무제표 조회를 제공한다.

corp_code 매핑:
    DART API는 종목코드(stock_code) 대신 기업 고유번호(corp_code)를 사용한다.
    최초 1회 전체 기업 고유번호 ZIP 파일을 다운로드하여
    ``data/corp_codes.json`` 에 캐싱한다.
"""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from xml.etree import ElementTree

import pandas as pd
import requests

from src import PROJECT_ROOT, settings
from src.auth.dart_auth import DARTAuth
from src.utils.logger import get_logger
from src.utils.rate_limiter import rate_limit

logger = get_logger(__name__)

# corp_code 매핑 캐시 파일
_CORP_CODES_CACHE = PROJECT_ROOT / "data" / "corp_codes.json"
_CORP_NAMES_CACHE = PROJECT_ROOT / "data" / "corp_names.json"

# 재무제표에서 추출할 주요 계정과목명
_KEY_ACCOUNTS: set[str] = {
    "매출액",
    "영업이익",
    "당기순이익",
    "자산총계",
    "부채총계",
    "자본총계",
    # 영문 계정명도 대비
    "Revenue",
    "Operating income",
    "Net income",
    "Total assets",
    "Total liabilities",
    "Total equity",
}

# 보고서 코드 라벨
_REPORT_LABELS: dict[str, str] = {
    "11011": "사업보고서",
    "11012": "반기보고서",
    "11013": "1분기보고서",
    "11014": "3분기보고서",
}

# 재무제표 구분 코드
_SJ_DIV_LABELS: dict[str, str] = {
    "BS": "재무상태표",
    "IS": "손익계산서",
    "CIS": "포괄손익계산서",
    "CF": "현금흐름표",
}


class DARTFinancialCollector:
    """DART 재무제표 수집기.

    Args:
        auth: DARTAuth 인스턴스. None이면 새로 생성한다.
    """

    def __init__(self, auth: DARTAuth | None = None) -> None:
        self.auth = auth or DARTAuth()
        self._corp_code_map: dict[str, str] | None = None

    # ------------------------------------------------------------------ #
    #  기업 고유번호(corp_code) 매핑
    # ------------------------------------------------------------------ #

    def _load_corp_codes_cache(self) -> dict[str, str] | None:
        """캐시 파일에서 종목코드→고유번호 매핑을 로드한다."""
        if not _CORP_CODES_CACHE.exists():
            return None
        try:
            data = json.loads(_CORP_CODES_CACHE.read_text(encoding="utf-8"))
            logger.info("corp_code 캐시 로드 완료 (%d개 기업)", len(data))
            return data
        except (json.JSONDecodeError, OSError) as e:
            logger.warning("corp_code 캐시 파일 로드 실패: %s", e)
            return None

    def _save_corp_codes_cache(self, mapping: dict[str, str]) -> None:
        """종목코드→고유번호 매핑을 캐시 파일에 저장한다."""
        _CORP_CODES_CACHE.parent.mkdir(parents=True, exist_ok=True)
        try:
            _CORP_CODES_CACHE.write_text(
                json.dumps(mapping, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            logger.info("corp_code 캐시 저장 완료: %s (%d개)", _CORP_CODES_CACHE, len(mapping))
        except OSError as e:
            logger.warning("corp_code 캐시 저장 실패: %s", e)

    @rate_limit("dart")
    def _download_corp_codes(self) -> dict[str, str]:
        """DART API에서 전체 기업 고유번호 ZIP 파일을 다운로드하여 파싱한다.

        Returns:
            종목코드(stock_code) → 고유번호(corp_code) 매핑 딕셔너리.
            종목코드가 없는 비상장기업은 제외된다.

        Raises:
            requests.HTTPError: API 요청 실패 시.
        """
        url = self.auth.build_url("corp_code")
        params = self.auth.get_params()
        logger.info("DART 기업 고유번호 다운로드 요청: %s", url)

        try:
            resp = requests.get(url, params=params, timeout=30)
            resp.raise_for_status()
        except requests.RequestException as e:
            logger.error("기업 고유번호 다운로드 실패: %s", e)
            raise

        # DART API는 키 오류 시 ZIP 대신 JSON/XML 에러 응답을 반환한다
        content_type = resp.headers.get("Content-Type", "")
        if "application/json" in content_type or resp.content[:1] == b"{":
            try:
                err_data = resp.json()
                status = err_data.get("status", "")
                message = err_data.get("message", "알 수 없는 오류")
                logger.error("DART API 오류: [%s] %s", status, message)
                raise ValueError(f"DART API 오류: [{status}] {message}")
            except (json.JSONDecodeError, ValueError):
                pass
        if b"<?xml" in resp.content[:100] and b"<result>" in resp.content[:500]:
            try:
                err_tree = ElementTree.fromstring(resp.content)
                status = err_tree.findtext("status", "")
                message = err_tree.findtext("message", "알 수 없는 오류")
                if status and status != "000":
                    logger.error("DART API 오류: [%s] %s", status, message)
                    raise ValueError(f"DART API 오류: [{status}] {message}")
            except ElementTree.ParseError:
                pass

        # ZIP 해제 → XML 파싱
        mapping: dict[str, str] = {}
        name_mapping: dict[str, str] = {}
        try:
            with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
                xml_filename = zf.namelist()[0]
                with zf.open(xml_filename) as xml_file:
                    tree = ElementTree.parse(xml_file)
                    root = tree.getroot()

                    for item in root.iter("list"):
                        corp_code = item.findtext("corp_code", "").strip()
                        stock_code = item.findtext("stock_code", "").strip()
                        corp_name = item.findtext("corp_name", "").strip()
                        # 종목코드가 있는(상장) 기업만 매핑
                        if stock_code and corp_code:
                            mapping[stock_code] = corp_code
                            if corp_name:
                                name_mapping[stock_code] = corp_name
        except (zipfile.BadZipFile, ElementTree.ParseError) as e:
            logger.error("기업 고유번호 ZIP/XML 파싱 실패: %s", e)
            raise ValueError(f"기업 고유번호 데이터 파싱 실패: {e}") from e

        # 종목명 캐시도 함께 저장
        if name_mapping:
            try:
                _CORP_NAMES_CACHE.write_text(
                    json.dumps(name_mapping, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                logger.info("종목명 캐시 저장: %d개", len(name_mapping))
            except OSError:
                pass

        logger.info("기업 고유번호 파싱 완료: 상장 기업 %d개", len(mapping))
        return mapping

    def get_corp_code_map(self, *, force_refresh: bool = False) -> dict[str, str]:
        """종목코드→고유번호 매핑 딕셔너리를 반환한다.

        캐시된 데이터가 있으면 재사용하고, 없으면 DART에서 다운로드한다.

        Args:
            force_refresh: True이면 캐시를 무시하고 새로 다운로드한다.

        Returns:
            종목코드(6자리) → 고유번호(8자리) 매핑 딕셔너리.
        """
        if self._corp_code_map is not None and not force_refresh:
            return self._corp_code_map

        if not force_refresh:
            cached = self._load_corp_codes_cache()
            if cached:
                self._corp_code_map = cached
                return self._corp_code_map

        self._corp_code_map = self._download_corp_codes()
        self._save_corp_codes_cache(self._corp_code_map)
        return self._corp_code_map

    def get_corp_name_map(self) -> dict[str, str]:
        """종목코드→기업명 매핑 딕셔너리를 반환한다.

        캐시 파일(``data/corp_names.json``)이 있으면 재사용하고,
        없으면 DART에서 다운로드 후 캐시한다.

        Returns:
            종목코드(6자리) → 기업명 매핑 딕셔너리.
        """
        if _CORP_NAMES_CACHE.exists():
            try:
                data = json.loads(_CORP_NAMES_CACHE.read_text(encoding="utf-8"))
                if data:
                    return data
            except (json.JSONDecodeError, OSError):
                pass

        # 캐시가 없으면 corp_code 다운로드 시 함께 생성됨
        self.get_corp_code_map(force_refresh=True)
        if _CORP_NAMES_CACHE.exists():
            try:
                return json.loads(_CORP_NAMES_CACHE.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                pass
        return {}

    def resolve_corp_code(self, stock_code: str) -> str:
        """종목코드로 기업 고유번호를 조회한다.

        Args:
            stock_code: 종목코드 6자리 (예: ``"005930"``).

        Returns:
            DART 기업 고유번호 8자리.

        Raises:
            KeyError: 매핑에 해당 종목코드가 없을 때.
        """
        mapping = self.get_corp_code_map()
        corp_code = mapping.get(stock_code)
        if corp_code is None:
            raise KeyError(
                f"종목코드 '{stock_code}'에 해당하는 DART 기업 고유번호를 찾을 수 없습니다. "
                "비상장 기업이거나 종목코드가 올바르지 않을 수 있습니다."
            )
        return corp_code

    # ------------------------------------------------------------------ #
    #  재무제표 조회
    # ------------------------------------------------------------------ #

    @rate_limit("dart")
    def get_financial_statement(
        self,
        stock_code: str,
        year: str,
        report_type: str = "11011",
        fs_div: str = "CFS",
        sj_div: str | None = None,
        save_to_db: bool = False,
    ) -> pd.DataFrame:
        """단일회사 전체 재무제표를 조회한다.

        Args:
            stock_code: 종목코드 6자리 (예: ``"005930"``).
            year: 사업연도 (예: ``"2024"``).
            report_type: 보고서 코드.
                - ``"11011"``: 사업보고서 (기본값)
                - ``"11012"``: 반기보고서
                - ``"11013"``: 1분기보고서
                - ``"11014"``: 3분기보고서
            fs_div: 재무제표 구분.
                - ``"CFS"``: 연결재무제표 (기본값)
                - ``"OFS"``: 개별재무제표
            sj_div: 재무제표 유형 필터. None이면 전체 반환.
                - ``"BS"``: 재무상태표
                - ``"IS"``: 손익계산서
                - ``"CIS"``: 포괄손익계산서
                - ``"CF"``: 현금흐름표
            save_to_db: True이면 수집 후 자동으로 DB에 저장.

        Returns:
            재무제표 데이터를 담은 DataFrame.
            주요 컬럼: ``계정명``, ``당기금액``, ``전기금액``, ``전전기금액``

        Raises:
            KeyError: 종목코드에 해당하는 corp_code가 없을 때.
            requests.HTTPError: API 요청 실패 시.
            ValueError: 응답 데이터에 오류가 있을 때.
        """
        corp_code = self.resolve_corp_code(stock_code)
        report_label = _REPORT_LABELS.get(report_type, report_type)
        sj_label = _SJ_DIV_LABELS.get(sj_div, "전체") if sj_div else "전체"
        logger.info(
            "재무제표 조회 요청: 종목=%s, corp_code=%s, 연도=%s, 보고서=%s, 구분=%s, 유형=%s",
            stock_code, corp_code, year, report_label, fs_div, sj_label,
        )

        url = self.auth.build_url("financial_detail")
        params = self.auth.get_params(
            corp_code=corp_code,
            bsns_year=year,
            reprt_code=report_type,
            fs_div=fs_div,
        )

        try:
            resp = requests.get(url, params=params, timeout=15)
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as e:
            logger.error("재무제표 조회 API 요청 실패 (종목: %s): %s", stock_code, e)
            raise

        # 응답 상태 확인
        status = data.get("status")
        if status != "000":
            msg = data.get("message", "알 수 없는 오류")
            logger.error(
                "재무제표 조회 실패 (종목: %s): status=%s, message=%s",
                stock_code, status, msg,
            )
            raise ValueError(f"DART API 오류: [{status}] {msg}")

        items = data.get("list")
        if not items:
            logger.warning("재무제표 응답 데이터가 비어 있습니다 (종목: %s)", stock_code)
            return pd.DataFrame()

        # DataFrame 생성
        df = pd.DataFrame(items)

        # 금액 컬럼의 콤마 제거 및 숫자 변환
        amount_cols = ["thstrm_amount", "frmtrm_amount", "bfefrmtrm_amount"]
        for col in amount_cols:
            if col in df.columns:
                df[col] = (
                    df[col]
                    .astype(str)
                    .str.replace(",", "", regex=False)
                    .str.strip()
                )
                df[col] = pd.to_numeric(df[col], errors="coerce")

        # 컬럼명 한국어로 변환
        rename_map = {
            "account_nm": "계정명",
            "thstrm_nm": "당기명",
            "thstrm_amount": "당기금액",
            "frmtrm_nm": "전기명",
            "frmtrm_amount": "전기금액",
            "bfefrmtrm_nm": "전전기명",
            "bfefrmtrm_amount": "전전기금액",
            "sj_nm": "재무제표명",
            "sj_div": "재무제표구분",
            "ord": "정렬순서",
        }
        df = df.rename(columns={k: v for k, v in rename_map.items() if k in df.columns})

        # sj_div 필터 적용
        if sj_div and "재무제표구분" in df.columns:
            df = df[df["재무제표구분"] == sj_div].reset_index(drop=True)
            logger.info("재무제표 유형 필터 적용: %s → %d건", sj_label, len(df))

        logger.info(
            "재무제표 조회 완료: 종목=%s, 항목 수=%d",
            stock_code, len(df),
        )

        if save_to_db and not df.empty:
            try:
                from src.storage.database import DatabaseManager
                db = DatabaseManager()
                save_df = df.copy()
                save_df["fiscal_year"] = year
                save_df["report_type"] = report_type
                save_df["fs_div"] = fs_div
                db.save_financial_statements(stock_code, save_df)
                logger.info("재무제표 DB 저장 완료: %s %d건", stock_code, len(save_df))
            except Exception as e:
                logger.error("재무제표 DB 저장 실패 (%s): %s", stock_code, e)

        return df

    def get_key_financials(
        self,
        stock_code: str,
        year: str,
        report_type: str = "11011",
        fs_div: str = "CFS",
    ) -> pd.DataFrame:
        """주요 재무 항목(매출액, 영업이익 등)만 필터링하여 반환한다.

        Args:
            stock_code: 종목코드 6자리.
            year: 사업연도.
            report_type: 보고서 코드. 기본값 ``"11011"`` (사업보고서).
            fs_div: 재무제표 구분. 기본값 ``"CFS"`` (연결).

        Returns:
            주요 재무 항목만 포함된 DataFrame.
        """
        df = self.get_financial_statement(stock_code, year, report_type, fs_div)
        if df.empty:
            return df

        if "계정명" not in df.columns:
            logger.warning("재무제표에 '계정명' 컬럼이 없습니다.")
            return pd.DataFrame()

        mask = df["계정명"].isin(_KEY_ACCOUNTS)
        filtered = df.loc[mask].copy()

        if filtered.empty:
            logger.warning("주요 재무 항목을 찾을 수 없습니다 (종목: %s)", stock_code)

        return filtered.reset_index(drop=True)

    # ------------------------------------------------------------------ #
    #  다중 연도 재무제표 조회
    # ------------------------------------------------------------------ #

    def get_financial_history(
        self,
        stock_code: str,
        years: list[str] | None = None,
        report_type: str = "11011",
        fs_div: str = "CFS",
    ) -> pd.DataFrame:
        """여러 연도의 주요 재무 데이터를 피벗 형태로 반환한다.

        Args:
            stock_code: 종목코드 6자리.
            years: 조회할 연도 리스트. None이면 최근 3년.
            report_type: 보고서 코드.
            fs_div: 재무제표 구분.

        Returns:
            연도를 컬럼으로 하고 계정명을 행으로 하는 피벗 DataFrame.
        """
        if years is None:
            from datetime import datetime
            current_year = datetime.now().year
            years = [str(y) for y in range(current_year - 3, current_year)]

        logger.info("다중 연도 재무 조회: 종목=%s, 연도=%s", stock_code, years)

        all_rows: list[dict] = []
        for year in years:
            try:
                df = self.get_key_financials(stock_code, year, report_type, fs_div)
                if df.empty:
                    continue
                for _, row in df.iterrows():
                    all_rows.append({
                        "계정명": row.get("계정명", ""),
                        "연도": year,
                        "금액": row.get("당기금액"),
                    })
            except Exception as e:
                logger.warning("연도 %s 재무 조회 실패 (건너뜀): %s", year, e)

        if not all_rows:
            logger.warning("다중 연도 재무 데이터 없음: %s", stock_code)
            return pd.DataFrame()

        df_all = pd.DataFrame(all_rows)
        # 피벗: 계정명(행) × 연도(컬럼)
        pivot = df_all.pivot_table(
            index="계정명", columns="연도", values="금액", aggfunc="first",
        )
        # 연도 정렬
        pivot = pivot.reindex(columns=sorted(pivot.columns))
        pivot = pivot.reset_index()

        logger.info("다중 연도 재무 완료: 종목=%s, %d개 계정 × %d개 연도", stock_code, len(pivot), len(years))
        return pivot

    # ------------------------------------------------------------------ #
    #  주요 재무지표 조회
    # ------------------------------------------------------------------ #

    @rate_limit("dart")
    def get_key_metrics(
        self,
        stock_code: str,
        year: str,
        report_type: str = "11011",
        fs_div: str = "CFS",
        save_to_db: bool = False,
    ) -> dict:
        """주요 재무지표(PER, PBR, ROE, EPS, BPS)를 계산하여 반환한다.

        단일회사 주요 계정(fnlttSinglAcnt) API를 사용한다.

        Args:
            stock_code: 종목코드 6자리.
            year: 사업연도.
            report_type: 보고서 코드.
            fs_div: 재무제표 구분.
            save_to_db: True이면 수집 후 자동으로 DB에 저장.

        Returns:
            재무지표 딕셔너리.
        """
        corp_code = self.resolve_corp_code(stock_code)
        logger.info("주요 재무지표 조회: 종목=%s, 연도=%s", stock_code, year)

        url = self.auth.build_url("financial_single")
        params = self.auth.get_params(
            corp_code=corp_code,
            bsns_year=year,
            reprt_code=report_type,
        )

        try:
            resp = requests.get(url, params=params, timeout=15)
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as e:
            logger.error("재무지표 조회 실패 (종목: %s): %s", stock_code, e)
            raise

        status = data.get("status")
        if status != "000":
            msg = data.get("message", "알 수 없는 오류")
            raise ValueError(f"DART API 오류: [{status}] {msg}")

        items = data.get("list", [])
        if not items:
            logger.warning("재무지표 데이터 없음: %s", stock_code)
            return {"종목코드": stock_code, "연도": year}

        # 계정과목별 금액 추출
        accounts: dict[str, float | None] = {}
        for item in items:
            if item.get("fs_div") != fs_div:
                continue
            name = item.get("account_nm", "")
            raw_amount = item.get("thstrm_amount", "")
            if raw_amount:
                raw_amount = raw_amount.replace(",", "").strip()
                try:
                    accounts[name] = float(raw_amount)
                except ValueError:
                    accounts[name] = None

        # 주요 값 추출 (계정명 변형 대응)
        def _find(primary: str, *alternates: str) -> float | None:
            if primary in accounts:
                return accounts[primary]
            for alt in alternates:
                if alt in accounts:
                    return accounts[alt]
            # 부분 매칭 (예: "당기순이익(손실)" → "당기순이익" 포함)
            for name, val in accounts.items():
                if primary in name:
                    return val
            return None

        revenue = _find("매출액", "Revenue", "영업수익")
        operating_income = _find("영업이익", "Operating income")
        net_income = _find("당기순이익", "Net income", "당기순이익(손실)")
        total_assets = _find("자산총계", "Total assets")
        total_liabilities = _find("부채총계", "Total liabilities")
        total_equity = _find("자본총계", "Total equity")

        result: dict = {
            "종목코드": stock_code,
            "연도": year,
            "매출액": revenue,
            "영업이익": operating_income,
            "당기순이익": net_income,
            "자산총계": total_assets,
            "부채총계": total_liabilities,
            "자본총계": total_equity,
        }

        # 비율 계산
        if total_equity and total_equity != 0:
            if net_income is not None:
                result["ROE"] = round(net_income / total_equity * 100, 2)
            result["부채비율"] = round(total_liabilities / total_equity * 100, 2) if total_liabilities else None
        if total_assets and total_assets != 0 and net_income is not None:
            result["ROA"] = round(net_income / total_assets * 100, 2)
        if revenue and revenue != 0:
            if operating_income is not None:
                result["영업이익률"] = round(operating_income / revenue * 100, 2)
            if net_income is not None:
                result["순이익률"] = round(net_income / revenue * 100, 2)

        logger.info("재무지표 완료: 종목=%s, ROE=%s, ROA=%s", stock_code, result.get("ROE"), result.get("ROA"))

        if save_to_db:
            try:
                from src.storage.database import DatabaseManager
                db = DatabaseManager()
                db.save_financial_metrics(stock_code, result)
                logger.info("재무지표 DB 저장 완료: %s %s", stock_code, year)
            except Exception as e:
                logger.error("재무지표 DB 저장 실패 (%s): %s", stock_code, e)

        return result

    def get_key_metrics_with_fallback(
        self,
        stock_code: str,
        year: str,
        fs_div: str = "CFS",
        save_to_db: bool = False,
    ) -> dict:
        """보고서 유형 폴백 체인으로 재무지표를 조회한다.

        시도 순서:
        1. {year}년 사업보고서 (11011)
        2. {year}년 3분기 보고서 (11014)
        3. {year}년 반기 보고서 (11012)
        4. {year-1}년 사업보고서 (11011)

        모든 시도에서 CFS(연결)가 없으면 OFS(개별)로 재시도한다.

        Args:
            stock_code: 종목코드 6자리.
            year: 대상 연도.
            fs_div: 우선 재무제표 구분 (기본 CFS).
            save_to_db: DB 저장 여부.

        Returns:
            재무지표 딕셔너리.
            실패 시 ``{"_error": "원인", ...}`` 딕셔너리.
        """
        prev_year = str(int(year) - 1)
        fallback_chain = [
            (year, "11011", fs_div),
            (year, "11011", "OFS" if fs_div == "CFS" else "CFS"),
            (year, "11014", fs_div),
            (year, "11014", "OFS" if fs_div == "CFS" else "CFS"),
            (year, "11012", fs_div),
            (year, "11012", "OFS" if fs_div == "CFS" else "CFS"),
            (prev_year, "11011", fs_div),
            (prev_year, "11011", "OFS" if fs_div == "CFS" else "CFS"),
        ]

        last_error = ""
        for try_year, try_report, try_fs in fallback_chain:
            try:
                result = self.get_key_metrics(
                    stock_code, try_year,
                    report_type=try_report,
                    fs_div=try_fs,
                    save_to_db=save_to_db,
                )
                # 실제 데이터가 있는지 확인
                if result.get("매출액") is not None or result.get("ROE") is not None:
                    report_label = _REPORT_LABELS.get(try_report, try_report)
                    logger.info(
                        "폴백 성공: %s → %s년 %s (%s)",
                        stock_code, try_year, report_label, try_fs,
                    )
                    result["_report_type"] = try_report
                    result["_fs_div"] = try_fs
                    result["_actual_year"] = try_year
                    return result
            except ValueError as e:
                err_msg = str(e)
                if "[013]" in err_msg:
                    last_error = "no_data"
                    continue  # 데이터 없음 → 다음 폴백 시도
                else:
                    last_error = err_msg
                    logger.warning("폴백 API 에러: %s %s → %s", stock_code, try_year, err_msg)
                    break  # API 키 에러 등은 재시도 무의미
            except Exception as e:
                last_error = str(e)
                logger.warning("폴백 예외: %s %s → %s", stock_code, try_year, e)
                break

        logger.info("폴백 전부 실패: %s (원인: %s)", stock_code, last_error)
        return {
            "종목코드": stock_code,
            "연도": year,
            "_error": last_error or "no_data",
        }

    # ------------------------------------------------------------------ #
    #  재무제표 상세 폴백 조회
    # ------------------------------------------------------------------ #

    def get_financial_statement_with_fallback(
        self,
        stock_code: str,
        year: str,
        fs_div: str = "CFS",
        save_to_db: bool = False,
    ) -> pd.DataFrame:
        """보고서 유형 폴백 체인으로 재무제표 상세를 조회한다.

        시도 순서:
        1. {year}년 사업보고서 CFS → OFS
        2. {year}년 3분기보고서 CFS → OFS
        3. {year}년 반기보고서 CFS → OFS
        4. {year-1}년 사업보고서 CFS → OFS

        Args:
            stock_code: 종목코드 6자리.
            year: 대상 연도.
            fs_div: 우선 재무제표 구분 (기본 CFS).
            save_to_db: DB 저장 여부.

        Returns:
            재무제표 DataFrame. 실패 시 빈 DataFrame.
        """
        prev_year = str(int(year) - 1)
        alt_fs = "OFS" if fs_div == "CFS" else "CFS"
        fallback_chain = [
            (year, "11011", fs_div),
            (year, "11011", alt_fs),
            (year, "11014", fs_div),
            (year, "11014", alt_fs),
            (year, "11012", fs_div),
            (year, "11012", alt_fs),
            (prev_year, "11011", fs_div),
            (prev_year, "11011", alt_fs),
        ]

        for try_year, try_report, try_fs in fallback_chain:
            try:
                df = self.get_financial_statement(
                    stock_code, try_year,
                    report_type=try_report,
                    fs_div=try_fs,
                    save_to_db=save_to_db,
                )
                if not df.empty:
                    report_label = _REPORT_LABELS.get(try_report, try_report)
                    logger.info(
                        "재무제표 폴백 성공: %s → %s년 %s (%s), %d건",
                        stock_code, try_year, report_label, try_fs, len(df),
                    )
                    return df
            except ValueError as e:
                if "[013]" in str(e):
                    continue
                logger.warning("재무제표 폴백 API 에러: %s → %s", stock_code, e)
                break
            except Exception as e:
                logger.warning("재무제표 폴백 예외: %s → %s", stock_code, e)
                break

        logger.info("재무제표 폴백 전부 실패: %s", stock_code)
        return pd.DataFrame()

    # ------------------------------------------------------------------ #
    #  배당 정보 조회
    # ------------------------------------------------------------------ #

    @rate_limit("dart")
    def get_dividend_info(
        self,
        stock_code: str,
        year: str,
        report_type: str = "11011",
    ) -> dict:
        """배당에 관한 사항을 조회한다.

        Args:
            stock_code: 종목코드 6자리.
            year: 사업연도.
            report_type: 보고서 코드.

        Returns:
            배당 정보 딕셔너리.
        """
        corp_code = self.resolve_corp_code(stock_code)
        logger.info("배당 정보 조회: 종목=%s, 연도=%s", stock_code, year)

        url = self.auth.build_url("dividend")
        params = self.auth.get_params(
            corp_code=corp_code,
            bsns_year=year,
            reprt_code=report_type,
        )

        try:
            resp = requests.get(url, params=params, timeout=15)
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as e:
            logger.error("배당 정보 조회 실패 (종목: %s): %s", stock_code, e)
            raise

        status = data.get("status")
        if status != "000":
            msg = data.get("message", "알 수 없는 오류")
            # 배당 정보가 없는 경우 빈 결과 반환 (013 = 조회된 데이터 없음)
            if status == "013":
                logger.info("배당 정보 없음: %s (%s)", stock_code, year)
                return {"종목코드": stock_code, "연도": year, "배당여부": False}
            raise ValueError(f"DART API 오류: [{status}] {msg}")

        items = data.get("list", [])
        if not items:
            return {"종목코드": stock_code, "연도": year, "배당여부": False}

        result: dict = {
            "종목코드": stock_code,
            "연도": year,
            "배당여부": True,
            "배당항목": [],
        }

        for item in items:
            se = item.get("se", "")  # 구분 (주당 현금배당금 등)
            thstrm = item.get("thstrm", "")  # 당기
            frmtrm = item.get("frmtrm", "")  # 전기
            lwfr = item.get("lwfr", "")  # 전전기
            stlm_dt = item.get("stlm_dt", "")  # 결산일

            result["배당항목"].append({
                "구분": se,
                "당기": thstrm,
                "전기": frmtrm,
                "전전기": lwfr,
                "결산일": stlm_dt,
            })

        logger.info("배당 정보 완료: 종목=%s, %d개 항목", stock_code, len(result["배당항목"]))
        return result

    # ------------------------------------------------------------------ #
    #  복수 기업 재무제표 일괄 조회
    # ------------------------------------------------------------------ #

    def get_multiple_financials(
        self,
        stock_codes: list[str],
        year: str,
        report_type: str = "11011",
        fs_div: str = "CFS",
    ) -> pd.DataFrame:
        """복수 기업의 주요 재무지표를 일괄 조회한다.

        Args:
            stock_codes: 종목코드 리스트.
            year: 사업연도.
            report_type: 보고서 코드.
            fs_div: 재무제표 구분.

        Returns:
            기업별 주요 재무지표 DataFrame.
        """
        logger.info("복수 기업 재무 조회: %d개 종목, 연도=%s", len(stock_codes), year)
        results: list[dict] = []

        for code in stock_codes:
            try:
                metrics = self.get_key_metrics(code, year, report_type, fs_div)
                results.append(metrics)
            except Exception as e:
                logger.warning("종목 %s 재무 조회 실패 (건너뜀): %s", code, e)

        df = pd.DataFrame(results) if results else pd.DataFrame()
        logger.info("복수 기업 재무 완료: %d/%d 성공", len(results), len(stock_codes))
        return df
