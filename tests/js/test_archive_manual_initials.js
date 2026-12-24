// 아카이빙 수동 실행의 웹툰 선택 목록에도 초성 버튼(전체·ㄱ~ㅎ·기타)이 있다 — 아카이빙 대상 목록과 같은 규칙(대상이 있는 초성만 보임, 쌍자음은 짝 자음, 한글이 아니면 기타).
// 초성을 고르면 그 초성의 웹툰만 보이고(이름순 그대로), 전체는 모두 보인다. 체크는 필터를 바꿔도 유지되고 "지금 이동"에는 숨겨진 체크까지 포함되므로, 선택 개수를 항상 보여 준다.
const { makeApp, idle, ok, done } = require("./harness");
(async () => {
  const t = (id, name, enabled = true) => ({ title_id: id, title_name: name, enabled, platform: "naver", source_type: "webtoon", dest_base_path: "보관", dest_type: "local", filename_template_preset_id: null, display_name: null });
  let fail = false;
  let targets = [t("1", "다람쥐"), t("2", "가오리"), t("3", "까치"), t("4", "나비"), t("5", "Zoo"), t("6", "마법사", false)];
  const runs = [];
  const routes = {
    "/api/settings/kakao-webtoons-enabled": { enabled: true }, "/api/settings/webtoon-server": { webtoon_server_url: "" },
    "/api/archive/targets": () => { if (fail) throw new Error("목록 실패"); return targets; }, "/api/archive/presets": [], "/api/archive/settings": { local_available: true, rclone_available: false, conflict_policy: "skip" },
    "/api/archive/run": (opts) => { runs.push(JSON.parse(opts.body)); return {}; },
    "/api/webtoons": [], "/api/kakao-webtoons": [], "/api/jobs/status": () => ({}),
  };
  const { w, run } = makeApp(routes); await idle();
  const $ = (id) => w.document.getElementById(id);
  const load = async (keep = false) => { run(`window.__p = loadArchiveManualSelectList(${keep});`); await w.__p; await idle(); };
  const buttons = () => [...$("archive-manual-initial-bar").querySelectorAll("button")];
  const labels = () => buttons().map((b) => b.textContent);
  const press = async (label) => { buttons().find((b) => b.textContent === label).click(); await idle(); };
  const visible = () => [...$("archive-manual-select-list").querySelectorAll("label")].filter((l) => !l.hidden).map((l) => l.textContent.trim());
  const active = () => buttons().filter((b) => b.classList.contains("active")).map((b) => b.textContent);
  await load();

  // Scenario 1: 꺼진 대상(마법사)의 초성은 버튼에 없다 — 대상이 있는 초성만, 전체가 눌려 있고 모두 보인다(이름순)
  ok(JSON.stringify(labels()) === JSON.stringify(["전체", "ㄱ", "ㄴ", "ㄷ", "기타"]) && JSON.stringify(active()) === JSON.stringify(["전체"]), "버튼: " + JSON.stringify(labels()));
  ok(JSON.stringify(visible()) === JSON.stringify(["가오리", "까치", "나비", "다람쥐", "Zoo"]), "전체: " + JSON.stringify(visible()));

  // Scenario 2: ㄱ — 가오리와 까치만 보이고, 기타 — Zoo만
  await press("ㄱ");
  ok(JSON.stringify(visible()) === JSON.stringify(["가오리", "까치"]) && JSON.stringify(active()) === JSON.stringify(["ㄱ"]) && buttons()[1].getAttribute("aria-pressed") === "true", "ㄱ: " + JSON.stringify(visible()));
  await press("기타");
  ok(JSON.stringify(visible()) === JSON.stringify(["Zoo"]), "기타: " + JSON.stringify(visible()));

  // Scenario 3: 체크는 필터를 바꿔도 유지되고, 선택 개수는 숨겨진 것까지 센다 — 지금 이동에도 모두 들어간다
  const count = () => $("archive-manual-selected-count").textContent;
  ok(count() === "선택 없음 — 지금 이동은 전체 대상에 적용됩니다", "초성(기타)을 고른 채 선택이 없으면 전체 적용 안내: " + count());
  await press("ㄱ");
  w.document.querySelector('#archive-manual-select-list input[value="2"]').click();
  await press("ㄴ");
  w.document.querySelector('#archive-manual-select-list input[value="4"]').click();
  await press("전체");
  ok(count() === "선택 2개" && [...w.document.querySelectorAll("#archive-manual-select-list input:checked")].map((i) => i.value).join() === "2,4", "전체로 돌아가도 선택 유지: " + count());
  await press("ㄷ");
  ok(count() === "선택 2개 (보이는 목록 밖 2개 포함)" && JSON.stringify(visible()) === JSON.stringify(["다람쥐"]), "숨겨진 선택을 알려 준다: " + count());
  $("btn-run-archive-now").click(); await idle();
  ok(runs.length === 1 && JSON.stringify(runs[0].title_ids.sort()) === JSON.stringify(["2", "4"]), "지금 이동에는 체크한 것 모두: " + JSON.stringify(runs));

  // Scenario 4: 다시 그려도(체크 유지) 고른 초성이 유지되고, 고른 초성의 대상이 사라지면 전체로 돌아간다
  await load(true);
  ok(JSON.stringify(active()) === JSON.stringify(["ㄷ"]) && JSON.stringify(visible()) === JSON.stringify(["다람쥐"]), "다시 그려도 ㄷ 유지: " + JSON.stringify(visible()));
  targets = targets.filter((x) => x.title_id !== "1");
  await load(true);
  ok(JSON.stringify(active()) === JSON.stringify(["전체"]) && !labels().includes("ㄷ") && visible().length === 4, "ㄷ가 비면 전체로: " + JSON.stringify(labels()));

  // Scenario 4-2: 초성을 고르고 아무것도 체크하지 않으면, 지금 이동이 전체 대상에 적용된다고 알려 준다(보이는 것만 옮겨진다고 오해하지 않게)
  targets = [t("1", "다람쥐"), t("2", "가오리"), t("3", "까치"), t("4", "나비")];
  await load();
  ok(count() === "", "전체 + 선택 없음: 문구 없음(기존 동작)");
  await press("ㄱ");
  ok(count() === "선택 없음 — 지금 이동은 전체 대상에 적용됩니다", "초성 + 선택 없음: " + count());
  w.document.querySelector('#archive-manual-select-list input[value="2"]').click();
  ok(count() === "선택 1개", "체크하면 개수로 바뀐다: " + count());
  w.document.querySelector('#archive-manual-select-list input[value="2"]').click();
  ok(count() === "선택 없음 — 지금 이동은 전체 대상에 적용됩니다", "체크를 풀면 다시 안내");

  // Scenario 4-2b: "완결 처리로 이동"을 켜면 선택 없이는 아무것도 실행되지 않으므로, 전체 적용 안내 대신 먼저 선택하라고 알려 준다(되돌릴 수 없는 작업이 전체에 적용된다고 읽히지 않게). 끄면 다시 전체 적용 안내
  await press("ㄱ");
  const full = $("archive-manual-full-move-toggle");
  full.checked = true; full.dispatchEvent(new w.Event("change"));
  ok(count() === "완결 처리로 이동할 웹툰을 먼저 선택하세요", "완결 처리 + 선택 없음: " + count());
  full.checked = false; full.dispatchEvent(new w.Event("change"));
  ok(count() === "선택 없음 — 지금 이동은 전체 대상에 적용됩니다", "끄면 다시 전체 적용 안내: " + count());

  // Scenario 4-3: 목록을 불러오지 못하면 초성 버튼 줄과 선택 개수도 지워진다(체크박스는 사라졌는데 "선택 N개"가 남으면 안 된다)
  await press("전체");
  w.document.querySelector('#archive-manual-select-list input[value="2"]').click();
  ok(count() === "선택 1개", "체크 1개");
  fail = true;
  await load(true);
  ok(count() === "" && buttons().length === 0 && $("archive-manual-initial-bar").classList.contains("hidden") && /목록 실패/.test($("archive-manual-select-list").textContent), "실패하면 버튼 줄·개수가 지워진다: " + count() + "/" + buttons().length);
  fail = false;

  // Scenario 5: 대상이 하나도 없으면 버튼 줄은 숨는다
  targets = [];
  await load();
  ok(buttons().length === 0 && $("archive-manual-initial-bar").classList.contains("hidden"), "대상 없음 → 버튼 없음");

  // Scenario 6: CSS — .chip이 display를 정해 두므로 hidden 속성이 먹히도록 [hidden] 규칙이 있다(없으면 거른 웹툰이 그대로 보인다)
  const css = require("fs").readFileSync(require("path").join(__dirname, "../../app/static/style.css"), "utf8");
  ok(/\.chip\[hidden\]\s*\{\s*display:\s*none/.test(css), ".chip[hidden] { display: none }");
  done();
})();
