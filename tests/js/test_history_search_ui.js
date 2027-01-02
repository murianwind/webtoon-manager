// 통합 이력의 검색·필터 — 실행 이력(작업·결과·로그 검색, 맞는 줄 미리보기), 아카이빙 이력(이름 검색, 날짜 기간, 보관 기간 반영).
const { makeApp, idle, ok, done } = require("./harness");
(async () => {
  const T = "2026-12-10T01:00:00+00:00";
  const log = (...lines) => lines.map((l) => `${T} — ${l}`);
  const row = (id, job_name, status, lines) => ({ id, job_name, trigger_type: "scheduled", status, started_at: T, finished_at: T, log: lines });
  let jobs = [row(1, "download", "error", log("시작", "[무적자] 1", "[무적자] 2", "[다른] 3", "[무적자] 4", "[무적자] 5", "[<b>무적자</b>] 6"))];
  let retention = 0, oldest = null;
  const routes = {
    "/api/jobs/history": () => jobs,
    "/api/archive/history": () => ({ items: [], total: 0, page: 1, page_size: 30, oldest_date: oldest }),
    "/api/archive/history/retention-days": (opts) => { if (opts.method === "POST") retention = JSON.parse(opts.body).retention_days; return { retention_days: retention }; },
    "/api/settings/kakao-webtoons-enabled": { enabled: false }, "/api/settings/webtoon-server": { webtoon_server_url: "" },
  };
  // 2026-12-09T16:00Z = 한국 시간 12월 10일 01:00 — "오늘"은 한국 날짜다
  const { w, run, calls, wait } = makeApp(routes, { timeScale: 5, now: "2026-12-09T16:00:00Z" });
  await idle();
  const $ = (id) => w.document.getElementById(id);
  const params = (prefix) => calls.filter((c) => c.method === "GET" && c.url.split("?")[0] === prefix).map((c) => new URL(c.url, "http://x").searchParams);
  const change = async (id, value, type = "change") => { $(id).value = value; $(id).dispatchEvent(new w.Event(type)); await wait(1000); await idle(); };
  const entries = () => [...$("job-history-list").querySelectorAll(".job-history-entry")];
  const matches = () => [...entries()[0].querySelectorAll(".job-history-matches .log-line")].filter((el) => el.querySelector(".log-time")).map((el) => el.textContent.trim());

  // Scenario 1 (AC-001-F1, F2): 작업·결과 드롭다운 — 고른 값이 요청에 실리고, 고르지 않으면 실리지 않는다
  run("loadJobHistory();"); await idle();
  const options = (id) => [...($(id) || { options: [] }).options].map((o) => o.textContent);
  ok(options("job-history-job-filter")[0] === "전체" && options("job-history-job-filter").includes("카카오 이벤트 알림") && options("job-history-job-filter").includes("아카이빙"), "작업 선택지");
  ok(options("job-history-status-filter").join() === "전체,성공,실패", "결과 선택지");
  ok([...params("/api/jobs/history")[0].keys()].length === 0 && !entries()[0].querySelector(".job-history-matches"), "조건이 없으면 지금과 같다");
  calls.length = 0; await change("job-history-job-filter", "kakao_event");
  ok(params("/api/jobs/history").pop().get("job_name") === "kakao_event", "작업 전달");
  calls.length = 0; await change("job-history-status-filter", "error");
  const p = params("/api/jobs/history").pop();
  ok(p.get("status") === "error" && p.get("job_name") === "kakao_event", "함께 전달");
  await change("job-history-job-filter", ""); await change("job-history-status-filter", "");

  // Scenario 2 (AC-002-F1): 검색 — 맞는 줄을 누르지 않아도 3줄까지, 나머지는 "외 N줄"
  calls.length = 0; await change("job-history-search", "무적자", "input");
  ok(params("/api/jobs/history").length === 1 && params("/api/jobs/history")[0].get("search") === "무적자", "검색어 전달(멈춘 뒤 한 번)");
  ok(matches().length === 3 && matches()[0].includes("[무적자] 1") && entries()[0].querySelector(".job-history-matches").textContent.includes("외 2줄"), "미리보기 3줄: " + JSON.stringify(matches()));
  await change("job-history-search", "<b>무적자", "input");
  ok(matches().length === 1 && !entries()[0].querySelector(".job-history-matches b"), "HTML은 글자로만");
  entries()[0].querySelector(".job-history-summary").click();
  ok(entries()[0].classList.contains("expanded") && entries()[0].querySelectorAll(".job-log .log-line").length === 7, "누르면 전체 로그");

  // Scenario 3 (AC-001-F4): 조건이 있는데 결과가 없을 때
  jobs = []; await change("job-history-search", "없는 말", "input");
  ok($("job-history-list").textContent.includes("조건에 맞는 기록이 없습니다."), "조건 결과 없음");
  await change("job-history-search", "", "input");
  ok($("job-history-list").textContent.includes("아직 실행된 기록이 없습니다."), "조건 없으면 원래 문구");

  // Scenario 4 (AC-003-F1, F2, F3): 아카이빙 이력 — 이름 검색과 기간
  const archive = () => params("/api/archive/history").pop();
  run("loadArchiveHistory(1);"); await idle();
  ok(!archive().has("search") && !archive().has("date_from") && !archive().has("date_to"), "조건 없음");
  ok($("archive-history-date-to").max === "2026-12-10" && $("archive-history-date-from").min === "" && $("archive-history-date-hint").classList.contains("hidden"), "보관 기간 0: 시작 제한 없음");
  await change("archive-history-search", "무적", "input");
  ok(archive().get("search") === "무적" && archive().get("page") === "1", "이름 검색");
  await change("archive-history-date-from", "2026-12-07"); await change("archive-history-date-to", "2026-12-08");
  ok(archive().get("date_from") === "2026-12-07" && archive().get("date_to") === "2026-12-08" && archive().get("search") === "무적", "기간 전달");
  const leave = async (id) => { $(id).dispatchEvent(new w.Event("blur")); await idle(); };
  // 키보드로 고치는 중의 값(중간값)은 다른 칸을 건드리지 않고, 뒤바뀐 기간으로는 조회하지 않는다
  calls.length = 0; await change("archive-history-date-to", "2026-12-01");
  ok($("archive-history-date-from").value === "2026-12-07" && params("/api/archive/history").length === 0, "입력 중: 시작일 유지, 조회 안 함");
  await change("archive-history-date-to", "2026-12-15"); await leave("archive-history-date-to");
  ok($("archive-history-date-from").value === "2026-12-07" && archive().get("date_to") === "2026-12-15", "다 친 뒤의 값으로 조회");
  await change("archive-history-date-from", "2026-12-20"); await leave("archive-history-date-from");
  ok($("archive-history-date-to").value === "2026-12-20" && archive().get("date_from") === "2026-12-20", "칸을 벗어날 때 시작일이 더 늦으면 종료일을 맞춘다");
  await change("archive-history-date-to", "2026-12-05");
  $("archive-history-date-to").dispatchEvent(new w.KeyboardEvent("keydown", { key: "Enter" })); await idle();
  ok($("archive-history-date-from").value === "2026-12-05" && archive().get("date_from") === "2026-12-05", "Enter: 종료일이 더 이르면 시작일을 맞춘다");
  $("btn-archive-history-today").click(); await idle();
  ok(archive().get("date_from") === "2026-12-10" && archive().get("date_to") === "2026-12-10", "오늘(한국 날짜)");
  $("btn-archive-history-yesterday").click(); await idle();
  ok(archive().get("date_from") === "2026-12-09" && archive().get("date_to") === "2026-12-09", "어제");
  ok($("archive-history-list").textContent.includes("조건에 맞는 기록이 없습니다."), "결과 없음 문구");
  $("btn-archive-history-date-clear").click(); await idle();
  ok(!archive().has("date_from") && !archive().has("date_to") && $("archive-history-date-from").value === "", "기간 지우기");

  // Scenario 5 (보관 기간): 저장하면 고를 수 있는 날짜가 바로 따라가고, 범위 밖 선택은 범위 안으로 옮긴다
  await change("archive-history-date-from", "2026-11-01"); await change("archive-history-date-to", "2026-12-08");
  $("archive-history-retention-days").value = "7"; $("btn-save-archive-history-retention").click(); await idle();
  ok($("archive-history-date-from").min === "2026-12-03" && $("archive-history-date-to").min === "2026-12-03", "최소 날짜 = 7일 전");
  const hint = $("archive-history-date-hint");
  ok(!hint.classList.contains("hidden") && hint.textContent.includes("보관 기간 7일") && hint.textContent.includes("2026-12-03 이전 기록은 정기 아카이빙 때 정리됩니다"), "안내: " + hint.textContent);
  ok($("archive-history-date-from").value === "2026-12-03" && archive().get("date_from") === "2026-12-03", "범위 밖 시작일은 최소 날짜로");
  await change("archive-history-date-from", "2026-10-01"); await leave("archive-history-date-from");
  ok($("archive-history-date-from").value === "2026-12-03", "직접 입력도 범위 안으로");
  // 아직 정리되지 않은 더 오래된 기록이 있으면 그 날짜부터 고를 수 있다
  oldest = "2026-11-20"; run("loadArchiveHistory(1);"); await idle();
  ok($("archive-history-date-from").min === "2026-11-20", "남아 있는 가장 오래된 날짜: " + $("archive-history-date-from").min);
  $("archive-history-retention-days").value = "0"; $("btn-save-archive-history-retention").click(); await idle();
  ok($("archive-history-date-from").min === "" && hint.classList.contains("hidden"), "끄면 제한 해제");
  done();
})();
