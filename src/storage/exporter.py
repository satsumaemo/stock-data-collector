"""데이터 내보내기 모듈.

수집/가공된 데이터를 CSV, Excel 파일 형식으로 내보낸다.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill, numbers
from openpyxl.utils import get_column_letter

from src import PROJECT_ROOT, settings
from src.utils.logger import get_logger

logger = get_logger(__name__)

_EXPORT_DIR = PROJECT_ROOT / settings.get("storage", {}).get("export_dir", "data/exports")

# Excel 헤더 스타일
_HEADER_FONT = Font(bold=True, color="FFFFFF", size=11)
_HEADER_FILL = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
_HEADER_ALIGN = Alignment(horizontal="center", vertical="center")


class DataExporter:
    """CSV/Excel 데이터 내보내기 도구.

    Args:
        base_dir: 내보내기 기본 디렉토리. None이면 설정값 사용.
    """

    def __init__(self, base_dir: str | Path | None = None) -> None:
        self.base_dir = Path(base_dir) if base_dir else _EXPORT_DIR
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def export_to_csv(
        self,
        df: pd.DataFrame,
        filename: str,
        directory: str | Path | None = None,
        add_date: bool = True,
    ) -> str:
        """DataFrame을 CSV 파일로 내보낸다.

        Args:
            df: 내보낼 DataFrame.
            filename: 파일명 (확장자 제외).
            directory: 저장 디렉토리. None이면 기본 디렉토리 사용.
            add_date: True이면 파일명에 날짜를 추가한다.

        Returns:
            생성된 파일의 절대 경로.
        """
        out_dir = Path(directory) if directory else self.base_dir
        out_dir.mkdir(parents=True, exist_ok=True)

        if add_date:
            date_str = datetime.now().strftime("%Y%m%d")
            filename = f"{filename}_{date_str}"

        filepath = out_dir / f"{filename}.csv"
        # UTF-8-BOM: 한글 엑셀에서 깨지지 않도록
        df.to_csv(filepath, index=False, encoding="utf-8-sig")
        logger.info("CSV 내보내기 완료: %s (%d행)", filepath, len(df))
        return str(filepath)

    def export_to_excel(
        self,
        data: dict[str, pd.DataFrame],
        filename: str,
        directory: str | Path | None = None,
        add_date: bool = True,
    ) -> str:
        """여러 DataFrame을 다중 시트 Excel 파일로 내보낸다.

        Args:
            data: ``{"시트명": DataFrame}`` 딕셔너리.
            filename: 파일명 (확장자 제외).
            directory: 저장 디렉토리.
            add_date: 파일명에 날짜 추가 여부.

        Returns:
            생성된 파일의 절대 경로.
        """
        out_dir = Path(directory) if directory else self.base_dir
        out_dir.mkdir(parents=True, exist_ok=True)

        if add_date:
            date_str = datetime.now().strftime("%Y%m%d")
            filename = f"{filename}_{date_str}"

        filepath = out_dir / f"{filename}.xlsx"

        with pd.ExcelWriter(filepath, engine="openpyxl") as writer:
            for sheet_name, df in data.items():
                if df.empty:
                    # 빈 시트라도 헤더는 기록
                    df.to_excel(writer, sheet_name=sheet_name, index=False)
                    continue

                df.to_excel(writer, sheet_name=sheet_name, index=False)
                ws = writer.sheets[sheet_name]
                _style_worksheet(ws, df)

        logger.info("Excel 내보내기 완료: %s (%d시트)", filepath, len(data))
        return str(filepath)


def _style_worksheet(ws, df: pd.DataFrame) -> None:
    """워크시트에 헤더 스타일링, 컬럼 너비 자동 조정, 숫자 서식을 적용한다."""
    # 헤더 스타일
    for col_idx in range(1, len(df.columns) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.font = _HEADER_FONT
        cell.fill = _HEADER_FILL
        cell.alignment = _HEADER_ALIGN

    # 컬럼 너비 자동 조정
    for col_idx, col_name in enumerate(df.columns, 1):
        col_letter = get_column_letter(col_idx)
        # 헤더 길이
        max_len = len(str(col_name))
        # 데이터 셀 중 최대 길이 (상위 100행 샘플)
        for row_idx in range(2, min(len(df) + 2, 102)):
            cell_val = ws.cell(row=row_idx, column=col_idx).value
            if cell_val is not None:
                max_len = max(max_len, len(str(cell_val)))
        # 한글은 약 2배 너비
        adjusted = min(max_len + 4, 40)
        ws.column_dimensions[col_letter].width = adjusted

    # 숫자 컬럼에 천단위 콤마 서식
    numeric_cols = df.select_dtypes(include=["int64", "float64", "int32", "float32"]).columns
    for col_name in numeric_cols:
        col_idx = list(df.columns).index(col_name) + 1
        is_float = df[col_name].dtype in ("float64", "float32")
        fmt = '#,##0.00' if is_float else '#,##0'
        for row_idx in range(2, len(df) + 2):
            cell = ws.cell(row=row_idx, column=col_idx)
            cell.number_format = fmt


# ================================================================== #
#  편의 함수
# ================================================================== #

def export_stock_report(
    stock_code: str,
    db,
    exporter: DataExporter | None = None,
) -> str:
    """특정 종목의 시세 + 재무제표 + 재무지표를 하나의 엑셀 파일로 내보낸다.

    Args:
        stock_code: 종목코드.
        db: DatabaseManager 인스턴스.
        exporter: DataExporter 인스턴스. None이면 새로 생성.

    Returns:
        생성된 엑셀 파일 경로.
    """
    if exporter is None:
        exporter = DataExporter()

    # 종목명 조회
    stocks_df = db.get_all_stocks()
    stock_row = stocks_df[stocks_df["stock_code"] == stock_code]
    stock_name = stock_row.iloc[0]["stock_name"] if not stock_row.empty else stock_code

    # 데이터 조회
    daily_df = db.get_daily_prices(stock_code)
    fin_df = db.get_financial_statements(stock_code)
    metrics_df = db.get_financial_metrics(stock_code)

    data = {
        "일봉시세": daily_df,
        "재무제표": fin_df,
        "재무지표": metrics_df,
    }

    date_str = datetime.now().strftime("%Y%m%d")
    filename = f"{stock_name}_{stock_code}_report_{date_str}"
    filepath = exporter.export_to_excel(data, filename, add_date=False)
    logger.info("종목 리포트 내보내기: %s → %s", stock_code, filepath)
    return filepath


def export_screening_result(
    df: pd.DataFrame,
    conditions_desc: str,
    exporter: DataExporter | None = None,
) -> str:
    """스크리닝 결과를 엑셀로 내보낸다.

    Args:
        df: 스크리닝 결과 DataFrame.
        conditions_desc: 조건 설명 문자열.
        exporter: DataExporter 인스턴스.

    Returns:
        생성된 엑셀 파일 경로.
    """
    if exporter is None:
        exporter = DataExporter()

    # 조건 설명 시트
    info_df = pd.DataFrame({
        "항목": ["스크리닝 조건", "실행 일시", "결과 건수"],
        "값": [conditions_desc, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), str(len(df))],
    })

    data = {
        "조건설명": info_df,
        "스크리닝결과": df,
    }

    filepath = exporter.export_to_excel(data, "screening_result")
    logger.info("스크리닝 결과 내보내기: %d건 → %s", len(df), filepath)
    return filepath
