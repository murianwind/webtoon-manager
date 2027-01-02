"""작품(구독) 아카이빙 — 작품별 정기/수동 아카이빙.
"""

import logging
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath
from typing import Callable

from app import repository
from app.catalog import kakao_completion
from app.download.kakao import kakao_cover
from app.archiver import rclone_client
from app.archiver import cancel
from app.archiver.episode_match import has_every_episode, names_title
from app.archiver.history_record import record_failed_move
from app.download.kakao import kakao_records
from app.core.file_utils import remove_forbidden_str
from app.core.path_guard import PathOutsideRootError

from app.archiver.folder_archive import (
    _archive_folder_target,
    folder_source_has_files,
)
from app.archiver.naming import (
    _list_episode_files_sorted,
    render_archive_filename,
)
from app.archiver.params import NO_FILE_NAME, READ_LOOKUP_FAILED_FILE, ProgressReport, TitleArchiveJob, TitleDestination
from app.archiver.read_filter import ReadStop, all_read, select_contiguous_read
from app.archiver.settings import (
    _get_effective_filename_template,
    get_conflict_policy,
)
from app.archiver.transfer import (
    _archive_metadata_files_local,
    _archive_metadata_files_rclone,
    _cleanup_empty_dirs,
    _derive_folder_display_name,
    _find_metadata_files,
    _move_episode_file,
    _local_archive_path,
    _parse_rclone_target,
    _resolve_archive_dest_rclone,
    _title_folder,
    purge_empty_zip_files_local,
    resolve_archive_dest,
)

log = logging.getLogger(__name__)

UNSUBSCRIBED_ALL_READ_TRIGGER = "unsubscribed_all_read"  # 아카이빙 이력의 구분 — 구독해제한 웹툰을 모두 읽어서 전부 옮김
UNSUBSCRIBED_FINISHED_TRIGGER = "unsubscribed_finished"  # 구독해제한 완결작의 모든 회차를 받아서 전부 옮김(뷰어 미설정)
KAKAO_TARGET_PREFIX = "kakao_"  # 카카오페이지 웹툰 대상의 id는 "kakao_<시리즈 번호>" — 네이버 title_id와 번호가 겹치지 않게

ReadNumbersProvider = Callable[[str, bool], "frozenset[int] | None"]  # (작품 제목, 카카오 여부) -> 읽은 회차 번호(조회 실패면 None)
HasEpisodes = Callable[[list], bool]  # (사이트의 회차 부제목들) -> 다운로드/보관 폴더에 모두 있는지
AllDownloadedProvider = Callable[[str, "HasEpisodes | None"], "bool | None"]  # (아카이빙 대상 id, "이 부제목들의 파일이 다 있나" — 카카오는 None) -> 사이트 회차를 모두 받았는지, 조회 실패면 None


@dataclass
class WebtoonSource:
    title: str
    writer_names: list[str]
    kakao: bool  # True면 카카오페이지 다운로드 폴더/카카오 폴더 이름 규칙을 쓴다
    status: str = ""  # 구독 상태(active/unsubscribed/excluded/unregistered) — 구독해제 웹툰이 모두 읽음이면 전부 옮기는 규칙이 쓴다
    finished: bool = False  # 완결 — 뷰어가 없을 때 구독해제 완결작을 전부 옮기는 규칙이 쓴다


def resolve_webtoon_source(title_id: str) -> "WebtoonSource | None":
    """웹툰 유형 아카이빙 대상의 id로 작품 정보를 찾는다(네이버 title_id 또는 "kakao_<번호>"). 없으면 None."""
    if title_id.startswith(KAKAO_TARGET_PREFIX):
        try:
            record = repository.get_kakao_webtoon(int(title_id[len(KAKAO_TARGET_PREFIX):]))
        except ValueError:
            return None
        if record is None:
            return None
        # {author}는 네이버처럼 "글" 작가 — 작품 정보에서 저장해 둔 글 작가를 쓰고, 아직 저장 전이면(예전에 구독만 하고 받은 적이
        # 없는 작품) 목록이 주는 작가 이름(역할 구분 없음)으로 대신한다
        names = record["writer_names"] or [n.strip() for n in (record["author_summary"] or "").split(",") if n.strip()]
        finished = record["is_finished"] or record["title_id"] in kakao_completion.completed_ids() | kakao_completion.series_finished_ids()
        return WebtoonSource(title=record["title"], writer_names=names, kakao=True, status=record["status"], finished=finished)
    wt = repository.get(title_id)
    return None if wt is None else WebtoonSource(title=wt.title, writer_names=wt.writer_names, kakao=False, status=wt.status, finished=wt.is_finished)


def _dest_settings_missing(dest_type: str, archive_root: str, rclone_config_path: str, title_id: str) -> bool:
    """목적지에 필요한 설정이 없으면 로그를 남기고 True — 그 작품은 건너뛴다."""
    if dest_type == "rclone" and not (rclone_config_path and Path(rclone_config_path).is_file()):
        log.error("rclone 목적지인데 RCLONE_CONFIG_PATH가 설정 안 되어 있어 건너뜀 (title_id=%s)", title_id)
        return True
    if dest_type == "local" and not archive_root:
        log.error("로컬 목적지인데 ARCHIVE_ROOT가 설정 안 되어 있어 건너뜀 (title_id=%s)", title_id)
        return True
    return False


def _refresh_kakao_cover_for_finish(title_dir: Path, title_name: str, progress_callback) -> None:
    """완결 처리(수동 "완결 처리로 이동"이든 구독해제 + 모두 읽음 이동이든)일 때만 — 이 폴더가 카카오페이지 작품이면(info.xml의 <Web> 태그로 판단)
    표지를 카카오페이지의 공식 표지로 새로 받아 교체한다. 실패해도 아카이빙 자체는 계속 진행한다."""
    try:
        if kakao_cover.refresh_kakao_cover_if_applicable(title_dir) and progress_callback:
            progress_callback(f"[{title_name}] 카카오 표지 갱신함")
    except Exception as e:
        log.warning("카카오 표지 갱신 중 예외 (무시하고 계속) (%s): %s", title_dir, e)


def _resolve_title_dest(dest_type: str, archive_root: str, rclone_config_path: str, title_name: str, base_path: str) -> tuple[str, str, "Path | None"]:
    """(rclone 원격 이름, rclone 목적지 경로, 로컬 목적지 폴더) — 해당하지 않는 쪽은 빈 값. 목적지 폴더를 만들고 돌려준다."""
    if dest_type == "rclone":
        dest_target = _resolve_archive_dest_rclone(rclone_config_path, title_name, base_path)
        remote, rclone_dest_path = _parse_rclone_target(dest_target)
        return remote, rclone_dest_path, None
    return "", "", resolve_archive_dest(archive_root, title_name, base_path)


def _purge_failed_leftovers(job: TitleArchiveJob, remote: str, rclone_dest_path: str, local_dest_dir: "Path | None", report: ProgressReport) -> None:
    """이동을 시작하기 전에, 이 작품의 보관 폴더에 이전 이동이 실패하고 남은 0KB .zip 찌꺼기(예: OneDrive 업로드가 401로 실패하면 남는 빈 파일, 그래서 생긴 "(2)", "(3)")를 정리한다.
    지우는 것은 크기가 정확히 0인 .zip뿐이다 — 크기가 있는 파일, 다른 종류의 파일, 로컬 원본은 건드리지 않는다. 목록을 못 읽으면 아무것도 안 지우고, 정리가 실패해도 이동은 계속한다."""
    if cancel.is_requested():
        return
    try:
        if job.dest_type == "rclone":
            removed = rclone_client.purge_empty_zip_files(job.rclone_config_path, remote, rclone_dest_path)
        else:
            removed = purge_empty_zip_files_local(local_dest_dir)
    except Exception as e:  # 정리는 덤이다 — 실패해도 이동을 막지 않는다
        log.warning("[%s] 0KB 찌꺼기 정리 중 오류(무시하고 계속): %s", job.title_name, e)
        return
    if removed:
        report.progress(f"[{job.title_name}] 이전 실패로 남은 0KB 파일 {len(removed)}개를 정리했습니다")


def _move_title_files(files: list, dest: TitleDestination, report: ProgressReport) -> int:
    """회차 zip들을 하나씩 옮기고(파일명 템플릿 적용, 충돌 정책, 이력) 옮긴 개수를 돌려준다. 한 파일이 실패해도 나머지는 계속한다."""
    moved = 0
    for index, (_num, src) in enumerate(files):
        if cancel.is_requested():  # 사용자가 중단을 눌렀다 — 지금까지 옮긴 것은 그대로 두고 남은 파일은 옮기지 않는다
            report.progress(f"[{dest.title_name}] 중단 요청으로 남은 {len(files) - index}개 파일은 옮기지 않았습니다")
            break
        try:
            dest_filename = (
                render_archive_filename(dest.template, src.name, dest.title_name, dest.writer_names, zip_path_for_page_count=src) if dest.template else None
            )
            saved_name, had_conflict = _move_episode_file(
                dest.dest_type, src, dest_filename, dest.policy, dest.rclone_config_path, dest.remote, dest.rclone_dest_path, dest.local_dest_dir
            )
            if had_conflict:
                report.conflict(dest.title_name, src.name, dest.policy)
            if saved_name is not None:
                repository.add_archive_history(dest.title_id, dest.title_name, saved_name, dest.trigger_type)
                moved += 1
                report.progress(f"[{dest.title_name}] 이동 완료: {saved_name}")
            else:
                report.progress(f"[{dest.title_name}] 건너뜀(이미 존재): {src.name}")
        except Exception as e:
            log.error("아카이빙 이동 실패 (%s): %s", src, e)
            report.progress(f"[{dest.title_name}] 이동 실패: {src.name} — {e}")
            report.failure(dest.title_name, src.name, str(e))
            record_failed_move(dest.title_id, dest.title_name, src.name, dest.trigger_type, e)
    return moved


def _kakao_series_id(title_id: str) -> int | None:
    """"kakao_<번호>" 형태의 대상 번호에서 카카오페이지 작품 번호를 꺼낸다(아니면 None)."""
    prefix = KAKAO_TARGET_PREFIX
    if not title_id.startswith(prefix):
        return None
    try:
        return int(title_id[len(prefix):])
    except ValueError:
        return None


DEST_OUTSIDE_ROOT_REASON = "보관 폴더가 보관 루트(ARCHIVE_ROOT) 밖이라 옮기지 않았습니다(아카이빙 대상의 보관 폴더를 다시 골라 주세요)"


def _archive_title(job: TitleArchiveJob, report: ProgressReport | None = None) -> int:
    """실제로 파일들을 옮기고 이력을 남긴다. 반환값은 옮긴 개수.
    job.dest_type이 'rclone'이면 로컬 shutil 대신 rclone CLI로 처리한다(Windows 마운트를
    거치지 않아서, Docker Desktop이 WinFsp 가상 드라이브를 못 읽는 문제를 우회함).

    report(선택): 파일 하나 처리할 때마다 진행 메시지를 알리고(일괄 이동과 동일한 방식 — 이 함수는
    그 메시지를 화면에 어떻게 보여줄지 모른다), 지정한 충돌/실패 목록에는 이번 파일에서 이름 충돌이
    실제로 있었거나(정책이 작동함) 이동 자체가 실패했을 때 (title_name, file_name, 상세)를 추가한다 —
    호출부(scheduler)가 실행이 다 끝난 뒤 모아서 디스코드로 알릴 때 쓴다."""
    report = report or ProgressReport()
    if _dest_settings_missing(job.dest_type, job.archive_root, job.rclone_config_path, job.title_id):
        return 0

    title_dir = _title_folder(job.download_root, job.title_name, job.kakao)
    files = _list_episode_files_sorted(title_dir)
    if job.kakao and files:
        # 옮기기 직전에 폴더의 회차(남길 파일 포함)를 받은 회차 기록에 확정한다 — 아카이빙 이력은 보관 기간이 지나면 지워지므로, 그 뒤에도 기록이 이 작품이 받은 회차를 기억하게 한다
        series_id = _kakao_series_id(job.title_id)
        if series_id is not None:
            kakao_records.remember_folder_episodes(series_id, [num for num, _path in files])
    if job.read_numbers is not None:
        last_number = files[-1][0] if files else None
        files, stop = select_contiguous_read(files, job.read_numbers, _moved_numbers(job, files))  # 다음 회차를 받았어야 옮기므로 마지막 회차는 언제나 남는다
        if stop is not None and stop.number != last_number:  # 마지막 회차에서 멈춘 것은 늘 그렇듯 보존이라 알리지 않는다
            report.progress(_read_stop_message(job.title_name, stop))
    elif job.keep_last and len(files) > 0:
        files = files[:-1]  # 마지막(가장 큰 번호)은 보존

    if not job.keep_last:
        _refresh_kakao_cover_for_finish(title_dir, job.title_name, report.progress_callback)

    metadata_files = _find_metadata_files(title_dir)
    if not files and not metadata_files:
        return 0

    template = _get_effective_filename_template(job.filename_template_preset_id)
    try:
        remote, rclone_dest_path, local_dest_dir = _resolve_title_dest(job.dest_type, job.archive_root, job.rclone_config_path, job.title_name, job.base_path)
    except PathOutsideRootError:
        # 예전에 저장된 보관 폴더가 보관 루트 밖이다 — 이 작품만 건너뛰고(실패 목록에 남긴다) 다른 대상은 계속 처리한다
        report.progress(f"[{job.title_name}] 보관 폴더가 보관 루트 밖이라 옮기지 않았습니다 — 아카이빙 대상의 보관 폴더를 다시 골라 주세요")
        report.failure(job.title_name, NO_FILE_NAME, DEST_OUTSIDE_ROOT_REASON)
        return 0
    dest = TitleDestination(
        title_id=job.title_id, title_name=job.title_name, dest_type=job.dest_type, policy=job.policy, trigger_type=job.trigger_type,
        template=template, writer_names=job.writer_names or [], rclone_config_path=job.rclone_config_path,
        remote=remote, rclone_dest_path=rclone_dest_path, local_dest_dir=local_dest_dir,
    )
    _purge_failed_leftovers(job, remote, rclone_dest_path, local_dest_dir, report)
    moved = _move_title_files(files, dest, report)
    if cancel.is_requested():
        return moved  # 중단했으면 정보 파일(info.xml 등)도 옮기지/복사하지 않는다

    if metadata_files:
        if job.dest_type == "rclone":
            _archive_metadata_files_rclone(job.rclone_config_path, metadata_files, remote, rclone_dest_path, keep_last=job.keep_last)
        else:
            _archive_metadata_files_local(metadata_files, local_dest_dir, keep_last=job.keep_last)
    return moved


def _moved_numbers(job: TitleArchiveJob, files: list[tuple[int, Path]]) -> frozenset[int]:
    """받았지만 다운로드 폴더에는 없는(이미 보관 폴더로 옮긴) 회차 번호 — 읽음 규칙이 이것을 "아직 못 받은 회차"와 구분한다.
    카카오: 파일 번호가 사이트 회차 번호라 받은 회차 기록(kakao_records, 옮기기 직전에 폴더 회차를 확정해 둔다)을 쓴다.
    네이버: zip 번호는 받은 순서대로 이어 붙는 일련번호라(zipper._next_zip_number) 폴더의 가장 큰 번호보다 작은 빈 번호는 옮겼거나 지운 흔적이다."""
    in_folder = {num for num, _path in files}
    if not in_folder:
        return frozenset()
    if job.kakao:
        series_id = _kakao_series_id(job.title_id)
        record = repository.get_kakao_downloaded_numbers(series_id) if series_id is not None else None
        return frozenset((record or set()) - in_folder)
    return frozenset(set(range(1, max(in_folder))) - in_folder)


def _read_stop_message(title_name: str, stop: ReadStop) -> str:
    """읽음 규칙으로 멈춘 곳을 알리는 로그 한 줄 — 그 회차부터 다운로드 폴더에 남는다."""
    if stop.reason == "unread":
        return f"[{title_name}] {stop.number}화를 아직 안 읽어서 {stop.number}화부터 남겨 둠"
    return f"[{title_name}] {stop.number + 1}화가 없어서 {stop.number}화부터 남겨 둠"


def _lookup_read_numbers(provider: ReadNumbersProvider | None, source, report: ProgressReport) -> tuple[bool, frozenset[int] | None]:
    """뷰어에서 이 작품의 읽은 회차를 알아낸다 → (이 작품을 이번에 건너뛸지, 읽은 회차 번호). 조회 함수가 없으면(뷰어 미설정) 거르지 않는다.
    조회 함수가 있는데 읽음 상태를 알 수 없으면(연결 실패, 작품을 못 찾음 등) **옮기지 않는다** — 예전에는 "알 수 없음"으로 보고 전부 옮겨서,
    뷰어가 잠깐 불안정한 날 안 읽은 회차까지 이동했다. 건너뛴 것은 진행 로그와 실패 목록(디스코드 알림)에 남긴다."""
    if provider is None:
        return False, None
    read_numbers = provider(source.title, source.kakao)
    if read_numbers is None:
        report.progress(f"[{source.title}] 뷰어의 읽음 상태를 확인하지 못해 이번에는 옮기지 않습니다")
        report.failure(source.title, READ_LOOKUP_FAILED_FILE, "뷰어의 읽음 상태를 확인하지 못해 옮기지 않았습니다(다음 실행에서 다시 확인합니다)")
        return True, None
    return False, read_numbers


def _target_label(target) -> str:
    """실패 목록에 보일 대상 이름 — 폴더 대상은 표시 이름, 웹툰 대상은 작품 제목(모르면 대상 id)."""
    if target.source_type == "folder":
        return target.display_name or _derive_folder_display_name(target.source_dest_type, target.source_path)
    try:
        source = resolve_webtoon_source(target.title_id)
    except Exception:
        source = None
    return source.title if source else target.title_id


def _target_crashed(name: str, error: Exception, report: ProgressReport) -> None:
    """대상 하나를 처리하다 예상하지 못한 오류(원격 폴더 생성 실패, 폴더 만들기 오류, 경로 검증 오류 등)가 났다 — 실패로 남기고 다음 대상을 계속 처리한다."""
    log.exception("아카이빙 대상 처리 중 오류 — 다음 대상으로 진행 (%s)", name)
    report.progress(f"[{name}] 처리 중 오류로 건너뜀: {error}")
    report.failure(name, NO_FILE_NAME, f"처리 중 오류: {error}")


def run_periodic_archive(
    archive_root: str, download_root: str, rclone_config_path: str = "",
    progress_callback=None, conflict_log: list | None = None, failure_log: list | None = None,
    kakao_download_root: str | None = None, read_numbers_provider: ReadNumbersProvider | None = None,
    all_downloaded_provider: AllDownloadedProvider | None = None,
) -> int:
    """지정된(enabled) 웹툰/폴더 대상 전부, 마지막 파일 보존하며 이동. 반환값은 전체 이동 개수.
    read_numbers_provider(선택): (작품 제목, 카카오 여부) -> 뷰어에서 읽은 회차 번호 집합(조회 실패면 None). 주면 웹툰 대상은
    읽은 회차만 옮기고, 읽음 상태를 알 수 없는 작품은 옮기지 않는다(폴더 대상은 뷰어 작품과 짝지을 수 없어 그대로).
    all_downloaded_provider(선택): (대상 id, 폴더의 파일 확인 함수) -> 사이트의 회차를 모두 받았는지(조회 실패면 None). 뷰어가 없을 때(read_numbers_provider 없음)
    구독해제한 완결작에만 묻는다."""
    policy = get_conflict_policy()
    total = 0
    for target in repository.list_archive_targets():
        if cancel.is_requested():
            break  # 중단 요청 — 남은 대상은 시작하지 않는다
        if not target.enabled:
            continue
        report = ProgressReport(progress_callback, conflict_log, failure_log)
        try:
            total += _periodic_archive_one(
                target, policy, archive_root, download_root, rclone_config_path, kakao_download_root, read_numbers_provider, all_downloaded_provider, report,
            )
        except Exception as e:  # 대상 하나의 오류가 뒤의 대상을 막지 않게
            _target_crashed(_target_label(target), e, report)
    return total


def _periodic_archive_one(target, policy, archive_root, download_root, rclone_config_path, kakao_download_root, read_numbers_provider, all_downloaded_provider, report: ProgressReport) -> int:
    """정기 아카이빙에서 대상 하나를 처리하고 옮긴 개수를 돌려준다."""
    if target.source_type == "folder":
        return _archive_folder_target(
            target, policy, rclone_config_path, archive_root, keep_last=True,
            progress_callback=report.progress_callback, conflict_log=report.conflict_log, failure_log=report.failure_log, trigger_type="periodic",
        )
    source = resolve_webtoon_source(target.title_id)
    if source is None:
        return 0
    skip, read_numbers = _lookup_read_numbers(read_numbers_provider, source, report)
    if skip:
        return 0
    root = (kakao_download_root or download_root) if source.kakao else download_root
    job = TitleArchiveJob(
        archive_root=archive_root, download_root=root,
        title_id=target.title_id, title_name=source.title, base_path=target.dest_base_path, policy=policy, trigger_type="periodic", keep_last=True,
        dest_type=target.dest_type, rclone_config_path=rclone_config_path, writer_names=source.writer_names,
        filename_template_preset_id=target.filename_template_preset_id, kakao=source.kakao, read_numbers=read_numbers,
    )
    if read_numbers is not None and _is_unsubscribed_all_read(source, root, read_numbers):
        return _archive_unsubscribed(job, UNSUBSCRIBED_ALL_READ_TRIGGER, "뷰어에서 모두 읽어서", report)
    if read_numbers_provider is None and _is_unsubscribed_finished_downloaded(source, job, all_downloaded_provider, report):
        return _archive_unsubscribed(job, UNSUBSCRIBED_FINISHED_TRIGGER, "완결작의 회차를 모두 받아서", report)
    return _archive_title(job, report)


def _is_unsubscribed_all_read(source: WebtoonSource, download_root: str, read_numbers: frozenset[int]) -> bool:
    """구독해제한 웹툰이고 다운로드 폴더의 모든 회차를 뷰어에서 읽었으면 True — 더 받을 회차가 없고 더 읽을 회차도 없다.
    회차 파일은 다 옮겼는데 info.xml/표지 이동만 실패해 그 파일만 남은 폴더도 True다(다음 실행에서 마무리) — 뷰어에 읽은 회차가 있을 때만:
    읽은 회차가 없으면 아직 받은 적 없는 작품이라 정보 파일만 있어도 건드리지 않는다."""
    if source.status != repository.STATUS_UNSUBSCRIBED:
        return False
    title_dir = _title_folder(download_root, source.title, source.kakao)
    files = _list_episode_files_sorted(title_dir)
    if files:
        return all_read(files, read_numbers)
    return bool(read_numbers) and _only_metadata_left(title_dir)


def _is_unsubscribed_finished_downloaded(
    source: WebtoonSource, job: TitleArchiveJob, all_downloaded_provider: AllDownloadedProvider | None, report: ProgressReport,
) -> bool:
    """구독해제한 완결작이고 사이트의 회차를 모두 받았으면 True. 옮길 것(회차 파일이나 남은 정보 파일)이 있을 때만 확인한다.
    확인하지 못하면 False — 지금까지처럼 마지막 회차를 남기고 다음 실행에서 다시 확인한다."""
    if all_downloaded_provider is None or source.status != repository.STATUS_UNSUBSCRIBED or not source.finished:
        return False
    title_dir = _title_folder(job.download_root, source.title, source.kakao)
    if not (_list_episode_files_sorted(title_dir) or _only_metadata_left(title_dir)):
        return False
    downloaded = None
    has_episodes = None if source.kakao else _episode_checker(job, title_dir)  # 카카오는 회차별 받은 기록이 있어 파일을 보지 않는다
    if source.kakao or has_episodes is not None:
        downloaded = all_downloaded_provider(job.title_id, has_episodes)
    if downloaded is None:
        report.progress(f"[{source.title}] 받은 회차를 확인하지 못해 이번에는 마지막 회차를 남깁니다")
    elif not downloaded:
        report.progress(f"[{source.title}] 받은 것으로 확인되지 않는 회차가 있어 마지막 회차를 남깁니다")
    return bool(downloaded)


def _episode_checker(job: TitleArchiveJob, title_dir: Path) -> "HasEpisodes | None":
    """다운로드 폴더와 보관 폴더의 회차 zip 이름을 읽어, 사이트의 회차가 모두 있는지 확인하는 함수를 돌려준다. 폴더 목록을 확인하지 못하면 None."""
    if _dest_settings_missing(job.dest_type, job.archive_root, job.rclone_config_path, job.title_id):
        return None
    try:
        stems = _zip_stems_local(title_dir) + _archived_zip_stems(job)
    except (OSError, rclone_client.RcloneError, PathOutsideRootError) as e:
        log.warning("[%s] 받은 회차 파일 목록을 읽지 못했습니다: %s", job.title_name, e)
        return None
    template = _get_effective_filename_template(job.filename_template_preset_id)
    return lambda subtitles: has_every_episode(subtitles, stems, job.title_name, job.writer_names, template)


def _zip_stems_local(folder: Path) -> list[str]:
    """폴더 바로 밑의 회차 zip 이름(확장자 제외) — 0KB 찌꺼기는 뺀다. 폴더가 없으면 빈 목록, 목록을 못 읽으면 OSError."""
    if not folder.exists():
        return []
    return [e.name[:-4] for e in folder.iterdir() if e.name.endswith(".zip") and e.is_file() and e.stat().st_size > 0]


def _zip_stems_rclone(config_path: str, remote: str, path: str) -> list[str]:
    try:
        sizes = rclone_client.list_top_level_file_sizes(config_path, remote, path)
    except rclone_client.RcloneNotFoundError:
        return []
    return [name[:-4] for name, size in sizes.items() if name.endswith(".zip") and size != 0]


def _archived_zip_stems(job: TitleArchiveJob) -> list[str]:
    """이 작품이 옮겨졌을 수 있는 보관 폴더의 회차 zip 이름 — 작품별 하위 폴더와 그 위 폴더를 모두 본다(함께 쓰던 대상 수가 바뀌면 저장 위치가 달라진다).
    위 폴더는 다른 작품의 파일이 섞일 수 있어 이름에 작품 제목이 든 것만 본다(폴더 이름이 작품 폴더 이름과 같은 전용 폴더는 전부 본다). 폴더를 만들지 않는다."""
    folder_name = remove_forbidden_str(job.title_name)
    if job.dest_type == "rclone":
        remote, path = _parse_rclone_target(job.base_path)
        subfolder = f"{path}/{folder_name}" if path else folder_name
        shared = _zip_stems_rclone(job.rclone_config_path, remote, path)
        own = _zip_stems_rclone(job.rclone_config_path, remote, subfolder)
    else:
        base = _local_archive_path(job.archive_root, job.base_path)
        shared = _zip_stems_local(base)
        own = _zip_stems_local(base / folder_name)
    if PurePosixPath(job.base_path.partition(":")[2] if job.dest_type == "rclone" else job.base_path).name == folder_name:
        return own + shared
    return own + [stem for stem in shared if names_title(stem, job.title_name)]


def _only_metadata_left(title_dir: Path) -> bool:
    """폴더에 info.xml/표지(cover.*)만 있으면 True. 목록을 직접 읽는다 — `_list_episode_files_sorted`는 목록 조회가 실패해도 빈 목록을 돌려줘서, 그 결과만 믿으면
    조회가 잠깐 실패한 날 안 읽은 회차가 든 폴더를 "회차 없음"으로 보고 전부 옮길 수 있다. 조회 실패, 폴더 없음, 그 밖의 파일이 있으면 False."""
    try:
        names = [entry.name for entry in title_dir.iterdir()]
    except OSError:
        return False
    return bool(names) and all(name == "info.xml" or name.startswith("cover.") for name in names)


def _archive_unsubscribed(job: TitleArchiveJob, trigger_type: str, why: str, report: ProgressReport) -> int:
    """구독해제 + 모두 읽음(또는 완결 + 모두 받음) — 완결 처리와 같다: 마지막 회차까지 전부 옮기고, 폴더를 정리하고, 문제없이 끝났으면 아카이빙 대상 설정을 삭제한다.
    이번 작품의 실패만 따로 모아(문제없이 끝났는지 판단) 호출부의 실패 목록에도 그대로 전달한다."""
    own_failures: list = []
    own_report = ProgressReport(report.progress_callback, report.conflict_log, own_failures)
    report.progress(f"[{job.title_name}] 구독해제 상태이고 {why} 마지막 회차까지 전부 옮깁니다")
    try:
        moved = _archive_title(replace(job, trigger_type=trigger_type, keep_last=False, read_numbers=None), own_report)
    finally:
        if report.failure_log is not None:
            report.failure_log.extend(own_failures)
    if not cancel.is_requested():  # 중단했으면 남은 파일이 다음 실행에서 이어서 옮겨지도록 정리·설정 삭제를 하지 않는다
        _settle_full_move(_title_folder(job.download_root, job.title_name, job.kakao), job.title_id, job.title_name, own_failures, report)
    return moved


def manual_archive_now(
    archive_root: str, download_root: str, title_ids: list[str], rclone_config_path: str = "",
    progress_callback=None, full_move: bool = False, kakao_download_root: str | None = None,
    read_numbers_provider: ReadNumbersProvider | None = None, failure_log: list | None = None,
) -> int:
    """수동 실행 — 기본은 지정된 것과 동일 규칙(마지막 파일 보존, 뷰어가 설정돼 있으면 읽은 회차만 — read_numbers_provider, 읽음 상태를 알 수 없는 작품은 옮기지 않음).
    완결 처리(full_move)와 폴더 대상은 읽음 상태를 보지 않는다.
    full_move=True면 마지막 파일까지 전부 옮기고, 다 옮긴 뒤
    다운로드 폴더가 비면 그 폴더도 정리한다 — "안 읽은 회차까지 바로 정리하고 싶은"
    웹툰을 그때그때 수동으로 완전히 정리하고 싶을 때 쓰는 용도라, 연재 중인 웹툰에도
    (사용자 책임 하에) 쓸 수 있게 굳이 is_finished 여부를 확인하지 않는다 — 대신 화면
    쪽에서 체크박스 + 재확인으로 실수를 막는다. title_ids에는 웹툰 title_id와
    폴더 대상의 합성 id(folder_로 시작)가 섞여서 올 수 있다. failure_log(선택)에는 이동 실패가 (작품, 파일, 사유)로 쌓여, 호출부가 실행 결과를 정한다."""
    policy = get_conflict_policy()
    trigger_type = "manual_finish" if full_move else "manual"
    total = 0
    for title_id in title_ids:
        if cancel.is_requested():
            break  # 중단 요청 — 남은 대상은 시작하지 않는다
        target = repository.get_archive_target(title_id)
        if target is None:
            continue
        own_failures: list = []
        report = ProgressReport(progress_callback, None, own_failures)
        try:
            total += _manual_archive_one(
                target, policy, trigger_type, full_move, archive_root, download_root, rclone_config_path, kakao_download_root, read_numbers_provider, report,
            )
        except Exception as e:  # 대상 하나의 오류가 뒤의 대상을 막지 않게(이 대상은 삭제하지 않고 남긴다)
            _target_crashed(_target_label(target), e, report)
        if failure_log is not None:
            failure_log.extend(own_failures)
    return total


def _manual_archive_one(
    target, policy: str, trigger_type: str, full_move: bool, archive_root: str, download_root: str, rclone_config_path: str,
    kakao_download_root: str | None, read_numbers_provider: ReadNumbersProvider | None, report: ProgressReport,
) -> int:
    """수동 실행에서 대상 하나를 처리하고 옮긴 개수를 돌려준다. 완결 처리(full_move)가 문제없이 끝났으면 대상을 삭제한다 — 중단했거나 실패했거나 원본에 파일이 남았으면 남긴다."""
    title_id = target.title_id
    if target.source_type == "folder":
        display_name = target.display_name or title_id
        moved = _archive_folder_target(
            target, policy, rclone_config_path, archive_root, keep_last=not full_move,
            progress_callback=report.progress_callback, failure_log=report.failure_log, trigger_type=trigger_type,
        )
        if full_move:
            _finish_folder_full_move(target, title_id, display_name, rclone_config_path, archive_root, report)
        return moved
    source = resolve_webtoon_source(title_id)
    if source is None:
        return 0
    root = (kakao_download_root or download_root) if source.kakao else download_root
    skip, read_numbers = _lookup_read_numbers(None if full_move else read_numbers_provider, source, report)
    if skip:
        return 0
    moved = _archive_title(
        TitleArchiveJob(
            archive_root=archive_root, download_root=root, title_id=title_id, title_name=source.title, base_path=target.dest_base_path,
            policy=policy, trigger_type=trigger_type, keep_last=not full_move, dest_type=target.dest_type, rclone_config_path=rclone_config_path,
            writer_names=source.writer_names, filename_template_preset_id=target.filename_template_preset_id, kakao=source.kakao, read_numbers=read_numbers,
        ),
        report,
    )
    if full_move and not cancel.is_requested():
        title_dir = _title_folder(root, source.title, source.kakao)
        _cleanup_empty_dirs(title_dir)
        report.progress(f"[{source.title}] 완결 처리 — 다운로드 폴더 정리 확인")
        _delete_target_after_full_move(title_id, source.title, not report.failure_log and not title_dir.exists(), report)
    return moved


def _finish_folder_full_move(target, title_id: str, display_name: str, rclone_config_path: str, archive_root: str, report: ProgressReport) -> None:
    """폴더 대상 완결 이동 뒤 — 실패·중단이 없고 원본이 비었을 때만 대상을 지운다. 남길 때는 이유를 로그에 남긴다."""
    if report.failure_log or cancel.is_requested():
        _delete_target_after_full_move(title_id, display_name, False, report)
        return
    remaining = folder_source_has_files(target, rclone_config_path, archive_root)
    if remaining is True:
        report.progress(f"[{display_name}] 원본에 파일이 남아 있어 아카이빙 대상을 남겨 둡니다 — 보관 폴더에 같은 이름이 있어 건너뛴 파일이면 직접 확인해 주세요")
    elif remaining is None:
        report.progress(f"[{display_name}] 원본 폴더 목록을 확인하지 못해 아카이빙 대상을 남겨 둡니다")
    _delete_target_after_full_move(title_id, display_name, remaining is False, report)


def _delete_target_after_full_move(title_id: str, title_name: str, completed: bool, report: ProgressReport) -> None:
    """완결 전체 이동이 문제없이 끝났으면(실패가 없고 원본 쪽이 정리됨) 그 대상의 아카이빙 설정을 삭제한다 — 더 옮길 게 없는 설정이 대상 목록과
    아카이빙 수동 실행 목록에 남지 않게. 일부 실패했거나 파일이 남았거나 보관 위치가 모자라 못 옮겼으면 설정을 남겨서 다시 시도할 수 있게 한다."""
    if not completed or repository.get_archive_target(title_id) is None:
        return
    repository.delete_archive_target(title_id)
    report.progress(f"[{title_name}] 완결 처리 완료 — 아카이빙 대상에서 삭제했습니다")


def _settle_full_move(title_dir: Path, title_id: str, title_name: str, own_failures: list, report: ProgressReport) -> None:
    """구독해제 작품의 전체 이동 뒤 정리 — 다운로드 쪽 빈 폴더를 지우고, 실패가 없고 폴더가 완전히 비었을 때만 아카이빙 대상 설정을 삭제한다."""
    _cleanup_empty_dirs(title_dir)
    completed = not own_failures and not title_dir.exists()
    _delete_target_after_full_move(title_id, title_name, completed, report)
