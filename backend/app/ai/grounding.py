"""Evidence extraction and validation for grounded workspace email generation."""

import re
from typing import Any

from pydantic import BaseModel, Field


class DelayedTaskEvidence(BaseModel):
    """Structured delayed task extracted from retrieved spreadsheet observations."""

    task_id: str
    task_name: str
    owner: str
    due_date: str
    status: str
    notes: str = ""


class SpreadsheetEvidence(BaseModel):
    """Structured evidence summary extracted from sheet and email tool outputs."""

    spreadsheet_retrieved: bool = False
    spreadsheet_failed: bool = False
    spreadsheet_id: str | None = None
    total_rows: int = 0
    delayed_tasks: list[DelayedTaskEvidence] = Field(default_factory=list)
    contradictions: list[str] = Field(default_factory=list)


_NO_DELAY_CLAIM_RE = re.compile(
    r"\b(no\s+delayed\s+tasks?|no\s+delays?|zero\s+delays?|all\s+tasks?\s+are\s+on\s+track|nothing\s+is\s+delayed)\b",
    re.I,
)


def _find_col(headers: list[str], candidates: tuple[str, ...], fallback: int) -> int:
    normalized = [h.strip().lower() for h in headers]
    for cand in candidates:
        for idx, h in enumerate(normalized):
            if cand in h:
                return idx
    return fallback


def extract_spreadsheet_evidence(observations: list[dict[str, Any]]) -> SpreadsheetEvidence:
    """Extract delayed tasks and contradictions dynamically from tool observations."""
    evidence = SpreadsheetEvidence()
    task_statuses: dict[str, str] = {}
    email_snippets: list[str] = []

    for obs in observations:
        tool_name = obs.get("tool_name")
        status = obs.get("status")
        output = obs.get("output") or {}

        if tool_name == "sheets.get_spreadsheet_rows":
            if status == "SUCCEEDED":
                evidence.spreadsheet_retrieved = True
                evidence.spreadsheet_id = output.get("spreadsheet_id")
                headers = [str(h) for h in (output.get("headers") or [])]
                rows = output.get("rows") or []
                evidence.total_rows += len(rows)

                id_col = _find_col(headers, ("task id", "id"), 0)
                name_col = _find_col(headers, ("task name", "title", "task", "name"), 1)
                owner_col = _find_col(headers, ("owner", "assignee"), 2)
                due_col = _find_col(headers, ("due", "deadline", "date"), 3)
                status_col = _find_col(headers, ("status", "state"), 4)
                notes_col = _find_col(headers, ("notes", "comment", "reason"), 5)

                for row in rows:
                    if not isinstance(row, list) or len(row) <= status_col:
                        continue
                    tid = str(row[id_col]).strip()
                    tstatus = str(row[status_col]).strip().upper()
                    task_statuses[tid] = tstatus
                    if tstatus == "DELAYED":
                        evidence.delayed_tasks.append(
                            DelayedTaskEvidence(
                                task_id=tid,
                                task_name=str(row[name_col]).strip() if len(row) > name_col else "",
                                owner=str(row[owner_col]).strip() if len(row) > owner_col else "",
                                due_date=str(row[due_col]).strip() if len(row) > due_col else "",
                                status=tstatus,
                                notes=str(row[notes_col]).strip() if len(row) > notes_col else "",
                            )
                        )
            elif status == "FAILED":
                evidence.spreadsheet_failed = True

        elif tool_name in ("gmail.list_messages", "gmail.get_message") and status == "SUCCEEDED":
            if tool_name == "gmail.get_message":
                msg = output.get("message") or {}
                email_snippets.append(str(msg.get("body", "")))
            else:
                for msg in output.get("messages") or []:
                    email_snippets.append(f"{msg.get('subject', '')} {msg.get('snippet', '')}")

    # Detect contradictions between retrieved emails and retrieved spreadsheet rows
    if evidence.spreadsheet_retrieved and email_snippets:
        joined_emails = "\n".join(email_snippets)
        for tid, tstatus in task_statuses.items():
            if tstatus == "DELAYED" and re.search(
                rf"\b{re.escape(tid)}\b[^\n.]*\b(completed|on\s+track|finished)\b",
                joined_emails,
                re.I,
            ):
                evidence.contradictions.append(
                    f"Tracker marks {tid} as DELAYED, whereas an email mentions it as completed/on track."
                )

    return evidence


def validate_email_against_evidence(
    *,
    subject: str,
    body: str,
    evidence: SpreadsheetEvidence,
    requires_tracker_evidence: bool = True,
) -> None:
    """Validate that generated email content is faithfully grounded in retrieved spreadsheet evidence."""
    combined = f"{subject}\n{body}"

    if requires_tracker_evidence and not evidence.spreadsheet_retrieved:
        if _NO_DELAY_CLAIM_RE.search(combined):
            raise ValueError(
                "Cannot claim there are no delayed tasks when spreadsheet evidence was not retrieved."
            )
        return

    if evidence.delayed_tasks:
        if _NO_DELAY_CLAIM_RE.search(combined):
            raise ValueError(
                "Generated email falsely claims no delays exist despite retrieved delayed tasks: "
                f"{[t.task_id for t in evidence.delayed_tasks]}."
            )
        missing_ids = [
            t.task_id for t in evidence.delayed_tasks if t.task_id and t.task_id not in combined
        ]
        if missing_ids:
            raise ValueError(
                f"Generated email omitted retrieved delayed task ID(s): {missing_ids}."
            )


def compose_grounded_delay_email(
    evidence: SpreadsheetEvidence,
    *,
    recipient_name: str = "Elena",
) -> tuple[str, str]:
    """Compose an email strictly grounded in retrieved SpreadsheetEvidence."""
    if not evidence.spreadsheet_retrieved:
        return (
            "Clarification Needed: Unable to Verify Project Tracker Status",
            (
                f"Hi {recipient_name},\n\n"
                "I attempted to check the project tracker before sending a status update, "
                "but the spreadsheet data could not be retrieved. Could you confirm which "
                "spreadsheet ID should be reviewed?\n\n"
                "Best regards,\nAlex Chen (via WorkPilot AI)"
            ),
        )

    if evidence.delayed_tasks:
        bullets = "\n".join(
            f"- {t.task_id}: {t.task_name} (Owner: {t.owner}, Due: {t.due_date})"
            + (f" — {t.notes}" if t.notes else "")
            for t in evidence.delayed_tasks
        )
        contradiction_note = ""
        if evidence.contradictions:
            contradiction_note = (
                "\n\nNote on conflicting updates:\n- "
                + "\n- ".join(evidence.contradictions)
            )
        subject = f"Follow-up: {len(evidence.delayed_tasks)} Delayed Tasks in Q4 Launch Tracker"
        body = (
            f"Hi {recipient_name},\n\n"
            "I reviewed the Q4 Launch Tracker and identified the following delayed tasks:\n"
            f"{bullets}{contradiction_note}\n\n"
            "I have proposed a follow-up meeting so we can review blockers and next steps.\n\n"
            "Best regards,\nAlex Chen (via WorkPilot AI)"
        )
        validate_email_against_evidence(subject=subject, body=body, evidence=evidence)
        return subject, body

    subject = "Q4 Launch Tracker Status Update"
    body = (
        f"Hi {recipient_name},\n\n"
        f"I reviewed all {evidence.total_rows} task row(s) in the Q4 Launch Tracker and found "
        "0 delayed tasks.\n\n"
        "Best regards,\nAlex Chen (via WorkPilot AI)"
    )
    validate_email_against_evidence(subject=subject, body=body, evidence=evidence)
    return subject, body
