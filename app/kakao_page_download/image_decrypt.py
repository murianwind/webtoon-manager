"""카카오페이지 이미지 복호화 — viewer/data가 imageDownloadData.isEncrypted=true로 내려준 이미지를 푼다.

웹 뷰어와 같은 방식이다: AES-GCM, 키는 이미지마다 오는 decryptKey(패딩 없는 base64url, 16바이트),
받은 데이터의 앞 12바이트가 IV이고 나머지가 암호문+인증 태그다. 키나 데이터가 맞지 않으면 DecryptError —
깨진 이미지를 조용히 저장하지 않도록 호출부가 그 이미지를 받기 실패로 다룬다."""
from __future__ import annotations

import base64
import binascii

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_IV_BYTES = 12
_GCM_TAG_BYTES = 16


class DecryptError(Exception):
    """키가 없거나 형식이 맞지 않거나, 데이터가 이 키로 풀리지 않는다.
    retryable: 다시 받으면 결과가 달라질 수 있는가 — 키 문제는 다시 받아도 같고, 데이터 문제(짧거나 인증 실패)는 받다가 끊긴 경우일 수 있다."""

    def __init__(self, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


def decrypt_image(data: bytes, decrypt_key: str | None) -> bytes:
    if not decrypt_key:
        raise DecryptError("복호화 키가 없습니다")
    try:
        key = base64.urlsafe_b64decode(decrypt_key + "=" * (-len(decrypt_key) % 4))
    except (binascii.Error, ValueError) as e:
        raise DecryptError("복호화 키 형식이 맞지 않습니다") from e
    if len(key) not in (16, 24, 32):
        raise DecryptError(f"복호화 키 길이가 맞지 않습니다({len(key)}바이트)")
    if len(data) < _IV_BYTES + _GCM_TAG_BYTES:
        raise DecryptError("받은 데이터가 너무 짧습니다", retryable=True)
    try:
        return AESGCM(key).decrypt(data[:_IV_BYTES], data[_IV_BYTES:], None)
    except InvalidTag as e:
        raise DecryptError("키가 맞지 않거나 데이터가 손상되었습니다", retryable=True) from e
