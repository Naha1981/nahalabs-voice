"""WhatsApp Cloud API client: media download, audio send, text send.

The transport is injectable so the webhook and worker can be proven without
Meta credentials, and so a test can never reach the real API by accident.
"""
from __future__ import annotations

import json
from pathlib import Path

import httpx

from app.config import settings


class WhatsAppError(RuntimeError):
    pass


class WhatsAppClient:
    def __init__(self, access_token: str | None = None, phone_number_id: str | None = None,
                 base_url: str | None = None, version: str | None = None,
                 transport: httpx.BaseTransport | None = None, timeout: float = 30.0):
        self.access_token = access_token if access_token is not None else settings.whatsapp_access_token
        self.phone_number_id = phone_number_id or settings.whatsapp_phone_number_id
        self.base_url = (base_url or settings.graph_base_url).rstrip("/")
        self.version = version or settings.graph_version
        self.transport = transport
        self.timeout = timeout

    def _client(self) -> httpx.Client:
        return httpx.Client(transport=self.transport, timeout=self.timeout)

    @property
    def _auth(self) -> dict:
        return {"Authorization": f"Bearer {self.access_token}"}

    def media_url(self, media_id: str) -> tuple[str, str]:
        with self._client() as client:
            resp = client.get(f"{self.base_url}/{self.version}/{media_id}", headers=self._auth)
        if resp.status_code >= 400:
            raise WhatsAppError(f"media lookup failed {resp.status_code}: {resp.text[:200]}")
        data = resp.json()
        return data.get("url", ""), data.get("mime_type", "")

    def download_media(self, media_id: str) -> tuple[bytes, str]:
        url, mime = self.media_url(media_id)
        if not url:
            raise WhatsAppError("media lookup returned no url")
        with self._client() as client:
            resp = client.get(url, headers=self._auth)
        if resp.status_code >= 400:
            raise WhatsAppError(f"media download failed {resp.status_code}")
        return resp.content, mime

    def upload_media(self, path: Path, mime_type: str = "audio/ogg") -> str:
        path = Path(path)
        with self._client() as client:
            resp = client.post(
                f"{self.base_url}/{self.version}/{self.phone_number_id}/media",
                headers=self._auth,
                data={"messaging_product": "whatsapp", "type": mime_type},
                files={"file": (path.name, path.read_bytes(), mime_type)},
            )
        if resp.status_code >= 400:
            raise WhatsAppError(f"media upload failed {resp.status_code}: {resp.text[:200]}")
        return resp.json().get("id", "")

    def send_audio(self, to: str, path: Path, mime_type: str = "audio/ogg") -> str:
        media_id = self.upload_media(path, mime_type)
        if not media_id:
            raise WhatsAppError("media upload returned no id")
        body = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to,
            "type": "audio",
            "audio": {"id": media_id, "voice": True},
        }
        return self._send(body)

    def send_text(self, to: str, text: str, preview_url: bool = False) -> str:
        body = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to,
            "type": "text",
            "text": {"body": text[:4096], "preview_url": preview_url},
        }
        return self._send(body)

    def _send(self, body: dict) -> str:
        with self._client() as client:
            resp = client.post(
                f"{self.base_url}/{self.version}/{self.phone_number_id}/messages",
                headers={**self._auth, "Content-Type": "application/json"},
                content=json.dumps(body),
            )
        if resp.status_code >= 400:
            raise WhatsAppError(f"send failed {resp.status_code}: {resp.text[:300]}")
        data = resp.json()
        try:
            return data["messages"][0]["id"]
        except (KeyError, IndexError) as exc:
            raise WhatsAppError(f"unexpected send response: {str(data)[:200]}") from exc
