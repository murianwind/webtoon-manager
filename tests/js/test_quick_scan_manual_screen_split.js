// 수동 실행 화면의 빠른 상태 스캔 칸은 수동 실행(quick_scan_manual)만 보여 준다 — 매일 새벽 정기 실행(quick_scan)의 결과/로그는 이력(통합 이력)에만 남고 여기에는 섞이지 않는다.
// 정기 실행 중에 버튼을 눌러 409로 거절되면 사유를 알려 준다.
const { makeApp, idle, ok, done } = require("./harness");
(async () => {
  const server = { quick_scan: { status: "idle", log: [] }, quick_scan_manual: { status: "idle", log: [] } };
  const { w, run } = makeApp({ "/api/jobs/status": () => server });
  await idle();
  const $ = (id) => w.document.getElementById(id);
  const lines = () => [...$("quick_scan-log").querySelectorAll(".log-line")].map((e) => e.textContent);
  const poll = async () => { run("window.__p = refreshJobStatus();"); await w.__p; await idle(); };

  // Scenario 1: 정기 실행의 결과/로그는 수동 칸에 나오지 않는다(수동 칸이 비어 있으면 빈 상태)
  server.quick_scan = { status: "error", log: ["2026-12-03T00:30:05+00:00 — 정기 줄: 오류"] };
  await poll();
  ok(lines().length === 0 && $("quick_scan-status-badge").textContent === "대기", "정기 결과는 안 보인다: " + lines() + " / " + $("quick_scan-status-badge").textContent);

  // Scenario 2: 수동 칸의 실행은 그대로 보인다(수동 로그만)
  server.quick_scan_manual = { status: "success", log: ["2026-12-03T06:00:00+00:00 — 수동 줄 1", "2026-12-03T06:00:05+00:00 — 수동 줄 2"] };
  await poll();
  ok(lines().length === 2 && lines()[0].includes("수동 줄 1") && !lines().join("").includes("정기 줄") && $("quick_scan-status-badge").textContent === "성공", "수동 로그만: " + lines());

  // Scenario 3: 정기 실행이 도는 중이어도 수동 칸은 건드리지 않는다
  server.quick_scan = { status: "running", log: ["2026-12-03T07:00:00+00:00 — 정기 진행 줄"] };
  await poll();
  ok(lines().length === 2 && $("quick_scan-status-badge").textContent === "성공", "정기 실행 중에도 수동 칸 그대로");

  // Scenario 4: 정기 실행 중에 "빠른 상태 스캔"을 눌러 409로 거절되면 사유를 알려 준다
  const realFetch = w.fetch;
  w.fetch = async (url, opts = {}) => {
    if (String(url) === "/api/jobs/quick-scan/run" && opts.method === "POST") return { ok: false, status: 409, json: async () => ({ detail: "정기 빠른 상태 스캔 실행이 진행 중이라 시작하지 않았습니다. 끝난 뒤 다시 눌러 주세요." }) };
    return realFetch(url, opts);
  };
  $("btn-run-quick-scan").click(); await idle(); await idle();
  ok(w.__alerts.some((m) => m.includes("정기 빠른 상태 스캔 실행이 진행 중이라 시작하지 않았습니다")), "거절 사유 안내: " + w.__alerts);
  done();
})();
