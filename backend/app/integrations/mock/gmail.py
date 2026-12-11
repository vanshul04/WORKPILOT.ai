"""Deterministic in-memory mock implementation of GmailProvider."""

from threading import Lock

from app.integrations.base import (
    EmailDraftResult,
    EmailMessageDetail,
    EmailMessageSummary,
    EmailSendResult,
    GmailProvider,
    ProviderResourceNotFoundError,
)


class MockGmailProvider(GmailProvider):
    """Simulates Gmail inbox search, retrieval, drafts, and sending without OAuth."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._messages: dict[str, EmailMessageDetail] = {
            "mock-msg-001": EmailMessageDetail(
                message_id="mock-msg-001",
                thread_id="mock-thr-001",
                sender="elena.vance@workpilot.example",
                recipients=["alex.chen@workpilot.example"],
                subject="Q4 Launch Weekly Check-in",
                body=(
                    "Hi Alex,\n\n"
                    "Please review the Q4 Launch Tracker spreadsheet and send me a summary of any "
                    "delayed tasks along with a proposed follow-up meeting time.\n\n"
                    "Thanks,\nElena Vance\nProject Manager"
                ),
                received_at="2026-12-09T09:30:00Z",
            ),
            "mock-msg-002": EmailMessageDetail(
                message_id="mock-msg-002",
                thread_id="mock-thr-002",
                sender="marcus.lee@workpilot.example",
                recipients=["alex.chen@workpilot.example"],
                subject="API Gateway Load Test Notes",
                body=(
                    "Hi Alex,\n\n"
                    "Gateway p95 latency looks stable at 42ms under 1k RPS. "
                    "Still waiting on external pen-test scope for T-101.\n\n"
                    "Best,\nMarcus"
                ),
                received_at="2026-12-10T08:15:00Z",
            ),
            "mock-msg-003": EmailMessageDetail(
                message_id="mock-msg-003",
                thread_id="mock-thr-003",
                sender="priya.nair@workpilot.example",
                recipients=["alex.chen@workpilot.example"],
                subject="Billing Webhook Screenshots Needed",
                body=(
                    "Hey team,\n\n"
                    "Customer Onboarding Runbook (T-103) is waiting on billing webhook screenshots "
                    "before Elena can sign off.\n\nPriya"
                ),
                received_at="2026-12-10T10:05:00Z",
            ),
        }
        self._drafts: list[dict[str, object]] = []
        self._sent: list[dict[str, object]] = []

    def list_messages(self, *, query: str = "", max_results: int = 10) -> list[EmailMessageSummary]:
        needle = query.strip().lower()
        with self._lock:
            results: list[EmailMessageSummary] = []
            for msg in self._messages.values():
                if (
                    not needle
                    or needle in msg.subject.lower()
                    or needle in msg.body.lower()
                    or needle in msg.sender.lower()
                ):
                    results.append(
                        EmailMessageSummary(
                            message_id=msg.message_id,
                            thread_id=msg.thread_id,
                            sender=msg.sender,
                            recipients=msg.recipients,
                            subject=msg.subject,
                            snippet=msg.body.replace("\n", " ")[:120],
                            received_at=msg.received_at,
                        )
                    )
            return results[:max_results]

    def get_message(self, *, message_id: str) -> EmailMessageDetail:
        with self._lock:
            if message_id not in self._messages:
                raise ProviderResourceNotFoundError(f"Mock email message '{message_id}' not found.")
            return self._messages[message_id]

    def create_draft(self, *, to: list[str], subject: str, body: str) -> EmailDraftResult:
        with self._lock:
            draft_id = f"mock-draft-{len(self._drafts) + 1:04d}"
            self._drafts.append({"draft_id": draft_id, "to": list(to), "subject": subject, "body": body})
            return EmailDraftResult(draft_id=draft_id, to=to, subject=subject)

    def send_message(self, *, to: list[str], subject: str, body: str) -> EmailSendResult:
        with self._lock:
            message_id = f"mock-sent-{len(self._sent) + 1:04d}"
            self._sent.append({"message_id": message_id, "to": list(to), "subject": subject, "body": body})
            return EmailSendResult(message_id=message_id, to=to, subject=subject)

    def add_mock_message(self, msg: EmailMessageDetail) -> None:
        """Test helper to inject additional messages (including prompt-injection payloads)."""
        with self._lock:
            self._messages[msg.message_id] = msg

    @property
    def drafts(self) -> list[dict[str, object]]:
        """Expose recorded drafts for unit and integration assertions."""
        with self._lock:
            return list(self._drafts)

    @property
    def sent_messages(self) -> list[dict[str, object]]:
        """Expose recorded sent messages for unit and integration assertions."""
        with self._lock:
            return list(self._sent)
