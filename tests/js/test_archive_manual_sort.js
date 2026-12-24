// 아카이빙 수동 실행의 선택 목록 — 서버가 준 순서(최근 등록순)와 상관없이 웹툰 이름(가나다) 순으로 보인다. 꺼진 대상은 빠진다. 다시 그려도 체크는 유지된다.
const { makeApp, idle, ok, done } = require("./harness");
(async () => {
  const t = (id, name, enabled = true) => ({ title_id: id, title_name: name, enabled, platform: "naver", source_type: "webtoon", dest_base_path: "보관", dest_type: "local", filename_template_preset_id: null, display_name: null });
  let targets = [t("1", "다람쥐"), t("2", "가오리"), t("3", "마법사", false), t("4", "나비"), t("5", "하늘"), t("6", "가나다")];
  const routes = {
    "/api/settings/kakao-webtoons-enabled": { enabled: true }, "/api/settings/webtoon-server": { webtoon_server_url: "" },
    "/api/archive/targets": () => targets, "/api/archive/presets": [], "/api/archive/settings": { local_available: true, rclone_available: false, conflict_policy: "skip" },
    "/api/webtoons": [], "/api/kakao-webtoons": [], "/api/jobs/status": () => ({}),
  };
  const { w, run } = makeApp(routes); await idle();
  const names = () => [...w.document.querySelectorAll("#archive-manual-select-list label")].map((l) => l.textContent.trim());
  const load = async (keep = false) => { run(`window.__p = loadArchiveManualSelectList(${keep});`); await w.__p; await idle(); };

  // Scenario 1: 서버 순서(다람쥐, 가오리, 나비, 하늘, 가나다)와 달리 이름순으로 보이고, 꺼진 대상(마법사)은 없다
  await load();
  ok(JSON.stringify(names()) === JSON.stringify(["가나다", "가오리", "나비", "다람쥐", "하늘"]), "이름순: " + JSON.stringify(names()));

  // Scenario 2: 체크한 것을 유지한 채 다시 그려도 이름순이다
  w.document.querySelector('#archive-manual-select-list input[value="4"]').checked = true;
  await load(true);
  ok(JSON.stringify(names()) === JSON.stringify(["가나다", "가오리", "나비", "다람쥐", "하늘"]), "다시 그려도 이름순");
  ok([...w.document.querySelectorAll("#archive-manual-select-list input:checked")].map((i) => i.value).join() === "4", "체크 유지");

  // Scenario 3: 숫자·영문·한글이 섞인 이름 — 숫자는 크기순(2층이 10층보다 앞), 한글이 영문보다 앞
  targets = [t("1", "나비"), t("2", "ABC"), t("3", "10층"), t("4", "2층"), t("5", "가나")];
  await load();
  ok(JSON.stringify(names()) === JSON.stringify(["2층", "10층", "가나", "나비", "ABC"]), "섞인 이름: " + JSON.stringify(names()));
  done();
})();
