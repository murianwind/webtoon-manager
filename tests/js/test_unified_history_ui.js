// 통합 이력 탭의 실행 이력 — 정기와 수동 실행을 한 목록에 모두 보여 주되 줄마다 [정기]/[수동]으로 구분하고, 구분으로 걸러 볼 수 있다. 구분이 없는 옛 기록은 표시 없이 그대로.
const { makeApp, idle, ok, done } = require("./harness");
(async () => {
  const T = "2026-12-02T01:00:00+00:00";
  const row = (id, job_name, trigger_type, status, log = []) => ({ id, job_name, trigger_type, status, started_at: T, finished_at: T, log });
  const all = [row(1, "archive", "scheduled", "success", [`${T} — 정기 줄`]), row(2, "archive", "manual", "error", [`${T} — 수동 줄`]), row(3, "discovery", "", "success"), row(4, "registry", "manual", "success"), row(5, "download", "waitfree", "success")];
  const { w, run, calls } = makeApp({
    "/api/jobs/history": (opts, url) => { const t = new URL(url, "http://x").searchParams.get("trigger_type"); return t ? all.filter((r) => r.trigger_type === t) : all; },
    "/api/settings/kakao-webtoons-enabled": { enabled: false }, "/api/settings/webtoon-server": { webtoon_server_url: "" },
  });
  await idle();
  const $ = (id) => w.document.getElementById(id);
  const entries = () => [...$("job-history-list").querySelectorAll(".job-history-summary")];
  const summary = (el) => [el.querySelector(".job-history-name").textContent, (el.querySelector(".job-history-trigger") || { textContent: "" }).textContent];
  const historyCalls = () => calls.filter((c) => c.url.startsWith("/api/jobs/history") && c.method === "GET");

  // Scenario 1: 카드 제목은 실행 이력(탭 이름이 통합 이력이다)이고, 줄마다 이름과 [정기]/[수동] 구분이 보인다(구분 없는 옛 기록은 표시 없음)
  run("loadJobHistory();"); await idle();
  ok([...w.document.querySelectorAll("h2")].some((h) => h.textContent.trim() === "실행 이력") && ![...w.document.querySelectorAll("h2")].some((h) => h.textContent.trim() === "통합 이력"), "제목: 실행 이력");
  const got = entries().map(summary);
  ok(JSON.stringify(got) === JSON.stringify([["아카이빙", "정기"], ["아카이빙", "수동"], ["신작 스캔", ""], ["작가/태그 동기화", "수동"], ["다운로드", "기다무"]]), "이름과 구분: " + JSON.stringify(got));
  ok(entries()[0].querySelector(".job-history-trigger").className.includes("trigger-scheduled") && entries()[1].querySelector(".job-history-trigger").className.includes("trigger-manual"), "구분 배지 모양");
  ok(entries()[0].querySelector(".badge.job-success").textContent.trim() === "성공" && entries()[1].querySelector(".badge.job-error").textContent.trim() === "실패", "결과 배지는 그대로 한글");

  // Scenario 2: 구분 필터 — 전체/정기/수동. 고르면 서버에 구분을 실어 요청하고, 전체면 싣지 않는다
  ok($("job-history-trigger-filter") && [...$("job-history-trigger-filter").options].map((o) => o.textContent).join() === "전체,정기,기다무,수동", "필터 선택지");
  ok(entries()[4].querySelector(".job-history-trigger").className.includes("trigger-waitfree"), "기다무 배지 모양");
  calls.length = 0; $("job-history-trigger-filter").value = "manual"; $("job-history-trigger-filter").dispatchEvent(new w.Event("change")); await idle();
  ok(historyCalls().length === 1 && new URL(historyCalls()[0].url, "http://x").searchParams.get("trigger_type") === "manual", "수동만 요청: " + JSON.stringify(historyCalls().map((c) => c.url)));
  ok(entries().length === 2 && entries().every((el) => summary(el)[1] === "수동"), "수동 줄만 보인다");
  calls.length = 0; $("job-history-trigger-filter").value = "scheduled"; $("job-history-trigger-filter").dispatchEvent(new w.Event("change")); await idle();
  ok(new URL(historyCalls()[0].url, "http://x").searchParams.get("trigger_type") === "scheduled" && entries().length === 1, "정기만");
  calls.length = 0; $("job-history-trigger-filter").value = ""; $("job-history-trigger-filter").dispatchEvent(new w.Event("change")); await idle();
  ok(!new URL(historyCalls()[0].url, "http://x").searchParams.has("trigger_type") && entries().length === 5, "전체: 구분을 싣지 않는다");

  // Scenario 3: 새로고침 버튼도 고른 구분을 유지한다
  $("job-history-trigger-filter").value = "manual"; calls.length = 0; $("btn-refresh-history").click(); await idle();
  ok(new URL(historyCalls()[0].url, "http://x").searchParams.get("trigger_type") === "manual", "새로고침에서도 구분 유지");

  // Scenario 4: 메인 탭 이름도 "통합 이력"이다(탭 안의 카드 이름과 맞춘다)
  const tab = w.document.querySelector('.main-tab[data-page="history"]');
  ok(tab && tab.textContent.trim() === "통합 이력", "탭 이름: " + (tab && tab.textContent));
  const card = $("job-history-list").closest(".settings-card").querySelector("h2");
  ok(card && card.textContent.trim() === "실행 이력", "탭 안의 작업 실행 기록 카드 이름은 그대로 실행 이력: " + (card && card.textContent));
  done();
})();
