// 실행 이력의 "플랫폼" 드롭다운 — 고르면 서버에 싣고, 플랫폼이 있는 기록에는 표시가 붙는다.
const { makeApp, idle, ok, done } = require("./harness");
(async () => {
  const T = "2026-12-10T01:00:00+00:00";
  const base = { trigger_type: "scheduled", status: "success", started_at: T, finished_at: T, log: [`${T} — ▸ [작품] info.xml 갱신`], result: "yes", highlights: [] };
  const jobs = [{ ...base, id: 1, job_name: "metadata_sync", platform: "kakao" }, { ...base, id: 2, job_name: "download", platform: "" }];
  const { w, run, calls } = makeApp({ "/api/jobs/history": () => jobs, "/api/settings/kakao-webtoons-enabled": { enabled: false }, "/api/settings/webtoon-server": { webtoon_server_url: "" } });
  await idle();
  const $ = (id) => w.document.getElementById(id);
  const last = () => new URL(calls.filter((c) => c.url.startsWith("/api/jobs/history")).pop().url, "http://x").searchParams;
  run("loadJobHistory();"); await idle();
  ok($("job-history-platform-filter") && [...$("job-history-platform-filter").options].map((o) => o.textContent).join() === "전체,네이버,카카오", "선택지");
  ok(!last().has("platform"), "전체는 싣지 않는다");
  const badges = [...$("job-history-list").querySelectorAll(".job-history-platform")].map((el) => el.textContent);
  ok(badges.join() === "카카오", "플랫폼 표시: " + badges.join());
  $("job-history-platform-filter").value = "kakao"; $("job-history-platform-filter").dispatchEvent(new w.Event("change")); await idle();
  ok(last().get("platform") === "kakao", "플랫폼 전달");
  done();
})();
