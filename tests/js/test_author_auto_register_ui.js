// 설정 > 작가 자동 등록 — 저장 버튼 없이 체크를 바꾸면 바로 저장하고, 저장에 실패하면 화면을 되돌린다.
const { makeApp, idle, ok, done } = require("./harness");
(async () => {
  const server = { enabled: true, posts: [], fail: false, hold: null };
  const { w, run } = makeApp({
    "/api/settings/author-auto-register": async (opts) => {
      if (opts && opts.method === "POST") {
        if (server.hold) await server.hold;
        if (server.failLate) throw new Error("저장 실패");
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
  // 저장 응답이 오기 전에는 다시 누를 수 없다(늦게 실패한 요청이 새 선택을 뒤집지 않게)
  server.fail = false; let release; server.hold = new Promise((r) => { release = r; });
  box.checked = true; box.dispatchEvent(new w.Event("change"));
  ok(box.disabled === true, "저장 중에는 잠긴다");
  release(); server.hold = null; await idle();
  ok(box.disabled === false && box.checked === true, "응답 뒤에는 다시 누를 수 있다");
  // 저장 중에 설정을 다시 불러와 화면이 덮어써진 뒤 저장이 실패해도, 화면은 서버 값(변경 전)으로 남는다
  server.enabled = true; box.checked = false; server.failLate = true; server.hold = new Promise((r) => { release = r; });
  box.dispatchEvent(new w.Event("change"));
  box.checked = true; // 다시 불러온 서버 값(켜짐)
  release(); server.hold = null; await idle();
  ok(box.checked === true, "실패 후에도 서버 값(켜짐)");
  done();
})();
