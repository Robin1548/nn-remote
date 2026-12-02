"""NNP2 控制通道的 AEAD 与重放窗口。

RustDesk 的 ``hbb_common::tcp::Encrypt`` 用 libsodium secretbox + 递增 sequence nonce；
这里用 Android 标准 JCA 也支持的 AES-256-GCM 做等价实现：

* 每条连接（sid）由 ``token + sid`` 派生独立 32 字节 key；
* nonce = 8 字节 0 + 4 字节大端 sequence；
* 28 字节 CTRL 头作为 AAD，防止篡改 need_ack / seq / sid。
"""
from __future__ import annotations

import hashlib
import struct
from typing import Optional

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_DOMAIN = b"nnp2-ctrl-v1:"
NONCE_BYTES = 12
TAG_BYTES = 16


def derive_key(token: str, sid: bytes) -> bytes:
    """Per-session key. Android uses MessageDigest with the exact same byte stream."""
    h = hashlib.sha256()
    h.update(_DOMAIN)
    h.update((token or "").encode("utf-8"))
    h.update(sid)
    return h.digest()


def nonce_for(seq: int) -> bytes:
    return b"\x00" * 8 + struct.pack("!I", int(seq) & 0xFFFFFFFF)


def encrypt(key: bytes, seq: int, aad: bytes, plaintext: bytes) -> bytes:
    return AESGCM(key).encrypt(nonce_for(seq), plaintext, aad)


def decrypt(key: bytes, seq: int, aad: bytes, ciphertext: bytes) -> Optional[bytes]:
    try:
        return AESGCM(key).decrypt(nonce_for(seq), ciphertext, aad)
    except Exception:
        return None


class ReplayWindow:
    """Sliding window that still allows need_ack retransmissions."""

    __slots__ = ("bits", "max_seq", "window", "mask")

    def __init__(self, bits: int = 1024):
        self.bits = bits
        self.max_seq = 0
        self.window = 0
        self.mask = (1 << bits) - 1

    def accept(self, seq: int, allow_duplicate: bool = False) -> bool:
        seq = int(seq)
        if seq <= 0:
            return False
        if seq > self.max_seq:
            shift = seq - self.max_seq
            if shift >= self.bits:
                self.window = 1
            else:
                self.window = ((self.window << shift) | 1) & self.mask
            self.max_seq = seq
            return True
        diff = self.max_seq - seq
        if diff >= self.bits:
            return False
        bit = 1 << diff
        if self.window & bit:
            return allow_duplicate
        self.window |= bit
        return True
