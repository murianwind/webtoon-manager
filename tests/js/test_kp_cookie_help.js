// 카카오페이지 로그인 쿠키의 "?" 도움말 — 같은 계정으로 브라우저/다른 기기에서 새로 로그인하면 이 쿠키가 끊길 수 있다는 안내와,
// 쿠키를 받을 때의 권장 방법(시크릿 창/별도 프로필, export 뒤엔 그 브라우저에서 로그아웃·재로그인 않기)이 들어 있다.
const fs = require("fs");
const path = require("path");
const { ok, done } = require("./harness");
const html = fs.readFileSync(path.join(__dirname, "..", "..", "app", "static", "index.html"), "utf8");
const m = html.match(/<label for="kp-cookie-json">[\s\S]*?<span class="help-text" id="(help-text-\d+)"[^>]*>([\s\S]*?)<\/span><\/span>/);
ok(!!m, "쿠키 입력칸의 도움말을 찾았다");
const text = m ? m[2].replace(/<[^>]+>/g, "") : "";
ok(/새로 로그인/.test(text) && /끊길 수/.test(text), "새로 로그인하면 쿠키가 끊길 수 있다는 안내가 있다");
ok(/시크릿|별도.{0,6}프로필/.test(text), "시크릿 창이나 별도 프로필에서 받으라는 권장이 있다");
ok(/로그아웃|다시 로그인/.test(text) && /export/.test(text), "export한 뒤에는 그 브라우저에서 로그아웃/재로그인하지 않는다는 안내가 있다");
ok(/30초/.test(text) && /3초/.test(text), "재확인 대기가 자동 실행·다운로드는 30초, 화면에서 확인할 때는 3초라고 적혀 있다");
ok(/Cookie-Editor/.test(text) && /디스코드/.test(text), "기존 안내(Cookie-Editor, 디스코드 알림)는 그대로 있다");
ok(!/SECRET/.test(text), "도움말에 비밀 값이 없다");
done();
