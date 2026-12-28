// 웹툰 대상 "수정"을 누르면 그 대상의 파일명 프리셋이 골라져 있어야 한다(#102) — 앞서 고른 다른 프리셋이 남아 있으면 위치만 바꿔 저장해도 그 값이 적용된다.
const { makeApp, idle, ok, done } = require("./harness");
(async () => {
  const routes = {
    "/api/settings/kakao-webtoons-enabled": { enabled: false }, "/api/settings/webtoon-server": { webtoon_server_url: "" },
    "/api/webtoons": () => [], "/api/kakao-webtoons": () => [], "/api/archive/targets": () => [],
    "/api/archive/settings": { local_available: true, rclone_available: false },
    "/api/archive/presets": [{ id: 7, name: "규칙", template: "{title}" }, { id: 8, name: "다른 규칙", template: "{title}" }],
    "/api/archive/folders": { folders: [], current_path_selectable: true }, "/api/archive/favorites": [],
  };
  const { w, run } = makeApp(routes); await idle();
  run("window.__p = loadFilenamePresets();"); await w.__p; await idle();
  const select = w.document.getElementById("archive-target-webtoon-preset-select");
  const edit = (preset) => run(`enterArchiveTargetEditMode({ source_type: "webtoon", title_id: "1", title_name: "작품", dest_base_path: "보관", dest_type: "local", filename_template_preset_id: ${preset} });`);
  select.value = "8";
  edit(7);
  ok(select.value === "7", "수정 모드에서 그 대상의 프리셋이 골라짐: " + select.value);
  select.value = "8";
  edit("null");
  ok(select.value === "", "프리셋이 없는 대상은 기본(전역): " + select.value);
  edit(7);
  run("exitArchiveTargetEditMode();");
  ok(select.value === "", "수정을 끝내면 기본(전역)으로 돌아감: " + select.value);
  done();
})();
