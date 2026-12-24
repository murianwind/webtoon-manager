// 요일 버튼(신작 스캔·다운로드·아카이빙 실행 스케줄, 다운로드 리포트의 발송하지 않는 시간) — 타원(알약)이 아니라 라운드 사각형이다.
// 이 요일 버튼은 모두 같은 .day-chip 하나를 쓰므로 그 규칙만 지키면 전부 같은 모양이다. jsdom은 모양을 그리지 못하므로 CSS 글자로 지킨다.
const fs = require("fs");
const path = require("path");
const { ok, done } = require("./harness");
const staticDir = path.join(__dirname, "..", "..", "app", "static");
const css = fs.readFileSync(path.join(staticDir, "style.css"), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
const rule = (selector) => {
  const esc = selector.replace(/[.*+?^${}()|[\]\\:]/g, "\\$&");
  const m = css.match(new RegExp("(?:^|\\})\\s*" + esc + "\\s*\\{([^}]*)\\}"));
  return m ? m[1] : null;
};

const chip = rule(".day-chip");
ok(chip !== null, ".day-chip 규칙이 있다");
const radius = chip && chip.match(/border-radius:\s*(\d+)px/);
ok(!!radius && Number(radius[1]) >= 6 && Number(radius[1]) <= 10, "둥근 사각형(모서리 6~10px): " + (radius ? radius[0] : "없음"));
ok(!/border-radius:\s*(999|9999)px|border-radius:\s*50%/.test(chip), "타원(알약) 모서리가 아니다");

// 요일 버튼은 한 가지 모양만 쓴다 — 스케줄 화면과 리포트 화면 모두 .day-chip
const js = (f) => fs.readFileSync(path.join(staticDir, "js", f), "utf8");
ok(/class="day-chip"/.test(js("70-settings-schedule.js")) && /class="day-chip"/.test(js("74-settings-report.js")), "실행 스케줄과 발송하지 않는 시간이 같은 .day-chip을 쓴다");
// 안의 체크박스(둥근 사각 박스)와 어울리도록 칩 모서리가 체크박스(4px)보다 크다
ok(!!radius && Number(radius[1]) > 4, "칩 모서리가 안쪽 체크박스 모서리보다 크다");
done();
