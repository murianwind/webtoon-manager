// 설정 > 작가 자동 등록 — 저장 버튼 없이 체크를 바꾸면 바로 저장하고, 저장에 실패하면 화면을 되돌린다.
const { makeApp, idle, ok, done } = require("./harness");
(async () => {
  const server = { enabled: true, posts: [], fail: false };
  const { w, run } = makeApp({
    "/api/settings/author-auto-register": (opts) => {
      if (opts && opts.method === "POST") {
        if (server.fail) throw new Error("저장 실패");
        server.enabled = JSON.parse(opts.body).enabled; server.posts.push(server.enabled);
      }
      return { enabled: server.enabled };
    },
  });
  await idle();
  const $ = (id) => w.document.getElementById(id);
  const box = $("author-auto-register-toggle"), result = $("author-auto-register-save-result");
  const flip = async (value) => { box.checked = value; box.dispatchEvent(new w.Event("change")); await idle(); };
  run("loadAuthorAutoRegisterSetting();"); await idle();
  ok(box.checked === true && !$("btn-save-author-auto-register"), "서버 값이 보이고 저장 버튼이 없다");
  await flip(false);
  ok(JSON.stringify(server.posts) === "[false]" && /저장/.test(result.textContent), "바꾸면 바로 저장: " + JSON.stringify(server.posts));
  server.fail = true; await flip(true);
  ok(box.checked === false && /저장 실패/.test(result.textContent), "실패하면 되돌리고 이유를 보여 준다: " + result.textContent);
  done();
})();
