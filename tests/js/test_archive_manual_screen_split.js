// 수동 실행 화면의 아카이빙 칸은 수동 실행(archive_manual)만 보여 준다. 정기 아카이빙(archive)이 실행 중이면 로그는 보여 주지 않고 한 줄 안내만 띄우며 "지금 이동"을 잠근다. 끝나면 풀린다.
const { makeApp, idle, ok, done } = require("./harness");
(async () => {
  const server = { archive: { status: "idle", log: [] }, archive_manual: { status: "idle", log: [] } };
  const { w, run, calls } = makeApp({ "/api/jobs/status": () => server, "/api/archive/targets": [], "/api/webtoons": [] });
  await idle();
  const $ = (id) => w.document.getElementById(id);
  const lines = () => [...$("archive-log").querySelectorAll(".log-line")].map((e) => e.textContent);
  const noteShown = () => !!$("archive-scheduled-note") && !$("archive-scheduled-note").classList.contains("hidden");
  const reopen = async () => { run("window.__p = resumeArchiveJobStatusIfRunning();"); await w.__p; await idle(); };
  const poll = async () => { run("window.__p = refreshArchiveJobStatus();"); await w.__p; await idle(); };

  // Scenario 1: 정기 실행의 결과/로그는 수동 화면에 나오지 않는다(수동 칸이 비어 있으면 빈 상태)
  server.archive = { status: "error", log: ["2026-12-03T05:24:39+00:00 — [입학용병] 이동 실패: 정기 줄"] };
  await reopen();
  ok(lines().length === 0 && $("archive-status-badge").textContent === "대기" && !noteShown() && !$("btn-run-archive-now").disabled, "정기 결과는 안 보인다: " + lines() + " / " + $("archive-status-badge").textContent);

  // Scenario 2: 수동 칸의 마지막 실행은 그대로 보인다(수동 로그만)
  server.archive_manual = { status: "success", log: ["2026-12-03T06:00:00+00:00 — 수동 줄 1", "2026-12-03T06:00:05+00:00 — 수동 줄 2"] };
  await reopen();
  ok(lines().length === 2 && lines()[0].includes("수동 줄 1") && !lines().join("").includes("정기 줄") && $("archive-status-badge").textContent === "성공", "수동 로그만: " + lines());

  // Scenario 3: 정기 아카이빙이 도는 중 — 로그는 안 보이고 안내 한 줄, "지금 이동" 잠금, 중단 버튼 없음, 끝날 때까지 확인(폴링)한다
  server.archive = { status: "running", log: ["2026-12-03T07:00:00+00:00 — 정기 진행 줄"] }; server.archive_manual = { status: "idle", log: [] };
  await reopen();
  ok(noteShown() && $("archive-scheduled-note").textContent.includes("정기 아카이빙") && $("archive-scheduled-note").textContent.includes("실행 중"), "안내 한 줄: " + ($("archive-scheduled-note") || {}).textContent);
  ok(lines().length === 0 && $("btn-run-archive-now").disabled && $("btn-cancel-archive").classList.contains("hidden"), "로그 없음 / 이동 잠금 / 중단 숨김");
  calls.length = 0; await new Promise((r) => setTimeout(r, 2300)); ok(calls.filter((c) => c.url === "/api/jobs/status").length >= 1, "정기 실행이 끝나기를 확인한다(폴링)");
  server.archive = { status: "success", log: [] }; await poll();
  ok(!noteShown() && !$("btn-run-archive-now").disabled, "정기가 끝나면 안내가 사라지고 이동이 풀린다");
  calls.length = 0; await new Promise((r) => setTimeout(r, 2300)); ok(calls.filter((c) => c.url === "/api/jobs/status").length === 0, "아무것도 안 돌면 확인을 멈춘다");

  // Scenario 4: 수동 실행 중에는 수동 로그와 중단 버튼이 보이고, 정기 칸 내용은 섞이지 않는다
  server.archive = { status: "idle", log: ["정기 옛 줄"] }; server.archive_manual = { status: "running", log: ["2026-12-03T08:00:00+00:00 — 수동 진행 줄"] };
  await reopen();
  ok(lines().length === 1 && lines()[0].includes("수동 진행 줄") && $("btn-run-archive-now").disabled && !$("btn-cancel-archive").classList.contains("hidden") && !noteShown(), "수동 실행 중 표시");

  // Scenario 5: 화면이 아직 모르는 사이에 정기 실행이 시작돼서 "지금 이동"이 409로 거절되면 — 사유를 알려 주고, 화면이 바로 정기 실행 중 상태(안내 한 줄, 이동 잠금)가 된다
  server.archive = { status: "idle", log: [] }; server.archive_manual = { status: "idle", log: [] }; await reopen();
  const realFetch = w.fetch;
  w.fetch = async (url, opts = {}) => {
    if (String(url) === "/api/archive/run" && opts.method === "POST") { server.archive = { status: "running", log: [] }; return { ok: false, status: 409, json: async () => ({ detail: "정기 아카이빙이 실행 중이라 시작하지 않았습니다. 끝난 뒤 다시 눌러 주세요." }) }; }
    return realFetch(url, opts);
  };
  $("btn-run-archive-now").click(); await idle(); await idle();
  ok(w.__alerts.some((m) => m.includes("정기 아카이빙이 실행 중이라 시작하지 않았습니다")), "거절 사유 안내: " + w.__alerts);
  ok(noteShown() && $("btn-run-archive-now").disabled, "안내 한 줄과 이동 잠금");
  done();
})();
