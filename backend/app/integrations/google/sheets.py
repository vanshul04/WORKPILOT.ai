"""Production Google Sheets (+ Drive spreadsheet discovery) API provider."""

from typing import Any

from googleapiclient.errors import HttpError

from app.integrations.base import (
    ProviderResourceNotFoundError,
    SheetsProvider,
    SpreadsheetMetadata,
    SpreadsheetRowsResult,
    SpreadsheetUpdateResult,
)
from app.integrations.google.base import (
    AccessTokenSupplier,
    build_google_service,
    translate_http_error,
)


class GoogleSheetsProvider(SheetsProvider):
    """Real Google Sheets API v4 (and Drive API v3 listing) adapter."""

    def __init__(self, access_token_supplier: AccessTokenSupplier) -> None:
        self._supply_token = access_token_supplier

    def _sheets_service(self) -> Any:
        return build_google_service("sheets", "v4", self._supply_token())

    def _drive_service(self) -> Any:
        return build_google_service("drive", "v3", self._supply_token())

    def list_spreadsheets(self) -> list[SpreadsheetMetadata]:
        drive = self._drive_service()
        try:
            response = (
                drive.files()
                .list(
                    q="mimeType='application/vnd.google-apps.spreadsheet' and trashed=false",
                    pageSize=25,
                    orderBy="modifiedTime desc",
                    fields="files(id, name, webViewLink)",
                )
                .execute()
            )
            results: list[SpreadsheetMetadata] = []
            for file_obj in response.get("files") or []:
                sid = str(file_obj["id"])
                results.append(
                    SpreadsheetMetadata(
                        spreadsheet_id=sid,
                        title=str(file_obj.get("name") or sid),
                        url=str(file_obj.get("webViewLink") or f"https://docs.google.com/spreadsheets/d/{sid}"),
                    )
                )
            return results
        except HttpError as exc:
            translate_http_error(exc, service_label="Google Drive/Sheets")

    def get_spreadsheet_rows(self, *, spreadsheet_id: str, range_name: str) -> SpreadsheetRowsResult:
        sheets = self._sheets_service()
        resolved_range = range_name
        try:
            result = (
                sheets.spreadsheets()
                .values()
                .get(spreadsheetId=spreadsheet_id, range=resolved_range)
                .execute()
            )
        except HttpError as exc:
            # If caller passed default tab 'Tasks!A1:F50' on a spreadsheet whose first sheet has another name,
            # inspect spreadsheet metadata and query the actual first sheet range cleanly.
            status_code = getattr(exc.resp, "status", None)
            if status_code == 400 and range_name.startswith("Tasks!"):
                try:
                    meta = (
                        sheets.spreadsheets()
                        .get(spreadsheetId=spreadsheet_id, fields="sheets.properties.title")
                        .execute()
                    )
                    sheet_props = meta.get("sheets") or []
                    if not sheet_props:
                        raise ProviderResourceNotFoundError(
                            f"Spreadsheet '{spreadsheet_id}' contains no sheets."
                        ) from exc
                    first_title = str(sheet_props[0]["properties"]["title"])
                    cell_part = range_name.split("!", 1)[1]
                    resolved_range = f"'{first_title}'!{cell_part}"
                    result = (
                        sheets.spreadsheets()
                        .values()
                        .get(spreadsheetId=spreadsheet_id, range=resolved_range)
                        .execute()
                    )
                except HttpError as inner_exc:
                    translate_http_error(inner_exc, service_label="Google Sheets")
            else:
                translate_http_error(exc, service_label="Google Sheets")

        raw_values: list[list[Any]] = list(result.get("values") or [])
        headers = [str(cell) for cell in raw_values[0]] if raw_values else []
        rows = [[str(cell) for cell in row] for row in raw_values[1:]] if len(raw_values) > 1 else []
        return SpreadsheetRowsResult(
            spreadsheet_id=spreadsheet_id,
            range_name=str(result.get("range") or resolved_range),
            headers=headers,
            rows=rows,
        )

    def update_cells(
        self,
        *,
        spreadsheet_id: str,
        range_name: str,
        values: list[list[str]],
    ) -> SpreadsheetUpdateResult:
        sheets = self._sheets_service()
        try:
            updated = (
                sheets.spreadsheets()
                .values()
                .update(
                    spreadsheetId=spreadsheet_id,
                    range=range_name,
                    valueInputOption="USER_ENTERED",
                    body={"values": values},
                )
                .execute()
            )
            return SpreadsheetUpdateResult(
                spreadsheet_id=str(updated.get("spreadsheetId") or spreadsheet_id),
                range_name=str(updated.get("updatedRange") or range_name),
                updated_rows=int(updated.get("updatedRows") or len(values)),
                updated_cells=int(updated.get("updatedCells") or sum(len(r) for r in values)),
                status="UPDATED",
            )
        except HttpError as exc:
            translate_http_error(exc, service_label="Google Sheets")
