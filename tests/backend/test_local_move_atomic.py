"""다른 볼륨의 로컬 보관 폴더로 옮기다 중단돼도 잘린 ZIP이 최종 이름으로 남지 않는다(#101). 임시 이름(.part)으로 복사하고 크기를 확인한 뒤에 바꾼다."""
import errno
import os
import shutil
import tempfile
from pathlib import Path

from app import db
db.get_connection()
from app.archiver import folder_archive, transfer

real_rename, real_replace, real_copyfile = os.rename, os.replace, shutil.copyfile


def cross_device(real):
    def fn(src, dst, *a, **k):
        if not str(src).endswith(".part"):  # 임시 파일 → 최종 이름은 같은 폴더라 성공한다
            raise OSError(errno.EXDEV, "cross-device")
        return real(src, dst, *a, **k)
    return fn


os.rename, os.replace = cross_device(real_rename), cross_device(real_replace)

error: list = []


def interrupted_copy(src, dst, *a, **k):
    Path(dst).write_bytes(Path(src).read_bytes()[:3])
    raise error[0]


def short_copy(src, dst, *a, **k):
    Path(dst).write_bytes(Path(src).read_bytes()[:3])
    return dst


def move_title(src_dir, dest_dir):
    transfer.move_file_with_conflict_policy(src_dir / "1.zip", dest_dir, "skip")


def move_bulk(src_dir, dest_dir):
    folder_archive._bulk_move_single_file(src_kind="local", src_ctx=src_dir, dest_kind="local", dest_ctx=dest_dir,
                                          rel_path="1.zip", final_rel="1.zip", rclone_config_path="")


def move_metadata(src_dir, dest_dir):
    transfer._archive_metadata_files_local([src_dir / "1.zip"], dest_dir, keep_last=False)


def fresh():
    base = Path(tempfile.mkdtemp())
    src, dest = base / "src", base / "dest"
    src.mkdir(); dest.mkdir()
    (src / "1.zip").write_bytes(b"0123456789")
    return src, dest


for move in (move_title, move_bulk, move_metadata):
    # Scenario 1: 디스크 부족(OSError) / 컨테이너 종료(BaseException) / 조용히 덜 복사됨 — 목적지에는 아무것도, 원본은 그대로
    for failure, copy in ((OSError(errno.ENOSPC, "no space"), interrupted_copy), (KeyboardInterrupt(), interrupted_copy), (None, short_copy)):
        src, dest = fresh()
        error[:] = [failure]
        shutil.copyfile = copy
        try:
            move(src, dest)
        except (OSError, KeyboardInterrupt):
            pass
        assert not (dest / "1.zip").exists(), (move.__name__, failure, "잘린 파일이 최종 이름으로 남음")
        assert (src / "1.zip").read_bytes() == b"0123456789", (move.__name__, failure)
        assert list(dest.iterdir()) == [], (move.__name__, failure, list(dest.iterdir()))
    # Scenario 2: 정상 복사면 최종 이름에 온전히 있고 원본은 지워진다
    src, dest = fresh()
    shutil.copyfile = real_copyfile
    move(src, dest)
    assert (dest / "1.zip").read_bytes() == b"0123456789" and not (src / "1.zip").exists(), move.__name__
    assert [p.name for p in dest.iterdir()] == ["1.zip"], list(dest.iterdir())
    print(move.__name__, "OK")
print("ALL OK")
