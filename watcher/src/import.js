// ダッシュボード（鍵つき）: テレビ・ラジオの番組に、番組のリンク（TVer の番組のページ・radiko の番組のページ）を手で入れる。自分だけが使う
//   GET  /import         … 入力ページ。ページ自体には、データも鍵も無い（開けるが、何も出ない）
//   POST /import/state   … 鍵を確かめて、番組の一覧（data/programs.json）と、今入っているリンクを返す
//   POST /import/save    … 鍵を確かめて、manual/programs.json に、番組の TVer・radiko のリンクを書く。そのあと rss.yml を呼んで、今日の予定に反映する
//
//   POST /import/radio  … 鍵を確かめて、ラジオの確認用データ（data/radio_check.json）と、いまの訂正（manual/radio_fixes.json）を返す
//   POST /import/fix    … 鍵を確かめて、ラジオの訂正（今回だけお休み・毎週外す・局を足す・読み替え・取り下げ）を manual/radio_fixes.json に書き、rss.yml を呼ぶ
//
// 鍵は Worker の DASHBOARD_KEY（secret）。読み書きは GH_DATA_TOKEN（このリポジトリの contents だけ）。どちらも値はチャットに出さない。
// 回ごとのリンク・ゲスト・メモは、入れない（回ごとの TVer は tver.py が自動で入れる）。

const FILE = "manual/programs.json";
const FIXES_FILE = "manual/radio_fixes.json";   // ラジオの訂正（replace・skip・add）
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
  const block = b.block === true;   // 空にして保存するとき、『付けない』印（TVer に無い・radiko の番組のページを付けない）にする。自動で付いた、違うものを外す
  if (block && (tver || radiko)) return { error: "『付けない』のときは、リンクは空にしてください" };
  return { key, tver, radiko, block };
}

// programs.json に、番組のリンクを入れる（空なら消す。TVer を入れたら、「TVer に無い」の印は外す）。名前・種類は、一覧から
export function mergeProgram(file, v, listed) {
  const programs = { ...((file && file.programs) || {}) };
  const cur = { ...(programs[v.key] || { cat: listed.cat, name: listed.name }) };
  for (const [f, val] of [["tver", v.tver], ["radiko", v.radiko]]) {
    if (val) cur[f] = val; else delete cur[f];
  }
  if (v.tver) delete cur.no_tver;
  if (v.radiko) delete cur.no_radiko;
  if (v.block) { if (v.key.startsWith("TV|")) cur.no_tver = true; else cur.no_radiko = true; }   // 自動で付いたものを外す（また自動で付けない）
  programs[v.key] = cur;
  return { ...(file || {}), programs: Object.fromEntries(Object.entries(programs).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))) };
}


// ---------- ラジオの訂正（manual/radio_fixes.json） ----------
const SID_RE = /^[A-Za-z0-9_-]{1,30}$/;
const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;
const SKIP_KEEP_DAYS = 14;   // 日付つきのお休みは、日付から、これだけ過ぎたら、整理する（もう効かない）

// 入力の確認。action: skip（その日だけお休み）・skip_weekly（毎週、その局を外す）・add（局を足す。毎週）・replace（局の読み替え）・remove（取り下げ）
export function validateFix(body) {
  const b = body || {};
  const program = clean(b.program);
  if (!program || program.length > 200) return { error: "番組が正しくありません" };
  const action = String(b.action ?? "");
  const sid = (v) => (SID_RE.test(String(v ?? "")) ? String(v) : null);
  const sids = (a) => (Array.isArray(a) && a.length >= 1 && a.length <= 30 && a.every((x) => sid(x)) ? [...new Set(a.map(String))] : null);
  const note = clean(b.note).slice(0, 200);
  if (action === "skip" || action === "skip_weekly") {
    if (!sid(b.from)) return { error: "局が正しくありません" };
    if (action === "skip") {
      if (!DATE_RE.test(String(b.date ?? ""))) return { error: "日付が正しくありません" };
      return { fix: { kind: "skip", program, from: String(b.from), date: String(b.date), note } };
    }
    return { fix: { kind: "skip", program, from: String(b.from), note } };
  }
  if (action === "add") {
    const to = sids(b.to);
    const delay = Number(b.delay_days ?? 0);
    if (!to) return { error: "足す局が正しくありません" };
    if (!Number.isInteger(delay) || delay < -30 || delay > 30) return { error: "遅れの日数は、-30〜30の整数です" };
    return { fix: { kind: "add", program, to, delay_days: delay, note } };
  }
  if (action === "replace") {
    const to = sids(b.to);
    if (!sid(b.from) || !to) return { error: "局が正しくありません" };
    return { fix: { kind: "replace", program, from: String(b.from), to, note } };
  }
  if (action === "remove") {
    const kind = String(b.kind ?? "");
    if (!["skip", "add", "replace"].includes(kind)) return { error: "取り下げる訂正の種類が正しくありません" };
    const rm = { kind, program };
    if (kind !== "add") { if (!sid(b.from)) return { error: "局が正しくありません" }; rm.from = String(b.from); }
    if (kind === "skip" && b.date) { if (!DATE_RE.test(String(b.date))) return { error: "日付が正しくありません" }; rm.date = String(b.date); }
    if (kind !== "skip") { const to = sids(b.to); if (!to) return { error: "局が正しくありません" }; rm.to = to; }
    return { remove: rm };
  }
  return { error: "操作が正しくありません" };
}

// 同じ訂正かを見分ける印（種類・番組・局・日付）。足す・読み替えは、同じ番組・種類（・局）なら、同じものとして、置き換える
export function fixKey(f) {
  const kind = f.kind || "replace";
  if (kind === "skip") return ["skip", f.program, f.from, f.date || ""].join("|");
  if (kind === "add") return ["add", f.program, [...(f.to || [])].sort().join(",")].join("|");
  return ["replace", f.program, f.from].join("|");
}

// radio_fixes.json に、訂正を足す・取り下げる。日付が過ぎたお休みは、整理する
export function mergeFix(file, v, today) {
  let fixes = [...((file && file.fixes) || [])];
  const old = addDays(today, -SKIP_KEEP_DAYS);
  fixes = fixes.filter((f) => !(f.kind === "skip" && f.date && f.date < old));
  if (v.remove) {
    const k = fixKey(v.remove);
    fixes = fixes.filter((f) => fixKey(f) !== k);
  } else {
    const fix = { ...v.fix };
    if (!fix.note) fix.note = `ダッシュボードから（${today}）`;
    const k = fixKey(fix);
    fixes = fixes.filter((f) => fixKey(f) !== k);
    fixes.push(fix);
  }
  return { ...(file || {}), fixes };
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
  if (r.status === 404) return { file: path === FIXES_FILE ? { fixes: [] } : { programs: {} }, sha: null };
  if (!r.ok) throw new Error(`GitHub ${r.status}（読み込み）`);
  const j = await r.json();
  const bytes = Uint8Array.from(atob(j.content.replace(/\n/g, "")), (c) => c.charCodeAt(0));
  return { file: JSON.parse(new TextDecoder().decode(bytes)), sha: j.sha };
}

async function writeFile(env, file, sha, message, path = FILE) {
  const bytes = new TextEncoder().encode(JSON.stringify(file, null, 1) + "\n");
  let bin = "";
  for (const b of bytes) bin += String.fromCharCode(b);
  const body = { message, content: btoa(bin), branch: "main" };
  if (sha) body.sha = sha;
  return fetch(contentsUrl(env, path), {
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
    return { ...p, tver: c.tver || "", radiko: c.radiko || "", no_tver: !!c.no_tver, no_radiko: !!c.no_radiko, auto_radiko: p.auto_radiko || "" };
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

// ラジオの確認用データ（data/radio_check.json。rss.py が毎回書く）と、いまの訂正（リポジトリの radio_fixes.json。公開の反映より新しい）
async function radioState(req, env, now) {
  let body;
  try { body = await req.json(); } catch { return json(400, { error: "入力が読めません" }); }
  if (!env.DASHBOARD_KEY) return json(500, { error: "鍵が設定されていません（DASHBOARD_KEY）" });
  if (!(await authorized(req, body, env, now.getTime()))) return json(403, { error: "ログインが切れています。鍵を入れてください" }, {});
  let check = { programs: [] };
  try { check = await readAsset(env, "/data/radio_check.json"); } catch { /* まだ作られていない */ }
  const fixes = (await readFile(env, FIXES_FILE)).file.fixes || [];
  return json(200, { today: jstDay(now), updated: check.updated || "", programs: check.programs || [], fixes, withdraw: check.withdraw || [] });
}

async function saveFix(req, env, now, dispatch) {
  if (!env.DASHBOARD_KEY) return json(500, { error: "鍵が設定されていません（DASHBOARD_KEY）" });
  let body;
  try { body = await req.json(); } catch { return json(400, { error: "入力が読めません" }); }
  if (!(await authorized(req, body, env, now.getTime()))) return json(403, { error: "ログインが切れています。鍵を入れてください" }, {});
  const v = validateFix(body);
  if (v.error) return json(400, { error: v.error });
  const what = v.remove ? "取り下げ" : v.fix.kind === "skip" ? (v.fix.date ? "お休み" : "毎週外す") : v.fix.kind === "add" ? "局を足す" : "局の読み替え";
  const prog = (v.remove || v.fix).program;
  for (let attempt = 0; attempt < 2; attempt++) {
    const cur = await readFile(env, FIXES_FILE);
    const next = mergeFix(cur.file, v, jstDay(now));
    const r = await writeFile(env, next, cur.sha, `ダッシュボード: ラジオの訂正（${what}）${prog.slice(0, 40)}`, FIXES_FILE);
    if (r.status === 200 || r.status === 201) {
      let note = "";
      try { await dispatch("rss.yml"); } catch (e) { note = "（保存はできたが、フィードの作り直しを呼べなかった。次の定期実行で反映される）"; }
      return json(200, { ok: true, note, fixes: next.fixes });
    }
    if (r.status !== 409 && r.status !== 422) return json(502, { error: `GitHub ${r.status}（書き込み）` });
  }
  return json(409, { error: "書き込みが重なりました。少し待って、もう一度保存してください" });
}

const PAGE = `<!doctype html>
<html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex">
<link rel="icon" href="/favicon.ico" sizes="any"><link rel="icon" type="image/png" sizes="192x192" href="/icon-192.png"><link rel="apple-touch-icon" href="/apple-touch-icon.png">
<title>ダッシュボード</title>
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
.badge.warn{border-color:#b45f06;color:#b45f06}.badge.fix{border-color:#b45f06;color:#b45f06;font-weight:700}
.tabs{display:flex;gap:6px;margin:14px 0 4px}.tabs button{margin:0;background:none;color:var(--link);border-radius:6px 6px 0 0}.tabs button.on{background:var(--accent);color:#fff}
.st{margin:8px 0 2px;font-weight:700}.air{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:3px 0 3px 8px;font-size:.92rem}
.air .mute{font-size:.85rem}.air button,.cand button,.sec button{margin:0;padding:3px 10px;font-size:.85rem}
.cand{margin:4px 0 4px 8px;font-size:.92rem;display:flex;flex-wrap:wrap;gap:6px;align-items:center}
.cand input[type=number]{width:4.5em;padding:3px 6px}.cand select{padding:3px;font:inherit;background:var(--bg);color:var(--fg);border:1px solid var(--line);border-radius:6px}
.sec h2{font-size:1rem;margin:16px 0 4px}
a.v{font-size:.85rem}
#lksel{box-sizing:border-box;width:100%;padding:8px;font:inherit;background:var(--bg);color:var(--fg);border:1px solid var(--line);border-radius:6px}
#msg{font-weight:700;margin-top:10px}.ok{color:#1a7f37}.ng{color:#c62828}
</style></head><body><main>
<h1>ダッシュボード</h1>
<p class="mute">「番組のリンク」: テレビ・ラジオの番組に、TVer・radiko の番組のページを入れます。「ラジオの訂正」: 公式のラジオの予定と、いまの radiko の番組表を見比べて、違うところを直します。保存すると、次の作り直しで反映されます。ページには、鍵を入れるまで何も出ません。</p>

<label for="key">鍵</label>
<div class="row"><input id="key" type="password" autocomplete="current-password"><button id="login" type="button">ログイン</button></div>
<p class="mute">鍵は、ログインのときだけ入れます。ログインは30日残ります。</p>
<div class="row"><button id="load" type="button" class="sub">一覧を読む</button><button id="logout" type="button" class="sub">ログアウト</button></div>
<p id="msg" role="status"></p>

<div class="tabs"><button type="button" id="tab-link" class="on">番組のリンク</button><button type="button" id="tab-radio">ラジオの訂正</button></div>
<div id="pane-link">
<div class="sec"><h2>ついているもの</h2>
<p class="mute">TVer・radiko の番組のページが、もう付いている番組です（radiko は、自動で付いたものも）。選ぶと、いま付いているものが見えます。違うときは、上書きするか、外します。</p>
<select id="lksel"></select>
<div id="lkcard"></div></div>
<div class="sec"><h2>ついていないもの</h2>
<p class="mute">番組表・検索で見つからなかった番組です。番組のページが分かれば、入れてください。</p>
<div class="chips" id="filters"></div>
<p class="mute" id="count"></p>
<div id="list"></div></div>
</div>
<div id="pane-radio" hidden>
<p class="mute" id="rdinfo"></p>
<div class="chips" id="rdfilters"></div>
<div id="rdfixes" class="sec"></div>
<div id="rdlist"></div>
</div>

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
const FILTERS = [["", "すべて"], ["TV", "テレビ"], ["RADIO", "ラジオ"]];
function drawFilters() {
  const box = $("filters"); box.textContent = "";
  for (const [v, label] of FILTERS) {
    const b = document.createElement("button"); b.type = "button"; b.textContent = label; if (v === filter) b.className = "on";
    b.addEventListener("click", () => { filter = v; drawFilters(); render(); });
    box.appendChild(b);
  }
}
// いま付いているページ（radiko は、手で入れたもの、無ければ自動で付いたもの。『付けない』にしたものは、付いていない）
const eff = (p) => (p.cat === "TV" ? p.tver : (p.radiko || (p.no_radiko ? "" : p.auto_radiko || "")));
const has = (p) => !!eff(p);
const decided = (p) => (p.cat === "TV" ? p.no_tver : p.no_radiko);   // 『TVer に無い』『radiko の番組のページを付けない』にした番組
function field(label, value, placeholder) {
  const l = document.createElement("label"); l.textContent = label;
  const i = document.createElement("input"); i.type = "url"; i.value = value; i.placeholder = placeholder;
  return { l, i };
}
function render() {
  const box = $("list"); box.textContent = "";
  renderLinked();
  const open = programs.filter((p) => !has(p) && !decided(p));
  const shown = open.filter((p) => !filter || p.cat === filter);
  const nd = programs.filter((p) => !has(p) && decided(p)).length;
  $("count").textContent = programs.length ? shown.length + "番組（付いていない" + open.length + "番組／全" + programs.length + "番組。今日の前後のもの）" + (nd ? "。『付けない』にした" + nd + "番組は、ここに出しません" : "") : "";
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
// ついているもの: プルダウンで選ぶと、いま付いているページが見える。上書き・外す
let lkKey = "";
function renderLinked() {
  const sel = $("lksel"); sel.textContent = "";
  const linked = programs.filter(has).sort((a, b) => (a.cat + a.name < b.cat + b.name ? -1 : 1));
  const first = document.createElement("option"); first.value = ""; first.textContent = "（番組を選ぶ・" + linked.length + "番組）"; sel.appendChild(first);
  for (const p of linked) {
    const o = document.createElement("option"); o.value = p.key;
    o.textContent = (p.cat === "TV" ? "テレビ" : "ラジオ") + "　" + p.name + (p.cat === "RADIO" && !p.radiko ? "（自動）" : "");
    if (p.key === lkKey) o.selected = true;
    sel.appendChild(o);
  }
  drawLinked();
}
function drawLinked() {
  const box = $("lkcard"); box.textContent = "";
  const p = programs.find((x) => x.key === lkKey && has(x));
  if (!p) return;
  const card = document.createElement("div"); card.className = "card";
  const t = document.createElement("div"); t.className = "t"; t.textContent = p.name; card.appendChild(t);
  const url = eff(p);
  const cur = document.createElement("p"); cur.className = "mute"; cur.textContent = "いま付いているもの: ";
  const a = document.createElement("a"); a.href = url; a.target = "_blank"; a.rel = "noopener"; a.textContent = url; cur.appendChild(a);
  if (p.cat === "RADIO") cur.appendChild(document.createTextNode(p.radiko ? "（手で入れたもの）" : "（自動で付いたもの）"));
  card.appendChild(cur);
  const f = field("違うときは、上書き", url, p.cat === "TV" ? "https://tver.jp/series/…" : "https://radiko.jp/r_seasons/…");
  card.append(f.l, f.i);
  const s = document.createElement("button"); s.type = "button"; s.textContent = "上書き保存";
  s.addEventListener("click", () => save(p, f.i.value.trim(), s));
  const d = document.createElement("button"); d.type = "button"; d.className = "sub"; d.textContent = "付けない（外す）";
  d.addEventListener("click", () => { if (confirm("「" + p.name + "」の番組のページを外します。自動でも、付けなくなります。")) save(p, "", d, true); });
  card.append(s, d);
  box.appendChild(card);
}
$("lksel").addEventListener("change", () => { lkKey = $("lksel").value; drawLinked(); });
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
async function save(p, url, btn, block) {
  btn.disabled = true; msg("保存しています…");
  try {
    const r = await post("/import/save", { program: p.key, tver: p.cat === "TV" ? url : "", radiko: p.cat === "RADIO" ? url : "", block: block === true });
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
    if (!$("pane-radio").hidden) await loadRadio(true);
  } catch (e) {
    msg("通信できませんでした", "ng");
  } finally {
    $("login").disabled = false;
  }
});
$("load").addEventListener("click", () => { loadList(false); if (!$("pane-radio").hidden) loadRadio(true); });
$("logout").addEventListener("click", async () => {
  await post("/import/logout", {});
  programs = []; render(); msg("ログアウトしました");
});
drawFilters();
loadList(true);
// ---------- ラジオの訂正 ----------
let radio = { programs: [], fixes: [], today: "", withdraw: [] };
// 同じ訂正かを見分ける印（サーバーの fixKey と同じ）
const fkey = (f) => { const k = f.kind || "replace"; return k === "skip" ? ["skip", f.program, f.from, f.date || ""].join("|") : k === "add" ? ["add", f.program, (f.to || []).slice().sort().join(",")].join("|") : ["replace", f.program, f.from].join("|"); };
const withdrawReason = (f) => { const w = radio.withdraw.find((x) => fkey(x.fix) === fkey(f)); return w ? w.reason : ""; };
let rdFilter = "check";
const WD = ["日", "月", "火", "水", "木", "金", "土"];
const wdOf = (d) => WD[new Date(d + "T00:00:00Z").getUTCDay()];
const mdw = (d) => Number(d.slice(5, 7)) + "/" + Number(d.slice(8, 10)) + "(" + wdOf(d) + ")";
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const STATUS = { ok: ["番組表と合う", "done"], mismatch: ["番組表と合わない", "warn"], unchecked: ["番組表の外", ""], skipped: ["お休みに訂正済み", "fix"], replaced: ["読み替え済み", "fix"], no_station: ["局が引けない", "warn"] };
const norm = (s) => String(s || "").normalize("NFKC").toLowerCase().replace(/[^0-9a-zぁ-んァ-ヺー一-龥]/g, "");
const sameProg = (a, b) => norm(a) === norm(b);
const needsCheck = (p) => p.stations.some((s) => (s.extra || []).length > 0 || s.airings.some((a) => a.status === "mismatch" || a.status === "no_station")) || (p.cands || []).length > 0;
const hasFix = (p) => radio.fixes.some((f) => sameProg(f.program, p.program));

const RD_FILTERS = [["check", "要確認"], ["fixed", "訂正あり"], ["all", "すべて"]];
function drawRdFilters() {
  const box = $("rdfilters"); box.textContent = "";
  for (const [v, label] of RD_FILTERS) {
    const b = el("button", v === rdFilter ? "on" : "", label); b.type = "button";
    b.addEventListener("click", () => { rdFilter = v; drawRdFilters(); renderRadio(); });
    box.appendChild(b);
  }
}
async function fix(body, btn) {
  if (btn) btn.disabled = true; msg("保存しています…");
  try {
    const r = await post("/import/fix", body);
    if (!r.ok) { msg(r.j.error || "失敗しました（" + r.status + "）", "ng"); return; }
    radio.fixes = r.j.fixes || radio.fixes;
    msg("保存しました。" + (r.j.note || "放送の予定に反映されるまで、少し待ってください（数分）"), "ok");
    renderRadio();
  } catch (e) { msg("通信できませんでした", "ng"); } finally { if (btn) btn.disabled = false; }
}
function btn(label, onclick, cls) { const b = el("button", cls || "sub", label); b.type = "button"; b.addEventListener("click", () => onclick(b)); return b; }
function fixLabel(f) {
  const kind = f.kind || "replace";
  if (kind === "skip") return "お休み: " + f.from + (f.date ? "　" + mdw(f.date) + " だけ" : "　毎週（放送していない）");
  if (kind === "add") return "局を足す: " + (f.to || []).join("・") + "　公式の放送の" + (f.delay_days || 0) + "日あと";
  return "読み替え: " + f.from + " → " + (f.to || []).join("・");
}
function renderRadio() {
  // いまの訂正（すべて。取り下げ）
  const fx = $("rdfixes"); fx.textContent = "";
  if (radio.fixes.length) {
    fx.appendChild(el("h2", "", "いまの訂正（" + radio.fixes.length + "件）"));
    for (const f of radio.fixes.slice().sort((a, b) => (withdrawReason(b) ? 1 : 0) - (withdrawReason(a) ? 1 : 0))) {
      const d = el("div", "card"); const t = el("div", "t", f.program); t.appendChild(el("span", "badge fix", fixLabel(f))); d.appendChild(t);
      const wr = withdrawReason(f);
      if (wr) { const w = el("p", "", "公式が直したようです: " + wr + "。取り下げて大丈夫か、確かめてください。"); w.style.color = "#1a7f37"; w.style.fontWeight = "700"; d.appendChild(w); }
      if (f.note) d.appendChild(el("p", "mute", f.note));
      d.appendChild(btn("取り下げ", (b) => fix({ action: "remove", kind: f.kind || "replace", program: f.program, from: f.from, date: f.date, to: f.to }, b)));
      fx.appendChild(d);
    }
  }
  const box = $("rdlist"); box.textContent = "";
  const shown = radio.programs.filter((p) => rdFilter === "all" || (rdFilter === "check" ? needsCheck(p) : hasFix(p)));
  $("rdinfo").textContent = radio.programs.length ? shown.length + "番組（全" + radio.programs.length + "番組。今日の前後のラジオ）。公式の予定と、いまの radiko の番組表を比べています。" : "確認用のデータがまだありません（次の作り直しのあとに出ます）";
  for (const p of shown) {
    const card = el("div", "card"); const t = el("div", "t", p.program);
    if (needsCheck(p)) t.appendChild(el("span", "badge warn", "要確認"));
    if (hasFix(p)) t.appendChild(el("span", "badge fix", "訂正あり"));
    card.appendChild(t);
    const official = p.stations.filter((s) => s.sid);
    for (const st of p.stations) {
      card.appendChild(el("div", "st", "公式の局: " + st.name + (st.sid ? "（" + st.sid + "）" : "")));
      if (!st.sid) card.appendChild(el("p", "mute", "局が radiko の局に引けません（ネットワーク名・コミュニティ FM など）。下の「ほかの局」から、足せます。"));
      for (const a of st.airings) {
        const row = el("div", "air");
        row.appendChild(el("span", "", mdw(a.date) + " " + a.start));
        const [lab, cls] = STATUS[a.status] || [a.status, ""];
        row.appendChild(el("span", "badge " + cls, lab));
        if (a.radiko) row.appendChild(el("span", "mute", "番組表: " + a.radiko + (a.actual ? "（" + a.actual + "）" : "")));
        if (a.url) { const l = el("a", "v", "radiko で確認"); l.href = a.url; l.target = "_blank"; l.rel = "noopener"; row.appendChild(l); }
        if (st.sid && a.status !== "skipped" && a.status !== "replaced") row.appendChild(btn("今回だけお休み", (b) => fix({ action: "skip", program: p.program, from: st.sid, date: a.date }, b)));
        card.appendChild(row);
      }
      for (const x of st.extra || []) {
        const row = el("div", "air");
        row.appendChild(el("span", "", mdw(x.date) + " " + x.start));
        row.appendChild(el("span", "badge warn", "公式に無い放送（番組表にはある）"));
        const l = el("a", "v", "radiko で確認"); l.href = x.url; l.target = "_blank"; l.rel = "noopener"; row.appendChild(l);
        card.appendChild(row);
      }
      if (st.sid) {
        const row = el("div", "air");
        row.appendChild(btn("毎週、この局を外す", (b) => fix({ action: "skip_weekly", program: p.program, from: st.sid }, b)));
        const tl = el("a", "v", "この局の番組表データ"); tl.href = "https://api.radiko.jp/program/v3/weekly/" + encodeURIComponent(st.sid) + ".xml"; tl.target = "_blank"; tl.rel = "noopener"; row.appendChild(tl);
        card.appendChild(row);
      }
    }
    const cands = p.cands || [];
    if (cands.length) {
      card.appendChild(el("div", "st", "ほかの局で見つかった（" + (p.scanned || "") + " に探した）"));
      const groups = {};
      for (const c of cands) (groups[c.delay] = groups[c.delay] || []).push(c);
      for (const c of cands) {
        const row = el("div", "cand");
        row.appendChild(el("span", "", c.name + "（" + c.sid + "）毎週" + c.wd + "曜 " + c.time + "〜（" + c.count + "件）「" + c.title + "」"));
        const days = document.createElement("input"); days.type = "number"; days.min = "-30"; days.max = "30"; days.value = c.delay; days.title = "公式の放送から何日あとか";
        row.append(days, el("span", "mute", "日あと"));
        row.appendChild(btn("毎週で足す", (b) => fix({ action: "add", program: p.program, to: [c.sid], delay_days: Number(days.value) }, b)));
        if (official.length) {
          const sel = document.createElement("select");
          for (const s of official) { const o = document.createElement("option"); o.value = s.sid; o.textContent = s.name; sel.appendChild(o); }
          row.append(sel, btn("の代わりにする", (b) => fix({ action: "replace", program: p.program, from: sel.value, to: [c.sid] }, b)));
        }
        card.appendChild(row);
      }
      if (cands.length > 1) {
        for (const [delay, cs] of Object.entries(groups)) {
          if (cs.length < 2) continue;
          card.appendChild(btn("遅れ" + delay + "日の" + cs.length + "局を、まとめて足す", (b) => fix({ action: "add", program: p.program, to: cs.map((c) => c.sid), delay_days: Number(delay) }, b), ""));
        }
      }
    }
    box.appendChild(card);
  }
}
async function loadRadio(quiet) {
  try {
    const r = await post("/import/radio", {});
    if (!r.ok) { if (!quiet) msg(r.status === 403 ? "ログインが切れています。鍵を入れて「ログイン」を押してください" : (r.j.error || "読めませんでした（" + r.status + "）"), "ng"); return false; }
    radio = { programs: r.j.programs || [], fixes: r.j.fixes || [], today: r.j.today, withdraw: r.j.withdraw || [] };
    renderRadio();
    if (!quiet) msg("");
    return true;
  } catch (e) { if (!quiet) msg("通信できませんでした", "ng"); return false; }
}
function showTab(name) {
  $("pane-link").hidden = name !== "link"; $("pane-radio").hidden = name !== "radio";
  $("tab-link").className = name === "link" ? "on" : ""; $("tab-radio").className = name === "radio" ? "on" : "";
  if (name === "radio") loadRadio(true);
}
$("tab-link").addEventListener("click", () => showTab("link"));
$("tab-radio").addEventListener("click", () => showTab("radio"));
drawRdFilters();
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
  if (req.method === "POST" && url.pathname === "/import/radio") return guard("state", () => radioState(req, env, now));
  if (req.method === "POST" && url.pathname === "/import/fix") return guard("save", () => saveFix(req, env, now, dispatch));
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
