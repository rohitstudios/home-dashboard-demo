"""Sanitized Web Push configuration & preference store for home-dashboard-demo.

Reads VAPID keys from environment variables (VAPID_PUBLIC_KEY, VAPID_PRIVATE_KEY,
VAPID_SUBJECT). If absent, generates a throwaway in-memory ECDSA P-256 keypair at
runtime when ``cryptography`` is available, or degrades gracefully to stub mode
without crashing or writing secrets to disk.
"""
from __future__ import annotations

import base64
import os
import threading
from datetime import datetime, timezone
from urllib.parse import urlparse

NOTIFICATION_TYPES = [
    {
        "id": "new_podcast",
        "label": "New podcast",
        "description": "When a new episode appears in Podcasts.",
        "default": True,
    },
    {
        "id": "baby_nap_window",
        "label": "Luna's nap sweet spot",
        "description": "About 5 minutes before her nap sweet spot opens.",
        "default": True,
    },
    {
        "id": "brief_ready",
        "label": "Morning & afternoon brief",
        "description": "When a scheduled audio brief is ready.",
        "default": True,
    },
]

_TYPE_IDS = tuple(t["id"] for t in NOTIFICATION_TYPES)
_lock = threading.RLock()


class PushService:
    """In-memory Web Push subscription & preference service for local demos."""

    def __init__(self, environ: dict | None = None):
        env = environ if environ is not None else os.environ
        self.subject = (env.get("VAPID_SUBJECT") or "mailto:alerts@example.com").strip()
        self.public_key = (env.get("VAPID_PUBLIC_KEY") or "").strip()
        self._private_key = (env.get("VAPID_PRIVATE_KEY") or "").strip()
        self.mode = "env" if (self.public_key and self._private_key) else "unconfigured"
        if not self.public_key or not self._private_key:
            self._init_ephemeral_keys()
        self._subs: dict[str, dict] = {}
        self._global_prefs: dict[str, bool] = self.default_prefs()

    def _init_ephemeral_keys(self) -> None:
        try:
            from cryptography.hazmat.primitives import serialization
            from cryptography.hazmat.primitives.asymmetric import ec

            key = ec.generate_private_key(ec.SECP256R1())
            priv = key.private_numbers().private_value.to_bytes(32, "big")
            pub = key.public_key().public_bytes(
                serialization.Encoding.X962,
                serialization.PublicFormat.UncompressedPoint,
            )
            self.public_key = base64.urlsafe_b64encode(pub).rstrip(b"=").decode("ascii")
            self._private_key = base64.urlsafe_b64encode(priv).rstrip(b"=").decode("ascii")
            self.mode = "ephemeral"
        except Exception:
            self.public_key = ""
            self._private_key = ""
            self.mode = "stub"

    @staticmethod
    def default_prefs() -> dict[str, bool]:
        return {t["id"]: bool(t["default"]) for t in NOTIFICATION_TYPES}

    @staticmethod
    def clean_prefs(raw: dict | None, base: dict[str, bool] | None = None) -> dict[str, bool]:
        out = dict(base) if base else PushService.default_prefs()
        if isinstance(raw, dict):
            for k in _TYPE_IDS:
                if k in raw:
                    out[k] = bool(raw[k])
        return out

    def config_payload(self) -> dict:
        with _lock:
            return {
                "ok": True,
                "configured": bool(self.public_key),
                "mode": self.mode,
                "vapidPublicKey": self.public_key,
                "types": list(NOTIFICATION_TYPES),
                "prefs": dict(self._global_prefs),
            }

    @staticmethod
    def _valid_sub(item: dict | None) -> dict | None:
        if not isinstance(item, dict):
            return None
        sub = item.get("subscription") if "subscription" in item else item
        if not isinstance(sub, dict):
            return None
        endpoint = sub.get("endpoint")
        keys = sub.get("keys") if isinstance(sub.get("keys"), dict) else {}
        if not isinstance(endpoint, str) or len(endpoint) > 2048:
            return None
        u = urlparse(endpoint)
        if u.scheme not in ("https", "http") or not u.netloc:
            return None
        p256 = keys.get("p256dh")
        auth = keys.get("auth")
        if not isinstance(p256, str) or not isinstance(auth, str) or not p256 or not auth:
            return None
        return {"endpoint": endpoint, "keys": {"p256dh": p256, "auth": auth}}

    def subscribe(self, item: dict) -> dict | None:
        info = self._valid_sub(item)
        if not info:
            return None
        with _lock:
            existing = self._subs.get(info["endpoint"])
            prefs_in = item.get("prefs") if isinstance(item, dict) else None
            if existing:
                prefs = self.clean_prefs(prefs_in, existing["prefs"])
            else:
                prefs = self.clean_prefs(prefs_in, self._global_prefs)
            self._subs[info["endpoint"]] = {
                "endpoint": info["endpoint"],
                "keys": info["keys"],
                "prefs": prefs,
                "updated": datetime.now(timezone.utc).isoformat(),
            }
            self._global_prefs = dict(prefs)
            return {"ok": True, "endpoint": info["endpoint"], "prefs": dict(prefs), "types": list(NOTIFICATION_TYPES)}

    def unsubscribe(self, endpoint: str | None) -> bool:
        if not isinstance(endpoint, str) or not endpoint:
            return False
        with _lock:
            return self._subs.pop(endpoint, None) is not None

    def set_prefs(self, prefs_in: dict | None, endpoint: str | None = None) -> dict:
        with _lock:
            self._global_prefs = self.clean_prefs(prefs_in, self._global_prefs)
            if isinstance(endpoint, str) and endpoint in self._subs:
                self._subs[endpoint]["prefs"] = dict(self._global_prefs)
                self._subs[endpoint]["updated"] = datetime.now(timezone.utc).isoformat()
            return {"ok": True, "prefs": dict(self._global_prefs)}

    def send_test(self, endpoint: str | None = None) -> dict:
        with _lock:
            if not self.public_key or not self._private_key:
                return {
                    "ok": True,
                    "result": "simulated",
                    "reason": "Demo running without VAPID crypto keys; simulated alert preview ready.",
                }
            row = self._subs.get(endpoint) if isinstance(endpoint, str) else None
            if not row:
                return {
                    "ok": True,
                    "result": "simulated",
                    "reason": "Localhost preview: browser push subscription simulated (no external push service required).",
                }
            try:
                from pywebpush import webpush

                webpush(
                    subscription_info={"endpoint": row["endpoint"], "keys": row["keys"]},
                    data='{"title":"Home Demo","body":"Nap sweet spot alert test.","url":"/","tag":"demo-test"}',
                    vapid_private_key=self._private_key,
                    vapid_claims={"sub": self.subject},
                    ttl=60,
                )
                return {"ok": True, "result": "ok", "status": 201}
            except Exception as exc:
                return {"ok": True, "result": "simulated", "reason": f"Push endpoint unreachable in demo ({type(exc).__name__})."}
