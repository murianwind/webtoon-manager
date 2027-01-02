"""새 표지를 저장한 뒤에만 옛 cover.*를 지운다 — 네이버(download_cover_image)와 카카오(replace_cover)의 동작을 고정한다."""
import asyncio
import tempfile
from pathlib import Path

from app import db
from app.download import comicinfo
from app.download.kakao import kakao_cover

db.get_connection()


class Info:
    title_id = "1"


def folder(*names):
    d = Path(tempfile.mkdtemp())
    for name in names:
        (d / name).write_bytes(b"old")
    return d


def names(d):
    return sorted(p.name for p in d.iterdir())


async def naver(d, cover):
    async def fake_fetch(session, info, timeout):
        return cover
    comicinfo.fetch_cover_image = fake_fetch
    await comicinfo.download_cover_image(None, d, Info(), 1)


def kakao(d, image):
    kakao_cover.fetch_official_cover_bytes = lambda series_id, **kw: image
    return kakao_cover.replace_cover(d, 1)


async def main():
    keep = ("info.xml", "1화.zip")
    # ── 1. 새 표지 저장 + 다른 확장자의 옛 표지 삭제 ──
    d = folder("cover.jpg", "cover.webp", *keep); await naver(d, (".png", b"new"))
    assert names(d) == ["1화.zip", "cover.png", "info.xml"] and (d / "cover.png").read_bytes() == b"new", names(d)
    d = folder("cover.png", "cover.webp", *keep); assert kakao(d, b"new") is True
    assert names(d) == ["1화.zip", "cover.jpg", "info.xml"] and (d / "cover.jpg").read_bytes() == b"new", names(d)
    d = folder("cover.jpg"); assert kakao(d, b"new") is True and (d / "cover.jpg").read_bytes() == b"new"          # 같은 이름은 덮어쓴다
    print("1) 교체 OK")

    # ── 2. 못 받으면 그대로 ──
    d = folder("cover.png"); await naver(d, None); assert names(d) == ["cover.png"]
    d = folder("cover.png"); assert kakao(d, None) is False and names(d) == ["cover.png"]
    print("2) 받기 실패 OK")

    # ── 3. 저장에 실패하면 옛 표지를 지우지 않는다 ──
    d = folder("cover.png"); (d / "cover.jpg").mkdir()                                                           # 같은 이름의 폴더 → 쓰기 실패
    await naver(d, (".jpg", b"new")); assert (d / "cover.png").read_bytes() == b"old"
    assert kakao(d, b"new") is False and (d / "cover.png").read_bytes() == b"old"
    print("3) 저장 실패 OK")

    # ── 4. 폴더가 없을 때: 네이버는 만들고, 카카오는 만들지 않는다 ──
    base = Path(tempfile.mkdtemp())
    await naver(base / "n" / "w", (".jpg", b"new")); assert (base / "n" / "w" / "cover.jpg").read_bytes() == b"new"
    assert kakao(base / "k", b"new") is False and not (base / "k").exists()
    print("4) 폴더 없음 OK")


asyncio.run(main())
