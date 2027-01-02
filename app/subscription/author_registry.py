"""관심 작가 목록(watched_authors)에 작가를 올리는 처리 — 네이버와 카카오가 같이 쓴다."""

from app import repository


def register_authors(authors: list[tuple[str, str]], enabled: bool, platform: str = "naver") -> list[tuple[str, str]]:
    """(id, 이름) 작가들을 관심 작가에 올리고 (보일 이름, 상태)를 같은 순서로 돌려준다. 카카오는 이름이 id다."""
    return [(name or author_id, repository.upsert_watched_author(author_id, name, enabled, platform)) for author_id, name in authors]
