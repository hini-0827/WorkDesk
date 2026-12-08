"""개인정보(주민등록번호) 암호화.

- 프로그램 시작 시 입력한 비밀번호에서 scrypt로 256비트 키를 만든다.
- 키는 메모리에만 존재하고 디스크에는 저장하지 않는다.
- 각 값은 AES-256-GCM으로 암호화한다 (값마다 임의 nonce, 위변조 검출 포함).
"""
from __future__ import annotations

import base64
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

KDF_N = 2 ** 15
KDF_R = 8
KDF_P = 1
_VERIFY_PLAINTEXT = b"workdesk-password-check-v1"
_PREFIX = "v1:"


class DecryptError(Exception):
    pass


def new_salt() -> bytes:
    return os.urandom(16)


def derive_key(password: str, salt: bytes, n: int = KDF_N, r: int = KDF_R, p: int = KDF_P) -> bytes:
    kdf = Scrypt(salt=salt, length=32, n=n, r=r, p=p)
    return kdf.derive(password.encode("utf-8"))


class FieldCipher:
    def __init__(self, key: bytes):
        if len(key) != 32:
            raise ValueError("key must be 32 bytes")
        self._aes = AESGCM(key)

    def encrypt(self, plaintext: str, aad: bytes = b"field") -> str:
        nonce = os.urandom(12)
        ct = self._aes.encrypt(nonce, plaintext.encode("utf-8"), aad)
        return _PREFIX + base64.b64encode(nonce + ct).decode("ascii")

    def decrypt(self, token: str, aad: bytes = b"field") -> str:
        if not token or not token.startswith(_PREFIX):
            raise DecryptError("암호화 형식이 올바르지 않습니다.")
        raw = base64.b64decode(token[len(_PREFIX):])
        try:
            pt = self._aes.decrypt(raw[:12], raw[12:], aad)
        except InvalidTag as e:
            raise DecryptError("복호화에 실패했습니다.") from e
        return pt.decode("utf-8")

    def make_verifier(self) -> str:
        return self.encrypt(_VERIFY_PLAINTEXT.decode(), aad=b"verify")

    def check_verifier(self, token: str) -> bool:
        try:
            return self.decrypt(token, aad=b"verify") == _VERIFY_PLAINTEXT.decode()
        except DecryptError:
            return False
