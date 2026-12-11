"""Production Gmail API provider built on google-api-python-client."""

import base64
from email.message import EmailMessage
from email.utils import getaddresses
import re
from typing import Any

from googleapiclient.errors import HttpError

from app.integrations.base import (
    EmailDraftResult,
    EmailMessageDetail,
    EmailMessageSummary,
    EmailSendResult,
    GmailProvider,
)
from app.integrations.google.base import (
    AccessTokenSupplier,
    build_google_service,
    translate_http_error,
)

_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _decode_b64url(data: str) -> str:
    if not data:
        return ""
    padded = data + "=" * (-len(data) % 4)
    raw = base64.urlsafe_b64decode(padded.encode("ascii"))
    return raw.decode("utf-8", errors="replace")


def _strip_html(html: str) -> str:
    cleaned = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html, flags=re.I | re.S)
    cleaned = _HTML_TAG_RE.sub(" ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _header_map(headers: list[dict[str, str]]) -> dict[str, str]:
    return {str(h.get("name", "")).lower(): str(h.get("value", "")) for h in headers}


def _extract_addresses(raw: str) -> list[str]:
    return [addr for _name, addr in getaddresses([raw]) if addr]


def _extract_body_text(payload: dict[str, Any]) -> str:
    """Safely extract readable text from nested MIME payloads while ignoring binary attachments."""
    plain_chunks: list[str] = []
    html_chunks: list[str] = []
    attachments: list[str] = []

    def _walk(part: dict[str, Any]) -> None:
        mime = str(part.get("mimeType", "")).lower()
        filename = str(part.get("filename") or "")
        body = part.get("body") or {}

        if filename and "data" not in body and body.get("attachmentId"):
            attachments.append(f"{filename} ({mime or 'attachment'})")

        data = body.get("data")
        if data:
            decoded = _decode_b64url(str(data))
            if mime == "text/plain":
                plain_chunks.append(decoded)
            elif mime == "text/html":
                html_chunks.append(_strip_html(decoded))

        for child in part.get("parts") or []:
            if isinstance(child, dict):
                _walk(child)

    _walk(payload)
    text = "\n".join(plain_chunks).strip() or "\n".join(html_chunks).strip()
    if attachments:
        note = f"\n[Attachments present (metadata only): {', '.join(attachments[:10])}]"
        text = f"{text}{note}" if text else note.strip()
    return text or "(empty message body)"


class GoogleGmailProvider(GmailProvider):
    """Real Gmail API adapter scoped to an authenticated user's encrypted OAuth token."""

    def __init__(self, access_token_supplier: AccessTokenSupplier) -> None:
        self._supply_token = access_token_supplier

    def _service(self) -> Any:
        return build_google_service("gmail", "v1", self._supply_token())

    def list_messages(self, *, query: str = "", max_results: int = 10) -> list[EmailMessageSummary]:
        service = self._service()
        try:
            listing = (
                service.users()
                .messages()
                .list(userId="me", q=query or None, maxResults=max_results)
                .execute()
            )
            refs = listing.get("messages") or []
            summaries: list[EmailMessageSummary] = []
            for item in refs:
                msg_id = str(item["id"])
                detail = (
                    service.users()
                    .messages()
                    .get(
                        userId="me",
                        id=msg_id,
                        format="metadata",
                        metadataHeaders=["From", "To", "Subject", "Date"],
                    )
                    .execute()
                )
                payload = detail.get("payload") or {}
                headers = _header_map(payload.get("headers") or [])
                summaries.append(
                    EmailMessageSummary(
                        message_id=msg_id,
                        thread_id=str(detail.get("threadId") or msg_id),
                        sender=headers.get("from", "unknown"),
                        recipients=_extract_addresses(headers.get("to", "")),
                        subject=headers.get("subject", "(No Subject)"),
                        snippet=str(detail.get("snippet") or ""),
                        received_at=headers.get("date", ""),
                    )
                )
            return summaries
        except HttpError as exc:
            translate_http_error(exc, service_label="Gmail")

    def get_message(self, *, message_id: str) -> EmailMessageDetail:
        service = self._service()
        try:
            detail = service.users().messages().get(userId="me", id=message_id, format="full").execute()
            payload = detail.get("payload") or {}
            headers = _header_map(payload.get("headers") or [])
            return EmailMessageDetail(
                message_id=str(detail.get("id") or message_id),
                thread_id=str(detail.get("threadId") or message_id),
                sender=headers.get("from", "unknown"),
                recipients=_extract_addresses(headers.get("to", "")),
                subject=headers.get("subject", "(No Subject)"),
                body=_extract_body_text(payload),
                received_at=headers.get("date", ""),
            )
        except HttpError as exc:
            translate_http_error(exc, service_label="Gmail")

    @staticmethod
    def _build_raw_mime(*, to: list[str], subject: str, body: str) -> str:
        msg = EmailMessage()
        msg["To"] = ", ".join(to)
        msg["Subject"] = subject
        msg.set_content(body)
        return base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")

    def create_draft(self, *, to: list[str], subject: str, body: str) -> EmailDraftResult:
        service = self._service()
        raw = self._build_raw_mime(to=to, subject=subject, body=body)
        try:
            created = (
                service.users()
                .drafts()
                .create(userId="me", body={"message": {"raw": raw}})
                .execute()
            )
            return EmailDraftResult(
                draft_id=str(created["id"]),
                to=to,
                subject=subject,
                status="DRAFT_CREATED",
            )
        except HttpError as exc:
            translate_http_error(exc, service_label="Gmail")

    def send_message(self, *, to: list[str], subject: str, body: str) -> EmailSendResult:
        service = self._service()
        raw = self._build_raw_mime(to=to, subject=subject, body=body)
        try:
            sent = (
                service.users()
                .messages()
                .send(userId="me", body={"raw": raw})
                .execute()
            )
            return EmailSendResult(
                message_id=str(sent["id"]),
                to=to,
                subject=subject,
                status="SENT",
            )
        except HttpError as exc:
            translate_http_error(exc, service_label="Gmail")
