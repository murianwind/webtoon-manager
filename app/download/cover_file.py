"""표지 파일 저장 규칙 — 네이버와 카카오가 같이 쓴다."""

from pathlib import Path


def save_cover(webtoon_dir: Path, ext: str, image: bytes) -> None:
    """webtoon_dir/cover{ext}를 저장한다. 확장자가 다른 옛 커버가 남아 cover.*가 둘 이상 되지 않게, 새 커버를 저장한
    뒤에만 지운다. 폴더는 만들지 않으며 저장 실패는 호출부가 처리한다."""
    new_cover = webtoon_dir / f"cover{ext}"
    new_cover.write_bytes(image)
    for old in webtoon_dir.glob("cover.*"):
        if old != new_cover:
            old.unlink(missing_ok=True)
