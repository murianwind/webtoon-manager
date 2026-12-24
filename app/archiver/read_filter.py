"""웹툰 뷰어의 읽음 기록으로 아카이빙할 회차를 고른다 — 순수 함수라 뷰어 통신과 파일 이동 어느 쪽도 모른다."""
from __future__ import annotations

from pathlib import Path
from typing import Literal, NamedTuple


class ReadStop(NamedTuple):
    """고르기를 멈춘 회차와 이유 — unread: 아직 안 읽음, next_missing: 바로 다음 회차(number + 1)를 아직 받지 않음(폴더에도 없고 옮긴 적도 없음)."""
    number: int
    reason: Literal["unread", "next_missing"]


def select_contiguous_read(
    files: list[tuple[int, Path]], read_numbers: frozenset[int], moved_numbers: frozenset[int] = frozenset(),
) -> tuple[list[tuple[int, Path]], ReadStop | None]:
    """앞 회차부터 차례로 보며 옮길 회차를 고른다 — 읽은 N화는 N+1화를 받았을 때만 고르고, 처음 안 읽은 회차나 다음 회차를 아직 못 받은 곳에서 멈춘다.
    "받았다"는 다운로드 폴더에 있거나 이미 보관 폴더로 옮긴 회차(moved_numbers)다 — 옮긴 회차까지 빈 곳으로 보면 이동에 실패했거나 건너뛴 회차,
    예전 규칙이 남긴 폴더에서 영영 멈춘다. 못 받은 회차 앞에서 멈추므로 그 회차가 나중에 받아져도 폴더에서 이어 읽을 수 있고, 뒤 회차가 앞 회차보다
    먼저 옮겨지지 않는다. 마지막 회차는 다음 회차가 없어서 언제나 남는다. files는 다운로드 폴더의 (회차 번호, 파일) 전체 목록이다(남길 파일 포함)."""
    in_folder = {num for num, _path in files}
    received = in_folder | moved_numbers
    selected: list[tuple[int, Path]] = []
    for num in sorted(in_folder):
        if num not in read_numbers:
            return selected, ReadStop(num, "unread")
        if num + 1 not in received:
            return selected, ReadStop(num, "next_missing")
        selected.extend(pair for pair in files if pair[0] == num)
    return selected, None


def all_read(files: list[tuple[int, Path]], read_numbers: frozenset[int]) -> bool:
    """다운로드 폴더에 회차가 있고 그 회차가 전부 뷰어에서 읽음이면 True — 폴더가 비어 있으면 옮길 것이 없으므로 False."""
    return bool(files) and all(num in read_numbers for num, _path in files)
