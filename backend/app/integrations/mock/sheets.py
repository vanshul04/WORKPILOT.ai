"""Deterministic in-memory mock implementation of SheetsProvider."""

import re
from threading import Lock

from app.integrations.base import (
    ProviderResourceNotFoundError,
    SheetsProvider,
    SpreadsheetMetadata,
    SpreadsheetRowsResult,
    SpreadsheetUpdateResult,
)

_CELL_REF_RE = re.compile(r"^(?:[^!]+!)?([A-Za-z]+)(\d+)(?::([A-Za-z]+)(\d+))?$")


def _col_to_index(col_label: str) -> int:
    idx = 0
    for ch in col_label.upper():
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return idx - 1


class MockSheetsProvider(SheetsProvider):
    """Simulates Google Sheets discovery, row retrieval, and cell updates without OAuth."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._spreadsheets: dict[str, SpreadsheetMetadata] = {
            "sheet-q4-launch": SpreadsheetMetadata(
                spreadsheet_id="sheet-q4-launch",
                title="Q4 Launch Tracker",
                url="https://mock.sheets.workpilot.local/sheet-q4-launch",
            ),
            "sheet-vendor-budget": SpreadsheetMetadata(
                spreadsheet_id="sheet-vendor-budget",
                title="2026 Vendor Budget",
                url="https://mock.sheets.workpilot.local/sheet-vendor-budget",
            ),
        }
        self._rows_by_sheet: dict[str, tuple[list[str], list[list[str]]]] = {
            "sheet-q4-launch": (
                ["Task ID", "Task Name", "Owner", "Due Date", "Status", "Notes"],
                [
                    ["T-101", "Finalize OAuth Threat Model", "Marcus Lee", "2026-12-08", "DELAYED", "Waiting on external pen-test scope"],
                    ["T-102", "API Rate Limiter Rollout", "Priya Nair", "2026-12-10", "PENDING", "Queued for staging deployment window"],
                    ["T-103", "Customer Onboarding Runbook", "Elena Vance", "2026-12-07", "DELAYED", "Blocked on billing webhook screenshots"],
                    ["T-104", "Database Index Audit", "Alex Chen", "2026-12-12", "COMPLETED", "Verified on PostgreSQL 16"],
                    ["T-105", "DR Failover Drill", "Marcus Lee", "2026-12-14", "PENDING", "Scheduled after rate limiter rollout"],
                ],
            ),
            "sheet-vendor-budget": (
                ["Vendor", "Category", "Monthly Spend USD", "Owner"],
                [
                    ["CloudHost", "Infrastructure", "1450", "Alex Chen"],
                    ["MailRelay", "Notifications", "180", "Priya Nair"],
                ],
            ),
        }

    def list_spreadsheets(self) -> list[SpreadsheetMetadata]:
        with self._lock:
            return list(self._spreadsheets.values())

    def get_spreadsheet_rows(self, *, spreadsheet_id: str, range_name: str) -> SpreadsheetRowsResult:
        with self._lock:
            if spreadsheet_id not in self._rows_by_sheet:
                raise ProviderResourceNotFoundError(f"Mock spreadsheet '{spreadsheet_id}' not found.")
            headers, rows = self._rows_by_sheet[spreadsheet_id]
            return SpreadsheetRowsResult(
                spreadsheet_id=spreadsheet_id,
                range_name=range_name,
                headers=list(headers),
                rows=[list(row) for row in rows],
            )

    def update_cells(
        self,
        *,
        spreadsheet_id: str,
        range_name: str,
        values: list[list[str]],
    ) -> SpreadsheetUpdateResult:
        with self._lock:
            if spreadsheet_id not in self._rows_by_sheet:
                raise ProviderResourceNotFoundError(f"Mock spreadsheet '{spreadsheet_id}' not found.")
            headers, rows = self._rows_by_sheet[spreadsheet_id]
            match = _CELL_REF_RE.match(range_name.strip())
            if not match:
                raise ValueError(f"Invalid A1 range notation: '{range_name}'.")

            start_col = _col_to_index(match.group(1))
            start_row_1based = int(match.group(2))
            if start_row_1based < 2:
                raise ValueError("Header row (row 1) is read-only in MockSheetsProvider.")

            updated_cells = 0
            for r_offset, row_values in enumerate(values):
                data_row_idx = (start_row_1based - 2) + r_offset
                while len(rows) <= data_row_idx:
                    rows.append([""] * len(headers))
                target_row = rows[data_row_idx]
                for c_offset, cell_val in enumerate(row_values):
                    col_idx = start_col + c_offset
                    while len(target_row) <= col_idx:
                        target_row.append("")
                    target_row[col_idx] = str(cell_val)
                    updated_cells += 1

            return SpreadsheetUpdateResult(
                spreadsheet_id=spreadsheet_id,
                range_name=range_name,
                updated_rows=len(values),
                updated_cells=updated_cells,
            )
