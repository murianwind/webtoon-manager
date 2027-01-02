"""카카오페이지 이미지 암호화 — 증상: 받은 회차 zip 안의 001.jpg…가 JPEG가 아니라 암호화된 데이터라 이미지 뷰어에서 깨진다.
원인: 카카오가 이미지를 암호화해 내려주기 시작했다(viewer/data의 imageDownloadData.isEncrypted=true, 이미지마다 decryptKey).
브라우저 뷰어는 AES-GCM으로 풀어서 보여 주는데(키=decryptKey를 base64url로 푼 16바이트, 받은 데이터의 앞 12바이트=IV, 나머지=암호문+태그),
앱은 받은 바이트를 그대로 저장했다. 실제 사례: 0068_던전리셋_68화.zip(93장, 전부 복호화하면 정상 JPEG)."""
import asyncio
import base64
import io
import os
import tempfile
import zipfile
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from PIL import Image

from app import db, repository
from app.download.kakao import engine as kp
db.get_connection()
KROOT = Path(tempfile.mkdtemp()); repository.set_setting(kp.DOWNLOAD_ROOT_SETTING_KEY, str(KROOT))


# ── 공용 가짜 HTTP / 암호화된 이미지 만들기 ──────────────────────────────
class FakeResp:
    def __init__(self, status=200, data=None, body=b"", ctype="application/json"):
        self.status, self._data, self._body = status, data, body
        self.headers = {"Content-Type": ctype}
        self.cookies = {}
    async def json(self, content_type=None): return self._data
    async def read(self): return self._body
    async def text(self, errors="strict"): return ""
    async def __aenter__(self): return self
    async def __aexit__(self, *a): return False


class FakeSession:
    def __init__(self, handler): self.handler, self.calls = handler, []
    def get(self, url, params=None, headers=None, timeout=None):
        url = str(url); self.calls.append(("GET", url)); return self.handler("GET", url, dict(params or {}))
    def post(self, url, data=None, headers=None, timeout=None):
        url = str(url); self.calls.append(("POST", url)); return self.handler("POST", url, dict(data or {}))


async def _nosleep(x): return None
asyncio.sleep = _nosleep  # 재시도 대기 생략


def jpeg(color) -> bytes:
    buffer = io.BytesIO(); Image.new("RGB", (8, 6), color).save(buffer, "JPEG"); return buffer.getvalue()


def make_key() -> str:
    return base64.urlsafe_b64encode(os.urandom(16)).decode().rstrip("=")  # 카카오가 주는 decryptKey 모양: 패딩 없는 base64url 22글자


def encrypt(plain: bytes, key: str) -> bytes:
    iv = os.urandom(12)
    return iv + AESGCM(base64.urlsafe_b64decode(key + "=" * ((4 - len(key) % 4) % 4))).encrypt(iv, plain, None)


def is_jpeg(data: bytes) -> bool:
    try:
        Image.open(io.BytesIO(data)).load(); return data.startswith(b"\xff\xd8")
    except Exception:
        return False


COOKIES = {"_kau": "a", "_kawlt": "b"}
PLAIN = [jpeg((200, 10, 10)), jpeg((10, 200, 10)), jpeg((10, 10, 200))]
KEYS = [make_key() for _ in PLAIN]
URLS = [f"https://page-edge.kakao.com/sdownload/resource?kid=v2.img{n}&filename=f{n}" for n in range(3)]


def viewer_json(encrypted=True, keys=KEYS):
    files = []
    for n, url in enumerate(URLS, 1):
        f = {"no": n, "size": 1, "secureUrl": url, "width": 8, "height": 6}
        if keys is not None: f["decryptKey"] = keys[n - 1]
        files.append(f)
    idd = {"files": files, "totalCount": len(files)}
    if encrypted is not None: idd["isEncrypted"] = encrypted
    return {"result_code": 0, "item": {}, "viewer_data": {"imageDownloadData": idd}}


def handler_for(body_of, viewer):
    def handler(method, url, params):
        if "viewer/data" in url: return FakeResp(200, viewer)
        if "viewer/last_page" in url: return FakeResp(200, {"result_code": 0})
        if "page-edge.kakao.com" in url: return FakeResp(200, body=body_of(URLS.index(url)), ctype="application/octet-stream")
        raise AssertionError(url)
    return handler


def new_client(body_of, viewer):
    return kp.KakaoPageClient(FakeSession(handler_for(body_of, viewer)), dict(COOKIES), 10)


async def run():
    # ═══ 시나리오 1: 암호화된 이미지는 받자마자 풀어서 돌려준다(예전: 암호문 그대로 → 깨진 이미지) ═══
    client = new_client(lambda i: encrypt(PLAIN[i], KEYS[i]), viewer_json())
    urls = await client.viewer_image_urls(1, 2)
    assert urls == URLS, urls
    got = [await client.download_image(u) for u in urls]
    assert all(g is not None for g in got), "암호화된 이미지를 받지 못함"
    assert [g[0] for g in got] == PLAIN, "복호화한 바이트가 원본 JPEG와 다름"
    assert all(is_jpeg(g[0]) for g in got)
    print("1) 암호화된 이미지 → 복호화한 JPEG OK")

    # ═══ 시나리오 2: 암호화가 없는 응답(예전 방식)은 그대로 — 건드리지 않는다 ═══
    client = new_client(lambda i: PLAIN[i], viewer_json(encrypted=None, keys=None))
    urls = await client.viewer_image_urls(1, 2)
    got = [await client.download_image(u) for u in urls]
    assert [g[0] for g in got] == PLAIN
    client = new_client(lambda i: PLAIN[i], viewer_json(encrypted=False, keys=KEYS))   # isEncrypted=false면 키가 있어도 풀지 않는다
    urls = await client.viewer_image_urls(1, 2)
    assert [(await client.download_image(u))[0] for u in urls] == PLAIN
    print("2) 암호화 없는 응답은 그대로 OK")

    # ═══ 시나리오 3: 풀 수 없으면(키 없음 / 키가 틀림 / 데이터가 짧음) 깨진 이미지를 돌려주지 않고 실패 + 원인을 남긴다 ═══
    for label, viewer, body_of in [
        ("키 없음", viewer_json(keys=None), lambda i: encrypt(PLAIN[i], KEYS[i])),
        ("키가 틀림", viewer_json(keys=[make_key() for _ in PLAIN]), lambda i: encrypt(PLAIN[i], KEYS[i])),
        ("데이터가 너무 짧음", viewer_json(), lambda i: b"short"),
    ]:
        client = new_client(body_of, viewer)
        urls = await client.viewer_image_urls(1, 2)
        assert await client.download_image(urls[0]) is None, label
        assert client.last_failure and "복호화" in client.last_failure, (label, client.last_failure)
    print("3) 풀 수 없으면 실패 + 원인 기록 OK (키 없음, 키 틀림, 짧은 데이터)")

    # ═══ 시나리오 4: 회차 저장(download_episode) — zip 안 이미지가 전부 열리는 JPEG이다(증상 그대로 재현) ═══
    episode = kp.Episode(product_id=2, title="던전리셋_68화", number=68, subtitle="68화", is_free=False, accessible=True, page_count=3, hidden=False)
    client = new_client(lambda i: encrypt(PLAIN[i], KEYS[i]), viewer_json())
    folder = KROOT / "던전 리셋"
    saved = await kp.runner.download_episode(client, 1, episode, folder)
    assert saved is not None and saved.name == "0068_68화.zip", saved
    with zipfile.ZipFile(saved) as archive:
        names = archive.namelist()
        assert names == ["001.jpg", "002.jpg", "003.jpg"], names
        assert all(is_jpeg(archive.read(n)) for n in names), "zip 안 이미지가 열리는 JPEG가 아님(암호화된 채 저장)"
    print("4) 회차 zip 안의 이미지가 전부 정상 JPEG OK")

    # ═══ 시나리오 5: 하나라도 못 풀면 그 회차는 실패 — 깨진 zip을 남기지 않고, "받은 회차"로 기록하지도 않는다 ═══
    other = KROOT / "다른 작품"
    bad_viewer = viewer_json(keys=[KEYS[0], make_key(), KEYS[2]])
    client = new_client(lambda i: encrypt(PLAIN[i], KEYS[i]), bad_viewer)
    assert await kp.runner.download_episode(client, 2, episode, other) is None
    assert not other.exists() or not any(other.iterdir()), list(other.iterdir())
    assert 68 not in (repository.get_kakao_downloaded_numbers(2) or set()), "깨진 회차가 받은 회차로 기록됨"
    assert client.last_failure and "복호화" in client.last_failure, client.last_failure
    print("5) 못 풀면 회차 실패 — zip도 기록도 남기지 않음 OK")


    # ═══ 시나리오 6: 다시 받아도 결과가 같은 키 문제는 재시도·대기 없이 바로 실패, 데이터 문제(손상 가능)는 재시도한다 ═══
    def image_fetches(c): return sum(1 for m, u in c._session.calls if "page-edge.kakao.com" in u)
    client = new_client(lambda i: encrypt(PLAIN[i], KEYS[i]), viewer_json(keys=None))
    urls = await client.viewer_image_urls(1, 2)
    assert await client.download_image(urls[0]) is None and image_fetches(client) == 1, f"키 없음인데 {image_fetches(client)}번 받음"
    client = new_client(lambda i: encrypt(PLAIN[i], KEYS[i]), viewer_json(keys=["!!!"] * 3))
    urls = await client.viewer_image_urls(1, 2)
    assert await client.download_image(urls[0]) is None and image_fetches(client) == 1, "키 형식 오류인데 재시도함"
    client = new_client(lambda i: b"x" * 64, viewer_json())
    urls = await client.viewer_image_urls(1, 2)
    assert await client.download_image(urls[0]) is None and image_fetches(client) > 1, "손상 가능한 데이터는 다시 받아 봐야 함"
    print("6) 키 문제는 재시도 없이 실패, 데이터 문제는 재시도 OK")

    # ═══ 시나리오 7: 같은 주소가 처음엔 암호화, 다음 목록 조회에서는 암호화 없음으로 오면 이전 키로 풀려 하지 않는다 ═══
    encrypted_first = {"on": True}
    def body_of(i): return encrypt(PLAIN[i], KEYS[i]) if encrypted_first["on"] else PLAIN[i]
    def viewer_now(): return viewer_json() if encrypted_first["on"] else viewer_json(encrypted=False, keys=None)
    def handler(method, url, params):
        if "viewer/data" in url: return FakeResp(200, viewer_now())
        if "page-edge.kakao.com" in url: return FakeResp(200, body=body_of(URLS.index(url)), ctype="application/octet-stream")
        raise AssertionError(url)
    client = kp.KakaoPageClient(FakeSession(handler), dict(COOKIES), 10)
    urls = await client.viewer_image_urls(1, 2)
    assert (await client.download_image(urls[0]))[0] == PLAIN[0]
    encrypted_first["on"] = False
    urls = await client.viewer_image_urls(1, 2)
    got = await client.download_image(urls[0])
    assert got is not None and got[0] == PLAIN[0], "비암호화로 바뀐 주소에 이전 키를 적용함"
    assert len(client._encrypted_image_keys) == 0, "키 맵이 새 목록 기준으로 갱신되지 않음"
    print("7) 목록 조회마다 키 맵 갱신 OK (옛 키 잔존 없음)")

    # ═══ 시나리오 8: 키 길이 24·32바이트(AES-192/256)도 풀린다 ═══
    from app.download.kakao.engine.image_decrypt import decrypt_image
    for size in (16, 24, 32):
        key = base64.urlsafe_b64encode(os.urandom(size)).decode().rstrip("=")
        assert decrypt_image(encrypt(PLAIN[0], key), key) == PLAIN[0], size
    print("8) 키 길이 16/24/32바이트 OK")


asyncio.run(run())
print("\n전부 통과")
