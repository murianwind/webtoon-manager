// 작업 상태 표시는 화면 어디서나 같은 한글 표기를 쓴다 — idle→대기, running→실행 중, success→성공, error→실패 (다운로드 이력/아카이빙 이력의 "성공/실패"와 같은 말)
// 서버가 주는 상태 값(idle/running/success/error)은 그대로이고, 화면에 보이는 글자와 배지 색(job-<상태>)만 바뀐다.
const { makeApp, idle, ok, done } = require("./harness");
(async () => {
  const jobs = {
    manual: { status: "running", log: [] }, discovery_manual: { status: "idle", log: [] }, quick_scan_manual: { status: "success", log: [] },
    download_manual: { status: "error", log: [] }, metadata_sync: { status: "idle", log: [] }, report_manual: { status: "idle", log: [] },
    archive_manual: { status: "error", log: [] }, bulk_move: { status: "success", log: [] }, registry: { status: "error", log: [] },
  };
  const T = "2026-12-02T02:00:00+00:00";
  const history = [
    { id: 1, job_name: "archive", started_at: T, finished_at: T, status: "success", log: [] },
    { id: 2, job_name: "bulk_move", started_at: T, finished_at: T, status: "error", log: [] },
    { id: 3, job_name: "download", started_at: T, finished_at: T, status: "error", log: [] },
  ];
  const { w, run } = makeApp({
    "/api/jobs/status": () => jobs, "/api/jobs/history": history,
    "/api/settings/kakao-webtoons-enabled": { enabled: false }, "/api/settings/webtoon-server": { webtoon_server_url: "" },
    "/api/archive/targets": [], "/api/webtoons": [],
  });
  await idle();
  const $ = (id) => w.document.getElementById(id);
  const text = (id) => $(id).textContent.trim();

  // Scenario 1: 공통 라벨 — 모르는 값은 그대로 보여 준다(글자가 사라지지 않게)
  ok(w.eval("jobStatusLabel('idle')") === "대기" && w.eval("jobStatusLabel('running')") === "실행 중" && w.eval("jobStatusLabel('success')") === "성공" && w.eval("jobStatusLabel('error')") === "실패", "네 가지 상태의 한글 표기");
  ok(w.eval("jobStatusLabel('failed')") === "실패" && w.eval("jobStatusLabel('something-new')") === "something-new", "failed도 실패, 모르는 값은 그대로");

  // Scenario 2: 처음 화면(서버 응답 전)의 배지도 영문이 아니다
  for (const id of ["manual-status-badge", "discovery-status-badge", "quick_scan-status-badge", "download-status-badge", "metadata_sync-status-badge", "report-status-badge", "archive-status-badge", "bulk-move-status-badge"]) {
    ok(text(id) === "대기", `${id} 처음 글자: ${text(id)}`);
  }

  // Scenario 3: 수동 실행 화면의 배지 — 글자는 한글, 색 클래스는 서버 상태 그대로
  run("refreshJobStatus(); refreshManualStatus();"); await idle();
  ok(text("manual-status-badge") === "실행 중" && $("manual-status-badge").className.includes("job-running"), "수동 다운로드 배지: " + text("manual-status-badge"));
  ok(text("quick_scan-status-badge") === "성공" && $("quick_scan-status-badge").className.includes("job-success"), "빠른 상태 스캔 배지");
  ok(text("download-status-badge") === "실패" && $("download-status-badge").className.includes("job-error"), "다운로드 배지");
  ok(text("discovery-status-badge") === "대기", "신작 스캔 배지");

  // Scenario 4: 아카이빙/폴더 일괄 이동 배지(다시 열었을 때와 진행 확인 때 모두)
  run("window.__p = resumeArchiveJobStatusIfRunning();"); await w.__p; await idle();
  ok(text("archive-status-badge") === "실패" && $("archive-status-badge").className.includes("job-error"), "아카이빙 배지(다시 열기): " + text("archive-status-badge"));
  run("window.__p = refreshArchiveJobStatus();"); await w.__p; await idle();
  ok(text("archive-status-badge") === "실패", "아카이빙 배지(진행 확인): " + text("archive-status-badge"));
  jobs.bulk_move.status = "running"; run("window.__p = resumeBulkMoveStatusIfRunning();"); await w.__p; await idle();
  ok(text("bulk-move-status-badge") === "실행 중", "일괄 이동 배지(실행 중): " + text("bulk-move-status-badge"));
  jobs.bulk_move.status = "idle"; run("window.__p = resumeBulkMoveStatusIfRunning();"); await w.__p; await idle();
  ok(text("bulk-move-status-badge") === "대기", "일괄 이동 배지(실행 중 아님): " + text("bulk-move-status-badge"));

  // Scenario 5: 실행 이력 — 상태 글자는 한글, 작업 이름은 아카이빙/폴더 일괄 이동도 한글
  run("loadJobHistory();"); await idle();
  const rows = [...$("job-history-list").querySelectorAll(".job-history-summary")];
  const cells = rows.map((r) => [r.querySelector(".job-history-name").textContent, r.querySelector(".badge").textContent.trim(), r.querySelector(".badge").className]);
  ok(cells[0][0] === "아카이빙" && cells[0][1] === "성공" && cells[0][2].includes("job-success"), "이력 1줄: " + cells[0]);
  ok(cells[1][0] === "폴더 일괄 이동" && cells[1][1] === "실패" && cells[1][2].includes("job-error"), "이력 2줄: " + cells[1]);
  ok(cells[2][0] === "다운로드" && cells[2][1] === "실패", "이력 3줄: " + cells[2]);

  // Scenario 6: 작가/태그 재동기화 문구도 "이력 탭"을 가리킨다(설정 탭에는 실행 이력이 없다)
  run("applyJobStatusToLabel({status:'error', log:[]}, 'registry-resync-status', '재동기화 중...');"); await idle();
  ok(/이력 탭/.test(text("registry-resync-status")) && !/설정 탭/.test(text("registry-resync-status")), "재동기화 실패 안내: " + text("registry-resync-status"));
  done();
})();
