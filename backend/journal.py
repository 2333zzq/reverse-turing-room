"""Volatile encrypted event stream. No active game logs or encryption material on disk."""

import json
import os
from datetime import UTC, datetime

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .rules import canonical


class Journal:
    def __init__(self, game_id: str):
        self._cipher = AESGCM(AESGCM.generate_key(bit_length=256))
        self._prefix = os.urandom(4)
        self._aad = game_id.encode("ascii")
        self._entries: list[bytes] = []
        self._closed = False

    def _nonce(self, seq: int):
        return self._prefix + seq.to_bytes(8, "big")

    def log(self, round_no: int, phase: int, kind: str, **fields):
        if self._closed:
            raise RuntimeError("journal closed")
        seq = len(self._entries) + 1
        event = {
            "index": seq,
            "at": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "round": round_no,
            "phase": phase,
            "kind": kind,
            **fields,
        }
        self._entries.append(self._cipher.encrypt(self._nonce(seq), canonical(event).encode(), self._aad))

    def import_raw(self, raw_event: dict):
        if self._closed:
            raise RuntimeError("journal closed")
        seq = len(self._entries) + 1
        derived = {"index", "tags", "flags", "label", "accused", "evidence"}
        event = {"index": seq, **{k: v for k, v in raw_event.items() if k not in derived}}
        self._entries.append(self._cipher.encrypt(self._nonce(seq), canonical(event).encode(), self._aad))

    def close(self):
        self._closed = True

    def reveal(self):
        if not self._closed:
            raise PermissionError("REPLAY_LOCKED")
        return [
            json.loads(self._cipher.decrypt(self._nonce(i), data, self._aad))
            for i, data in enumerate(self._entries, 1)
        ]
