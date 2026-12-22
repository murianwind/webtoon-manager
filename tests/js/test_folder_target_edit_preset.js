// 폴더 대상 "수정"을 누르면 그 대상이 쓰는 파일명 프리셋이 선택 상자에 골라져 있어야 한다(#63) — 그대로 저장해도 프리셋이 바뀌지 않게. 수정을 끝내면 기본으로 돌아간다.
const { makeApp, idle, ok, done } = require("./harness");
(async () => {
  const routes = {
    "/api/settings/kakao-webtoons-enabled": { enabled: false }, "/api/settings/webtoon-server": { webtoon_server_url: "" },
    "/api/webtoons": () => [], "/api/kakao-webtoons": () => [], "/api/archive/targets": () => [],
    "/api/archive/settings": { local_available: true, rclone_available: false },
    "/api/archive/presets": [{ id: 7, name: "규칙", template: "{title}" }],
    "/api/archive/folders": { folders: [], current_path_selectable: true }, "/api/archive/favorites": [],
  };
  const { w, run } = makeApp(routes); await idle();
  run("window.__p = loadFilenamePresets();"); await w.__p; await idle();
  const select = w.document.getElementById("archive-folder-target-preset-select");
  ok(Array.from(select.options).some((o) => o.value === "7"), "프리셋 선택지가 채워짐");
  run(`enterArchiveTargetEditMode({ source_type: "folder", title_id: "folder_1", title_name: "폴더", source_path: "원본", source_dest_type: "local",
       dest_base_path: "보관", dest_type: "local", filename_template_preset_id: 7 });`);
  ok(select.value === "7", "수정 모드에서 지금 쓰는 프리셋이 골라짐: " + select.value);
  run("exitFolderArchiveTargetEditMode();");
  ok(select.value === "", "수정을 끝내면 기본(전역)으로 돌아감");
  run(`enterArchiveTargetEditMode({ source_type: "folder", title_id: "folder_2", title_name: "폴더2", source_path: "원본", source_dest_type: "local",
       dest_base_path: "보관", dest_type: "local", filename_template_preset_id: null });`);
  ok(select.value === "", "프리셋이 없는 대상은 기본(전역)");
  done();
})();
