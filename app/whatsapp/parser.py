"""Turn a Meta webhook payload into the events this application acts on."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

SUPPORTED_AUDIO_TYPES = {"audio/ogg", "audio/ogg; codecs=opus", "audio/mpeg", "audio/mp4", "audio/amr", "audio/aac"}


@dataclass
class InboundMessage:
    wa_message_id: str
    phone_number_id: str
    from_wa_id: str
    timestamp: datetime
    kind: str  # audio|text|unsupported
    text: str = ""
    media_id: str = ""
    mime_type: str = ""
    profile_name: str = ""
    raw: dict = field(default_factory=dict)


@dataclass
class StatusUpdate:
    wa_message_id: str
    phone_number_id: str
    status: str
    recipient: str = ""
    error_code: str = ""
    error_title: str = ""
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


def _ts(value: Any) -> datetime:
    try:
        return datetime.fromtimestamp(int(value), tz=timezone.utc)
    except (TypeError, ValueError):
        return datetime.now(timezone.utc)


def parse_webhook(payload: dict) -> tuple[list[InboundMessage], list[StatusUpdate]]:
    messages: list[InboundMessage] = []
    statuses: list[StatusUpdate] = []
    for entry in payload.get("entry", []) or []:
        for change in entry.get("changes", []) or []:
            value = change.get("value", {}) or {}
            metadata = value.get("metadata", {}) or {}
            phone_number_id = str(metadata.get("phone_number_id", ""))
            names = {
                c.get("wa_id"): (c.get("profile", {}) or {}).get("name", "")
                for c in value.get("contacts", []) or []
            }
            for msg in value.get("messages", []) or []:
                kind = msg.get("type", "unsupported")
                item = InboundMessage(
                    wa_message_id=str(msg.get("id", "")),
                    phone_number_id=phone_number_id,
                    from_wa_id=str(msg.get("from", "")),
                    timestamp=_ts(msg.get("timestamp")),
                    kind=kind if kind in ("audio", "text") else "unsupported",
                    profile_name=names.get(msg.get("from"), ""),
                    raw=msg,
                )
                if kind == "text":
                    item.text = (msg.get("text", {}) or {}).get("body", "")
                elif kind == "audio":
                    audio = msg.get("audio", {}) or {}
                    item.media_id = str(audio.get("id", ""))
                    item.mime_type = str(audio.get("mime_type", ""))
                if not item.wa_message_id:
                    continue
                messages.append(item)
            for st in value.get("statuses", []) or []:
                errors = (st.get("errors") or [{}])[0]
                statuses.append(StatusUpdate(
                    wa_message_id=str(st.get("id", "")),
                    phone_number_id=phone_number_id,
                    status=str(st.get("status", "")),
                    recipient=str(st.get("recipient_id", "")),
                    error_code=str(errors.get("code", "")),
                    error_title=str(errors.get("title", "")),
                    timestamp=_ts(st.get("timestamp")),
                ))
    return messages, statuses
