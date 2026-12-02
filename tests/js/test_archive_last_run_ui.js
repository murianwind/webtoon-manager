// 아카이빙 수동 실행 화면을 다시 열었을 때 — 실행 중이 아니어도 마지막 실행의 결과와 로그가 보이고(다음 실행을 시작하면 지워진다), 한 번도 실행하지 않았으면 빈 상태.
// 마지막 실행이 있어도 "지금 이동"은 누를 수 있고 중단 버튼은 숨어 있으며 진행 확인(폴링)은 시작하지 않는다.
const { makeApp, idle, ok, done } = require("./harness");
(async () => {
  const server = { status: "idle", log: [] };
  const { w, run, calls } = makeApp({
    "/api/jobs/status": () => ({ archive: { status: server.status, log: server.log } }),
    "/api/archive/targets": [], "/api/webtoons": [],
  });
  await idle();
  const $ = (id) => w.document.getElementById(id);
  const reopen = async () => { run("window.__p = resumeArchiveJobStatusIfRunning();"); await w.__p; await idle(); };
  const lines = () => [...$("archive-log").querySelectorAll(".log-line")].map((e) => e.textContent);

  // Scenario 1: 한 번도 실행하지 않았으면(이력 없음) 비어 있다
  await reopen(); ok(lines().length === 0 && $("archive-status-badge").textContent === "idle", "처음에는 빈 상태: " + $("archive-status-badge").textContent);

  // Scenario 2: 마지막 실행이 실패로 끝났으면 그 결과와 로그가 그대로 보인다(실패 줄은 빨간색)
  server.status = "error"; server.log = ["2026-12-02T01:00:00+00:00 — [작품] 이동 실패: 0002.zip — 크기 불일치", "2026-12-02T01:00:05+00:00 — 지정 웹툰 3개 파일 이동 완료"];
  await reopen();
  ok($("archive-status-badge").textContent === "error" && $("archive-status-badge").className.includes("job-error"), "결과 배지: " + $("archive-status-badge").textContent);
  ok(lines().length === 2 && lines()[0].includes("[작품] 이동 실패: 0002.zip") && $("archive-log").querySelector(".log-error"), "마지막 실행 로그가 보인다: " + lines());
  ok(!$("btn-run-archive-now").disabled && $("btn-cancel-archive").classList.contains("hidden"), "지난 실행이 있어도 지금 이동은 누를 수 있고 중단은 숨는다");
  calls.length = 0; await idle(); ok(calls.filter((c) => c.url === "/api/jobs/status").length === 0, "진행 확인(폴링)은 시작하지 않는다");

  // Scenario 3: 성공으로 끝난 마지막 실행도 같다
  server.status = "success"; server.log = ["2026-12-02T01:00:00+00:00 — 지정 웹툰 3개 파일 이동 완료"];
  await reopen(); ok($("archive-status-badge").textContent === "success" && $("archive-status-badge").className.includes("job-success") && lines().length === 1, "성공 배지와 로그");
  done();
})();
