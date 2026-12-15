"""Optional ntfy notifications. Failures here never stop an import run."""

from __future__ import annotations

import logging

import requests

log = logging.getLogger(__name__)


class Notifier:
    def send(self, title: str, message: str, priority: str = "default", tags: str = "") -> None:
        raise NotImplementedError


class NullNotifier(Notifier):
    def send(self, title: str, message: str, priority: str = "default", tags: str = "") -> None:
        return None


class NtfyNotifier(Notifier):
    """POST to an ntfy topic URL, e.g. http://100.66.160.124:8080/homelab."""

    def __init__(self, topic_url: str, token: str | None = None, timeout: float = 10.0) -> None:
        self.topic_url = topic_url
        self.timeout = timeout
        self.headers = {"Authorization": f"Bearer {token}"} if token else {}

    def send(self, title: str, message: str, priority: str = "default", tags: str = "") -> None:
        headers = dict(self.headers, Title=title.encode("ascii", "replace").decode(), Priority=priority)
        if tags:
            headers["Tags"] = tags
        try:
            resp = requests.post(self.topic_url, data=message.encode(), headers=headers, timeout=self.timeout)
            if resp.status_code >= 400:
                log.warning("ntfy answered HTTP %s", resp.status_code)
        except requests.RequestException as exc:
            log.warning("ntfy unreachable: %s", exc.__class__.__name__)
