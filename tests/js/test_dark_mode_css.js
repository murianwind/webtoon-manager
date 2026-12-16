// 시스템 설정(라이트/다크)에 따라 자동으로 모양이 바뀐다 — 사용자가 고르는 설정은 없다.
// jsdom은 색을 그리지 못하므로, 다크모드가 깨지는 원인(규칙이 빠졌거나 밝은 색이 직접 적혀 있는 곳)을 CSS 글자로 지킨다.
//  1) 시스템이 다크일 때(@media prefers-color-scheme: dark) 같은 이름의 색 변수를 어두운 값으로 다시 정의한다
//  2) :root 밖에는 밝은 색을 직접 적지 않는다(변수를 쓴다). 브랜드 색(플랫폼 배지, 새 회차 배지, 카카오 상태 배지)만 예외
//  3) 입력창·선택 상자·스크롤바 같은 기본 부품도 따라가도록 color-scheme을 선언한다(CSS와 <meta>)
const fs = require("fs");
const path = require("path");
const { ok, done } = require("./harness");
const staticDir = path.join(__dirname, "..", "..", "app", "static");
const css = fs.readFileSync(path.join(staticDir, "style.css"), "utf8");
const html = fs.readFileSync(path.join(staticDir, "index.html"), "utf8");

// :root { ... } 블록 두 개(라이트 기본값, 다크 덮어쓰기)에서 변수 이름과 값을 뽑는다
const withoutComments = css.replace(/\/\*[\s\S]*?\*\//g, "");
const darkMedia = withoutComments.match(/@media\s*\(prefers-color-scheme:\s*dark\)\s*\{\s*:root\s*\{([^}]*)\}\s*\}/);
const lightMatch = withoutComments.match(/(?:^|\})\s*:root\s*\{([^}]*)\}/);
const vars = (body) => Object.fromEntries([...body.matchAll(/(--[\w-]+)\s*:\s*([^;]+);/g)].map((m) => [m[1], m[2].trim()]));
const light = lightMatch ? vars(lightMatch[1]) : {};
const dark = darkMedia ? vars(darkMedia[1]) : {};

// Scenario 0: 이 테스트가 읽는 CSS 모양 — :root 블록 두 개가 "{ 변수들 }" 한 덩어리여야 한다(안에 }나 중첩 규칙이 들어가면 못 읽는다).
// 못 읽으면 아래 검사들이 영문 모를 이유로 실패하므로, 원인을 먼저 알려 준다
ok(!!lightMatch, "라이트 :root { … } 블록을 읽지 못했다 — :root 안에 }나 중첩 규칙이 생기지 않았는지, 이 테스트의 정규식을 맞춰야 하는지 확인");
ok(!!darkMedia, "다크 @media (prefers-color-scheme: dark) { :root { … } } 블록을 읽지 못했다 — 안에 }나 다른 규칙이 섞이지 않았는지, 이 테스트의 정규식을 맞춰야 하는지 확인");

// Scenario 1: 시스템이 다크이면 색 변수를 어두운 값으로 다시 정의한다
ok(!!darkMedia, "@media (prefers-color-scheme: dark) 안에 :root 변수 덮어쓰기가 있다");
ok(Object.keys(light).length > 20, "라이트 기본 변수가 정의돼 있다(상태 배지·칩 색 포함): " + Object.keys(light).length + "개");
const KEEP_SAME = ["--accent", "--warn"]; // 어두운 배경에서도 그대로 읽히는 색(네이버 초록, 주황)
const missingInDark = Object.keys(light).filter((name) => !(name in dark) && !KEEP_SAME.includes(name));
ok(missingInDark.length === 0, "라이트에만 있고 다크에서 다시 정의하지 않은 색 변수가 없다: " + missingInDark.join(", "));
const unknownInDark = Object.keys(dark).filter((name) => !(name in light));
ok(unknownInDark.length === 0, "다크에서만 정의한 변수가 없다(이름 오타 방지): " + unknownInDark.join(", "));
const sameValue = Object.keys(dark).filter((name) => dark[name] === light[name]);
ok(sameValue.length === 0, "다크 값이 라이트와 똑같은 변수가 없다(덮어쓰는 의미가 없다): " + sameValue.join(", "));
ok(dark["--bg"] && dark["--card"] && dark["--text"] && dark["--bg"] !== dark["--text"], "배경/카드/글자 기본 변수는 다크 값이 있다");

// Scenario 2: 쓰는 변수는 모두 정의돼 있다(정의 안 된 변수는 기본값에 기대게 되어 다크에서 밝게 남는다)
const used = new Set([...withoutComments.matchAll(/var\(\s*(--[\w-]+)/g)].map((m) => m[1]));
const NOT_COLOR = /^--(m-|nav-h$|radius$)/; // 색이 아닌 변수: 모바일 치수(--m-*), JS가 값을 넣는 메뉴 높이(--nav-h), 원래부터 정의가 없던 --radius
const undefinedVars = [...used].filter((name) => !(name in light) && !NOT_COLOR.test(name));
ok(undefinedVars.length === 0, "var()로 쓰는 색 변수는 :root에 모두 정의돼 있다: " + undefinedVars.join(", "));
ok(!/var\(\s*--[\w-]+\s*,\s*#/.test(withoutComments), "var()의 기본값으로 밝은 색을 적지 않는다");

// Scenario 3: :root 밖의 규칙에는 색을 직접 적지 않는다(브랜드 색 예외)
// 브랜드 색 예외 목록 — 새 브랜드 색 클래스(예: 새 .kp-* 상태 배지)를 추가하면 여기 정규식도 함께 고친다(DEVELOPMENT.md '다크모드' 절)
const BRAND = /^(\.platform-badge(\.platform-\w+)?|\.badge\.new-episode|\.badge\.new-release|\.kp-(badge|free|owned|locked|waitfree|rental|waitfree-wait|rental-needed|done))$/;
const rest = withoutComments.replace(/(?:^|\})\s*:root\s*\{[^}]*\}/g, "}").replace(/@media\s*\(prefers-color-scheme:\s*dark\)\s*\{\s*:root\s*\{[^}]*\}\s*\}/g, "");
const literal = /#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(|:\s*(?:white|black)\b/;
const offenders = [];
for (const m of rest.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
  const selectors = m[1].trim().split(/\s*,\s*/);
  if (literal.test(m[2]) && !selectors.every((s) => BRAND.test(s.replace(/\s+/g, " ").trim()))) offenders.push(m[1].trim().replace(/\s+/g, " "));
}
ok(offenders.length === 0, ":root 밖에 색을 직접 적은 규칙이 없다(브랜드 색 제외): " + offenders.join(" | "));

// Scenario 4: 기본 부품(입력창, 스크롤바)과 첫 화면 깜빡임
ok(/color-scheme:\s*light dark/.test(lightMatch ? lightMatch[1] : ""), ":root에 color-scheme: light dark");
ok(/<meta\s+name="color-scheme"\s+content="light dark"\s*\/?>/.test(html), "<meta name=color-scheme>: CSS가 로드되기 전에도 다크 배경(흰 화면 깜빡임 방지)");
done();
