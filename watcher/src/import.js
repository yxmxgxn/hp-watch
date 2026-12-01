// ダッシュボード（鍵つき）: テレビ・ラジオの番組に、番組のリンク（TVer の番組のページ・radiko の番組のページ）を手で入れる。自分だけが使う
//   GET  /import         … 入力ページ。ページ自体には、データも鍵も無い（開けるが、何も出ない）
//   POST /import/state   … 鍵を確かめて、番組の一覧（data/programs.json）と、今入っているリンクを返す
//   POST /import/save    … 鍵を確かめて、manual/programs.json に、番組の TVer・radiko のリンクを書く。そのあと rss.yml を呼んで、今日の予定に反映する
//
// 鍵は Worker の DASHBOARD_KEY（secret）。読み書きは GH_DATA_TOKEN（このリポジトリの contents だけ）。どちらも値はチャットに出さない。
// 回ごとのリンク・ゲスト・メモは、入れない（回ごとの TVer は tver.py が自動で入れる）。

const FILE = "manual/programs.json";
const UA = "hello-rss-import";
const KEY_RE = /^(TV|RADIO)\|.{1,200}$/;
const TVER_RE = /^https:\/\/tver\.jp\/series\/[A-Za-z0-9]+\/?$/;
const RADIKO_RE = /^https:\/\/radiko\.jp\/r_seasons\/\d+\/?$/;

const json = (status, body, extra = {}) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store", ...extra } });

// ログイン（鍵を1回入れると、ブラウザに30日残る）。Cookie は、鍵から作った印（HMAC）。鍵を変えると、全部のログインが切れる
const COOKIE = "hr_import";
const SESSION_DAYS = 30;
const enc = (s) => new TextEncoder().encode(s);
async function sign(secret, msg) {
  const k = await crypto.subtle.importKey("raw", enc(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const sig = new Uint8Array(await crypto.subtle.sign("HMAC", k, enc(msg)));
  let bin = "";
  for (const b of sig) bin += String.fromCharCode(b);
  return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}
export async function makeSession(secret, nowMs) {
  const exp = String(nowMs + SESSION_DAYS * 86400e3);
  return `${exp}.${await sign(secret, "import:" + exp)}`;
}
export async function validSession(secret, token, nowMs) {
  if (!secret || typeof token !== "string") return false;
  const [exp, sig] = token.split(".");
  if (!exp || !sig || !/^\d+$/.test(exp) || Number(exp) < nowMs) return false;
  return sameKey(sig, await sign(secret, "import:" + exp));
}
export function cookieValue(header, name) {
  for (const part of String(header || "").split(";")) {
    const i = part.indexOf("=");
    if (i > 0 && part.slice(0, i).trim() === name) return part.slice(i + 1).trim();
  }
  return "";
}

// JST の日付（YYYY-MM-DD）と、その何日後か
export function jstDay(now) {
  return new Date(now.getTime() + 9 * 3600e3).toISOString().slice(0, 10);
}
export function addDays(day, n) {
  const d = new Date(day + "T00:00:00Z");
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}

async function sameKey(given, expected) {
  if (typeof given !== "string" || !expected) return false;
  const enc = new TextEncoder();
  const a = new Uint8Array(await crypto.subtle.digest("SHA-256", enc.encode(given)));
  const b = new Uint8Array(await crypto.subtle.digest("SHA-256", enc.encode(expected)));
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a[i] ^ b[i];
  return diff === 0;
}


const clean = (s) => String(s ?? "").replace(/[\u0000-\u001f\u007f]/g, " ").replace(/\s+/g, " ").trim();

// 入力の確認。program は番組のキー（テレビ|ラジオ + 名前）、tver・radiko は番組のページの URL（空なら消す）
export function validate(body) {
  const b = body || {};
  const key = String(b.program ?? "");
  if (!KEY_RE.test(key)) return { error: "番組が正しくありません" };
  const tver = clean(b.tver), radiko = clean(b.radiko);
  if (tver && !TVER_RE.test(tver)) return { error: "TVer は、番組のページ（https://tver.jp/series/…）を入れてください" };
  if (radiko && !RADIKO_RE.test(radiko)) return { error: "radiko は、番組のページ（https://radiko.jp/r_seasons/番号）を入れてください" };
  if (radiko && !key.startsWith("RADIO|")) return { error: "radiko は、ラジオの番組だけです" };
  if (tver && !key.startsWith("TV|")) return { error: "TVer は、テレビの番組だけです" };
  return { key, tver, radiko };
}

// programs.json に、番組のリンクを入れる（空なら消す。TVer を入れたら、「TVer に無い」の印は外す）。名前・種類は、一覧から
export function mergeProgram(file, v, listed) {
  const programs = { ...((file && file.programs) || {}) };
  const cur = { ...(programs[v.key] || { cat: listed.cat, name: listed.name }) };
  for (const [f, val] of [["tver", v.tver], ["radiko", v.radiko]]) {
    if (val) cur[f] = val; else delete cur[f];
  }
  if (v.tver) delete cur.no_tver;
  programs[v.key] = cur;
  return { ...(file || {}), programs: Object.fromEntries(Object.entries(programs).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))) };
}


async function readAsset(env, path) {
  const r = await env.ASSETS.fetch(new Request(new URL(path, "https://assets.invalid")));
  if (!r.ok) throw new Error(`${path}: ${r.status}`);
  return r.json();
}

const ghHeaders = (env) => ({
  Authorization: `Bearer ${env.GH_DATA_TOKEN}`,
  Accept: "application/vnd.github+json",
  "X-GitHub-Api-Version": "2022-11-28",
  "User-Agent": UA,
});
const contentsUrl = (env, path = FILE) => `https://api.github.com/repos/${env.GH_REPO}/contents/${path}`;


async function readFile(env, path = FILE) {
  const r = await fetch(contentsUrl(env, path), { headers: ghHeaders(env) });
  if (r.status === 404) return { file: { programs: {} }, sha: null };
  if (!r.ok) throw new Error(`GitHub ${r.status}（読み込み）`);
  const j = await r.json();
  const bytes = Uint8Array.from(atob(j.content.replace(/\n/g, "")), (c) => c.charCodeAt(0));
  return { file: JSON.parse(new TextDecoder().decode(bytes)), sha: j.sha };
}

async function writeFile(env, file, sha, message) {
  const bytes = new TextEncoder().encode(JSON.stringify(file, null, 1) + "\n");
  let bin = "";
  for (const b of bytes) bin += String.fromCharCode(b);
  const body = { message, content: btoa(bin), branch: "main" };
  if (sha) body.sha = sha;
  return fetch(contentsUrl(env), {
    method: "PUT",
    headers: { ...ghHeaders(env), "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

// 鍵（本文に入れた場合）か、ログインの Cookie のどちらかが合えば通す
async function authorized(req, body, env, nowMs) {
  if (await sameKey(body && body.key, env.DASHBOARD_KEY)) return true;
  return validSession(env.DASHBOARD_KEY, cookieValue(req.headers.get("cookie"), COOKIE), nowMs);
}

// 番組の一覧（data/programs.json。rss.py が毎回書く）。今入っているリンクは、リポジトリの programs.json を優先する（公開の反映より新しい）
async function state(req, env, now) {
  let body;
  try { body = await req.json(); } catch { return json(400, { error: "入力が読めません" }); }
  if (!env.DASHBOARD_KEY) return json(500, { error: "鍵が設定されていません（DASHBOARD_KEY）" });
  if (!(await authorized(req, body, env, now.getTime()))) return json(403, { error: "ログインが切れています。鍵を入れてください" }, {});
  const listed = (await readAsset(env, "/data/programs.json")).programs || [];
  const cur = (await readFile(env)).file.programs || {};
  const programs = listed.map((p) => {
    const c = cur[p.key] || {};
    return { ...p, tver: c.tver || "", radiko: c.radiko || "", no_tver: !!c.no_tver };
  });
  return json(200, { today: jstDay(now), programs });
}

async function saveEntry(req, env, now, dispatch) {
  if (!env.DASHBOARD_KEY) return json(500, { error: "鍵が設定されていません（DASHBOARD_KEY）" });
  let body;
  try { body = await req.json(); } catch { return json(400, { error: "入力が読めません" }); }
  if (!(await authorized(req, body, env, now.getTime()))) return json(403, { error: "ログインが切れています。鍵を入れてください" }, {});

  const v = validate(body);
  if (v.error) return json(400, { error: v.error });
  const listed = ((await readAsset(env, "/data/programs.json")).programs || []).find((p) => p.key === v.key);
  if (!listed) return json(400, { error: "その番組が、一覧に見つかりません（フィードを作り直すと、出るようになります）" });

  for (let attempt = 0; attempt < 2; attempt++) {
    const cur = await readFile(env);
    const next = mergeProgram(cur.file, v, listed);
    const r = await writeFile(env, next, cur.sha, `ダッシュボード: ${listed.name} の番組のリンクを更新`);
    if (r.status === 200 || r.status === 201) {
      let note = "";
      try {
        await dispatch("rss.yml");
      } catch (e) {
        note = "（保存はできたが、フィードの作り直しを呼べなかった。次の定期実行で反映される）";
      }
      return json(200, { ok: true, note });
    }
    if (r.status !== 409 && r.status !== 422) return json(502, { error: `GitHub ${r.status}（書き込み）` });
    // 409: ほかの書き込みと重なった。読み直してもう一度
  }
  return json(409, { error: "書き込みが重なりました。少し待って、もう一度保存してください" });
}

const PAGE = `<!doctype html>
<html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex">
<link rel="icon" href="/favicon.ico" sizes="any"><link rel="icon" type="image/png" sizes="192x192" href="/icon-192.png"><link rel="apple-touch-icon" href="/apple-touch-icon.png"><meta name="theme-color" content="#0080cb">
<title>番組のリンクを入れる</title>
<style>
:root{--bg:#fff;--fg:#222;--mute:#666;--line:#ddd;--accent:#0080cb;--link:#0074bb;--card:#f6f7f9}
@media (prefers-color-scheme:dark){:root{--bg:#161616;--fg:#e8e8e8;--mute:#999;--line:#333;--accent:#0080cb;--link:#55b4ee;--card:#202124}}
body{margin:0;padding:20px 16px 56px;background:var(--bg);color:var(--fg);font:15px/1.6 "Noto Sans JP",system-ui,sans-serif}
main{max-width:680px;margin:0 auto}h1{font-size:1.25rem;margin:0 0 6px}
p,.mute{color:var(--mute);margin:4px 0}
input{box-sizing:border-box;width:100%;padding:8px;border:1px solid var(--line);border-radius:6px;background:var(--bg);color:var(--fg);font:inherit}
label{display:block;margin:10px 0 4px;font-weight:700}
button{padding:8px 14px;border:1px solid var(--accent);border-radius:6px;background:var(--accent);color:#fff;font:inherit;cursor:pointer;margin:6px 6px 0 0}
button.sub{background:none;color:var(--link)}button:disabled{opacity:.5}
.row{display:flex;gap:8px;align-items:center}.row input{flex:1}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}
.chips button{margin:0;padding:5px 12px;border-radius:14px;background:none;color:var(--link)}
.chips button.on{background:var(--accent);color:#fff}
.card{border:1px solid var(--line);border-radius:8px;margin-top:10px;padding:8px 12px;background:var(--card)}.card .t{font-weight:700;word-break:break-all}
.badge{display:inline-block;font-size:.8rem;padding:1px 8px;border-radius:10px;border:1px solid var(--line);color:var(--mute);margin-left:6px}
.badge.done{border-color:var(--accent);color:var(--link)}
#msg{font-weight:700;margin-top:10px}.ok{color:#1a7f37}.ng{color:#c62828}
</style></head><body><main>
<h1>番組のリンクを入れる</h1>
<p class="mute">テレビ・ラジオの番組に、TVer の番組のページと radiko の番組のページを入れます。保存すると、今日の予定のページと、新しく出るフィードの記事に付きます（次の作り直しで反映）。ページには、鍵を入れるまで何も出ません。</p>

<label for="key">鍵</label>
<div class="row"><input id="key" type="password" autocomplete="current-password"><button id="login" type="button">ログイン</button></div>
<p class="mute">鍵は、ログインのときだけ入れます。ログインは30日残ります。</p>
<div class="row"><button id="load" type="button" class="sub">一覧を読む</button><button id="logout" type="button" class="sub">ログアウト</button></div>
<p id="msg" role="status"></p>

<div class="chips" id="filters"></div>
<p class="mute" id="count"></p>
<div id="list"></div>

<script>
const $ = (id) => document.getElementById(id);
const KEY = () => $("key").value;
let programs = [];
let filter = "";
const msg = (t, cls) => { $("msg").className = cls || ""; $("msg").textContent = t; };
const post = async (path, body) => {
  const r = await fetch(path, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({}));
  return { ok: r.ok, status: r.status, j };
};
const FILTERS = [["", "すべて"], ["TV", "テレビ"], ["RADIO", "ラジオ"], ["NONE", "リンクが無い"]];
function drawFilters() {
  const box = $("filters"); box.textContent = "";
  for (const [v, label] of FILTERS) {
    const b = document.createElement("button"); b.type = "button"; b.textContent = label; if (v === filter) b.className = "on";
    b.addEventListener("click", () => { filter = v; drawFilters(); render(); });
    box.appendChild(b);
  }
}
const has = (p) => (p.cat === "TV" ? !!p.tver : !!p.radiko);
function field(label, value, placeholder) {
  const l = document.createElement("label"); l.textContent = label;
  const i = document.createElement("input"); i.type = "url"; i.value = value; i.placeholder = placeholder;
  return { l, i };
}
function render() {
  const box = $("list"); box.textContent = "";
  const shown = programs.filter((p) => !filter || (filter === "NONE" ? !has(p) : p.cat === filter));
  $("count").textContent = programs.length ? shown.length + "番組（全" + programs.length + "番組。今日の前後のもの）" : "";
  for (const p of shown) {
    const card = document.createElement("div"); card.className = "card";
    const t = document.createElement("div"); t.className = "t"; t.textContent = p.name;
    const b = document.createElement("span"); b.className = "badge" + (has(p) ? " done" : ""); b.textContent = (p.cat === "TV" ? "テレビ" : "ラジオ") + (has(p) ? "・入力済み" : "");
    t.appendChild(b); card.appendChild(t);
    const f = p.cat === "TV" ? field("TVer の番組のページ", p.tver, "https://tver.jp/series/…") : field("radiko の番組のページ", p.radiko, "https://radiko.jp/r_seasons/…");
    card.append(f.l, f.i);
    if (p.cat === "TV" && p.no_tver) { const n = document.createElement("p"); n.className = "mute"; n.textContent = "TVer に無い番組として、探していません。入れると、その印は外れます。"; card.appendChild(n); }
    const s = document.createElement("button"); s.type = "button"; s.textContent = "保存";
    s.addEventListener("click", () => save(p, f.i.value.trim(), s));
    card.appendChild(s);
    box.appendChild(card);
  }
}
async function loadList(quiet) {
  try {
    const r = await post("/import/state", {});
    if (!r.ok) {
      if (!quiet) msg(r.status === 403 ? "ログインが切れています。鍵を入れて「ログイン」を押してください" : (r.j.error || "読めませんでした（" + r.status + "）"), "ng");
      return false;
    }
    programs = r.j.programs || [];
    render();
    if (!quiet) msg("");
    return true;
  } catch (e) {
    if (!quiet) msg("通信できませんでした", "ng");
    return false;
  }
}
async function save(p, url, btn) {
  btn.disabled = true; msg("保存しています…");
  try {
    const r = await post("/import/save", { program: p.key, tver: p.cat === "TV" ? url : "", radiko: p.cat === "RADIO" ? url : "" });
    if (!r.ok) { msg(r.j.error || "失敗しました（" + r.status + "）", "ng"); return; }
    msg("保存しました。" + (r.j.note || "今日の予定に反映されるまで、少し待ってください"), "ok");
    await loadList(true);
  } catch (e) {
    msg("通信できませんでした", "ng");
  } finally {
    btn.disabled = false;
  }
}
$("login").addEventListener("click", async () => {
  $("login").disabled = true;
  try {
    const r = await post("/import/login", { key: KEY() });
    if (!r.ok) { msg(r.j.error || "ログインできませんでした（" + r.status + "）", "ng"); return; }
    $("key").value = "";
    msg("ログインしました");
    await loadList(false);
  } catch (e) {
    msg("通信できませんでした", "ng");
  } finally {
    $("login").disabled = false;
  }
});
$("load").addEventListener("click", () => loadList(false));
$("logout").addEventListener("click", async () => {
  await post("/import/logout", {});
  programs = []; render(); msg("ログアウトしました");
});
drawFilters();
loadList(true);
</script>
</main></body></html>
`;

// Worker の入口から呼ぶ。対象外なら null を返す
export async function importRoutes(req, env, { now, dispatch }) {
  const url = new URL(req.url);
  if (req.method === "GET" && url.pathname === "/import") {
    return new Response(PAGE, { headers: { "content-type": "text/html; charset=utf-8", "cache-control": "no-store" } });
  }
  if (req.method === "POST" && url.pathname === "/import/login") return guard("login", () => login(req, env, now));
  if (req.method === "POST" && url.pathname === "/import/logout") return json(200, { ok: true }, { "set-cookie": `${COOKIE}=; Path=/import; Max-Age=0; HttpOnly; Secure; SameSite=Strict` });
  if (req.method === "POST" && url.pathname === "/import/state") return guard("state", () => state(req, env, now));
  if (req.method === "POST" && url.pathname === "/import/save") return guard("save", () => saveEntry(req, env, now, dispatch));
  return null;
}

async function login(req, env, now) {
  if (!env.DASHBOARD_KEY) return json(500, { error: "鍵が設定されていません（DASHBOARD_KEY）" });
  let body;
  try { body = await req.json(); } catch { return json(400, { error: "入力が読めません" }); }
  if (!(await sameKey(body && body.key, env.DASHBOARD_KEY))) return json(403, { error: "鍵が違います" });
  const tok = await makeSession(env.DASHBOARD_KEY, now.getTime());
  return json(200, { ok: true }, { "set-cookie": `${COOKIE}=${tok}; Path=/import; Max-Age=${SESSION_DAYS * 86400}; HttpOnly; Secure; SameSite=Strict` });
}

// 途中で例外が出ても、画面に読める理由を返す（GitHub の応答の番号など。鍵や中身は出さない）
async function guard(name, fn) {
  try {
    return await fn();
  } catch (e) {
    const why = (e && e.message) || String(e);
    console.error(`import ${name}: ${why}`);
    return json(502, { error: `${name === "state" ? "一覧" : "保存"}で失敗しました: ${why}` });
  }
}
