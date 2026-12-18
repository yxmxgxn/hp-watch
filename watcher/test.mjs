// 手元の確認: NODE_USE_ENV_PROXY=1 node watcher/test.mjs
// 公式サイトへの HEAD は本物、GitHub と Discord への呼び出しは偽物
import watcher, { run, builtRecently } from "./src/index.js";
import { parseRss } from "./src/ameblo.js";
import { parseAtom } from "./src/youtube.js";
import { compact, norm as normJa } from "./src/text.js";

const realFetch = globalThis.fetch;
let calls = [];
let githubStatus = 204;
let failAmeba = false;
let failYoutube = false;
let official = null; // null: 公式は本物。{ version, etags: {ファイル名: ETag} }: 公式（ハロプロ・JPROOM）を偽物にする
globalThis.fetch = async (url, opts = {}) => {
  const u = String(url);
  if (official && (u.startsWith("https://helloproject.com/") || u.startsWith("https://www.jp-r.co.jp/"))) {
    if (u.endsWith("/schedule/")) return new Response(`<html>&quot;versionDir&quot;:[0,&quot;${official.version}&quot;]</html>`);
    const f = (u.match(/\/json\/[^/]+\/(.+)$/) || [])[1];
    const etag = f && official.etags[f];
    return etag ? new Response(null, { status: 200, headers: { etag } }) : new Response("no", { status: 404 });
  }
  if (failAmeba && u.startsWith("https://rssblog.ameba.jp/")) return new Response("x", { status: 500 });
  if (failYoutube && u.startsWith("https://www.youtube.com/feeds/")) return new Response("x", { status: 500 });
  if (u.startsWith("https://api.github.com/") || u.startsWith("https://discord.test/")) {
    calls.push({ url: u, opts });
    return new Response(githubStatus === 204 ? null : "boom", { status: u.includes("discord") ? 204 : githubStatus });
  }
  return realFetch(url, opts);
};
const env = { GH_REPO: "o/r", GH_TOKEN: "tok", DISCORD_WEBHOOK_URL: "https://discord.test/hook" };
const assert = (c, m) => { if (!c) { console.error("NG:", m); process.exit(1); } console.log("ok:", m); };
const gh = () => calls.filter((c) => c.url.includes("api.github.com")).map((c) => c.url.split("/workflows/")[1].split("/")[0]);

// 本物のサイトの Last-Modified を基準にする
const head = await realFetch("https://helloproject.com/schedule/", { method: "HEAD" });
const lm = new Date(head.headers.get("last-modified"));
console.log("公式の最後の更新:", lm.toISOString());
const at = (min) => new Date(lm.getTime() + min * 60000);

assert((await builtRecently("https://helloproject.com/schedule/", at(5)))?.getTime() === lm.getTime(), "更新の5分後 → 直近の更新として検知");
assert((await builtRecently("https://helloproject.com/schedule/", at(90))) === null, "更新の90分後 → 検知しない");

// 公式（ハロプロ・JPROOM）は15分ごとに作り直されるので、時刻ではなく、JSON の ETag（中身のハッシュ）で「変わった」を見る
const Y = new Date(at(5).getTime() + 9 * 3600e3).getUTCFullYear();
const NEWS = `${Y}_news_list.json`, SCHED = `${Y}_schedules.json`;
const watched = (n, s) => ({ "https://helloproject.com": { [NEWS]: n, [SCHED]: s }, "https://www.jp-r.co.jp": { [NEWS]: n, [SCHED]: s } });
const kenvOf = (w) => ({ ...env, ASSETS: { fetch: async () => (w ? Response.json(w) : new Response("no", { status: 404 })) } });
official = { version: "V1", etags: { [NEWS]: '"n1"', [SCHED]: '"s1"' } };

calls = []; let s = await run("*/15 * * * *", kenvOf(watched('"n1"', '"s1"')), at(5));
assert(gh().length === 0, "公式を15分ごとに作り直しても、ETag が同じなら（中身が同じなら）何も呼ばない");
calls = []; s = await run("*/15 * * * *", kenvOf(watched('"n1"', '"s0"')), at(5));
assert(JSON.stringify(gh()) === '["rss.yml"]', "スケジュールの ETag が違えば（中身が変わったら）rss.yml を呼ぶ（2サイトとも違っても1回だけ）");
const c = calls[0];
assert(c.url === "https://api.github.com/repos/o/r/actions/workflows/rss.yml/dispatches", "呼び出し先のURL");
assert(c.opts.method === "POST" && c.opts.headers.Authorization === "Bearer tok" && JSON.parse(c.opts.body).ref === "main", "POST・トークン・ref=main");

calls = []; await run("*/15 * * * *", kenvOf(watched('"n0"', '"s1"')), at(5));
assert(JSON.stringify(gh()) === '["rss.yml"]', "お知らせの ETag が違えば rss.yml を呼ぶ");
calls = []; await run("*/15 * * * *", kenvOf(null), at(5));
assert(JSON.stringify(gh()) === '["rss.yml"]', "記録（data/watch.json）が無ければ、1回呼ぶ（初回）");
{
  const only = { "https://helloproject.com": { [NEWS]: '"n1"', [SCHED]: '"s1"' } };
  calls = []; await run("*/15 * * * *", kenvOf(only), at(5));
  assert(JSON.stringify(gh()) === '["rss.yml"]', "片方のサイト（JPROOM）の記録が無ければ、呼ぶ");
}
official = { version: "V2", etags: {} };
calls = []; s = await run("*/15 * * * *", kenvOf(watched('"n1"', '"s1"')), at(5));
assert(gh().length === 0 && s.errors.length === 2, "今年のJSONが取れなければ、呼ばずに、エラーとして記録する（Discord には出さない）");
official = { version: "V1", etags: { [NEWS]: '"n1"', [SCHED]: '"s1"' } };

calls = []; await run("0 9 * * *", env, at(90));
assert(JSON.stringify(gh()) === '["hpwatch.yml","profiles.yml","tver.yml"]', "18:00 JST は hpwatch.yml・profiles.yml・tver.yml を別々に呼ぶ");

calls = []; await run("0 20 * * *", env, at(90));
assert(JSON.stringify(gh()) === '["rss.yml","tver.yml"]', "05:00 JST は rss.yml・tver.yml");

// 12:00 と 23:30（JST）は、15分おきの実行の中で、tver.yml も呼ぶ（5:00・18:00 と合わせて、1日4回）
{
  const jst = (hm) => new Date(`2026-11-19T${hm}:00+09:00`);
  for (const hm of ["12:00", "23:30"]) {
    calls = []; await run("*/15 * * * *", kenvOf(watched('"n1"', '"s1"')), jst(hm));
    assert(JSON.stringify(gh()) === '["tver.yml"]', `${hm} JST の更新の検知の回は、tver.yml も呼ぶ（公式が変わっていなければ、それだけ）`);
  }
  for (const hm of ["12:15", "11:45", "23:45", "00:00"]) {
    calls = []; await run("*/15 * * * *", kenvOf(watched('"n1"', '"s1"')), jst(hm));
    assert(gh().length === 0, `${hm} JST は、tver.yml を呼ばない`);
  }
  calls = []; await run("*/15 * * * *", kenvOf(watched('"n1"', '"s0"')), jst("12:00"));
  assert(JSON.stringify(gh().sort()) === '["rss.yml","tver.yml"]', "12:00 に公式も変わっていれば、rss.yml も呼ぶ");
}

// 止まっていないかの見張り（data/health.json の built が、26時間以上前なら、毎日 07:00・19:00 JST の回に、Discord に知らせる）
{
  const jstAt = (hm) => new Date(`2026-11-19T${hm}:00+09:00`);
  const withBuilt = (built) => ({ ...env, ASSETS: { fetch: async (req) => (String(req.url).endsWith("/data/health.json") ? Response.json({ built }) : Response.json(watched('"n1"', '"s1"'))) } });
  const discord = () => calls.filter((x) => x.url.includes("discord.test")).length;
  calls = []; await run("*/15 * * * *", withBuilt("2026-11-17T20:00:00+09:00"), jstAt("07:00"));
  assert(discord() === 1, "見張り: 最後に作ったのが26時間以上前なら、07:00 JST に Discord に知らせる");
  calls = []; await run("*/15 * * * *", withBuilt("2026-11-17T20:00:00+09:00"), jstAt("19:00"));
  assert(discord() === 1, "見張り: 19:00 JST にも知らせる（1日2回まで）");
  calls = []; await run("*/15 * * * *", withBuilt("2026-11-17T20:00:00+09:00"), jstAt("07:15"));
  assert(discord() === 0, "見張り: それ以外の時刻は、鳴らさない（15分おきに鳴らない）");
  calls = []; await run("*/15 * * * *", withBuilt("2026-11-19T05:03:00+09:00"), jstAt("07:00"));
  assert(discord() === 0, "見張り: 26時間より新しければ（毎朝の作り直しが動いていれば）、鳴らさない");
  calls = []; await run("*/15 * * * *", withBuilt("2026-11-18T05:03:00+09:00"), jstAt("07:00"));
  assert(discord() === 0, "見張り: 26時間に満たなければ（約26時間前）、鳴らさない");
  calls = []; await run("*/15 * * * *", kenvOf(null), jstAt("07:00"));
  assert(discord() === 0, "見張り: data/health.json が無ければ（入れた直後）、鳴らさない");
}

calls = []; await run("0 3 * * *", env, at(5));
assert(calls.length === 0, "知らない時刻の cron は何もしない");

// 失敗: 401 はやり直さず、Discord に知らせる（毎時の最初の15分だけ）
githubStatus = 401; calls = [];
s = await run("0 9 * * *", env, new Date("2026-11-19T09:00:00Z"));
assert(s.failed.length === 3 && gh().length === 3, "401 はやり直さない（3作業×1回）");
assert(calls.filter((x) => x.url.includes("discord")).length === 1, "失敗を Discord に1回知らせる");
calls = []; await run("*/15 * * * *", kenvOf(watched('"n1"', '"s0"')), at(5)); // 更新の検知で呼ぶ回。時刻（:30 など）に関係なく知らせる
assert(calls.filter((x) => x.url.includes("discord")).length === 1, "どの時刻の失敗でも Discord に知らせる");
calls = []; await run("0 9 * * *", { ...env, DISCORD_WEBHOOK_URL: undefined }, new Date("2026-11-19T09:00:00Z"));
assert(calls.filter((x) => x.url.includes("discord")).length === 0, "知らせ先が未設定なら何もしない");

// ご連絡のフォーム（POST /report）: 保存せず、作者への通知に送るだけ
{
  const keepStatus = githubStatus; githubStatus = 204; // 通知の偽の応答を、正常にしておく（前のテストの失敗を引きずらない）
  const post = (body, headers = {}, e = env) => watcher.fetch(new Request("https://hello-rss.example/report", { method: "POST", headers: { Origin: "https://hello-rss.example", "Content-Type": "application/json", ...headers }, body: typeof body === "string" ? body : JSON.stringify(body) }), e);
  calls = [];
  let r = await post({ target: "https://hello-rss.example/hp/news/all.xml", contact: "a@example.com", message: "消してください @everyone", website: "" });
  const sent = calls.filter((x) => x.url.includes("discord"));
  assert(r.status === 200 && (await r.json()).ok === true && sent.length === 1, "ご連絡: 送ると、通知に1回送る");
  const sentBody = JSON.parse(sent[0].opts.body);
  assert(sentBody.content.includes("対象: https://hello-rss.example/hp/news/all.xml") && sentBody.content.includes("連絡先: a@example.com") && JSON.stringify(sentBody.allowed_mentions) === '{"parse":[]}', "ご連絡: 対象・連絡先を載せる。メンションは動かさない");
  calls = []; r = await post({ target: "x", website: "http://spam.example" });
  assert(r.status === 200 && calls.filter((x) => x.url.includes("discord")).length === 0, "ご連絡: 見えない欄に書いてあれば（機械）、送れたように返して、通知しない");
  r = await post({ target: "   ", contact: "a" });
  assert(r.status === 400, "ご連絡: 対象が空なら400");
  r = await post("not json");
  assert(r.status === 400, "ご連絡: 読めない内容は400");
  r = await post({ target: "x" }, { Origin: "https://evil.example" });
  assert(r.status === 403, "ご連絡: ほかのサイトのページからは403");
  r = await post("x".repeat(9000));
  assert(r.status === 413, "ご連絡: 長すぎる内容は413");
  calls = []; r = await post({ target: "x".repeat(5000), message: "y".repeat(2500) });
  const longSent = JSON.parse(calls.find((x) => x.url.includes("discord")).opts.body).content;
  assert(r.status === 200 && longSent.length <= 1900 && !longSent.includes("x".repeat(301)), "ご連絡: 長い内容は、決まった長さに切る");
  r = await post({ target: "x" }, {}, { ...env, DISCORD_WEBHOOK_URL: undefined });
  assert(r.status === 503, "ご連絡: 通知先が未設定なら、送れたように見せず、503");
  r = await watcher.fetch(new Request("https://hello-rss.example/report"), env);
  assert(r.status === 405, "ご連絡: GET は405");
  githubStatus = keepStatus;
}

// 500 は3回までやり直す
githubStatus = 500; calls = [];
s = await run("0 20 * * *", env, new Date("2026-11-19T20:30:00Z"));
assert(gh().length === 6 && s.failed.length === 2, "500 は3回までやり直す（2作業×3回）");
official = null;

for (const path of ["/no/such.xml", "/hp/", "/rss.xml", "/hp/news/juice.xml"]) {
  const r = await watcher.fetch(new Request("https://hello-rss.example" + path));
  assert(r.status === 302 && r.headers.get("location") === "https://hello-rss.example/", `無いパス ${path} はトップへ302`);
}

// ---- ハロショの更新も、時計が見る（公式の /feed の Last-Modified。本物のアクセス）
{
  const hs = await realFetch("https://www.helloshop.info/feed", { method: "HEAD" });
  const hlm = new Date(hs.headers.get("last-modified"));
  assert((await builtRecently("https://www.helloshop.info/feed", new Date(hlm.getTime() + 5 * 60000)))?.getTime() === hlm.getTime(), "ハロショ: 更新の5分後 → 直近の更新として検知");
  assert((await builtRecently("https://www.helloshop.info/feed", new Date(hlm.getTime() + 90 * 60000))) === null, "ハロショ: 更新の90分後 → 検知しない");
}

// ---- ハロショの更新も、時計が見る（公式の /feed の Last-Modified。本物のアクセス）
{
  const hs = await realFetch("https://www.helloshop.info/feed", { method: "HEAD" });
  const hlm = new Date(hs.headers.get("last-modified"));
  assert((await builtRecently("https://www.helloshop.info/feed", new Date(hlm.getTime() + 5 * 60000)))?.getTime() === hlm.getTime(), "ハロショ: 更新の5分後 → 直近の更新として検知");
  assert((await builtRecently("https://www.helloshop.info/feed", new Date(hlm.getTime() + 90 * 60000))) === null, "ハロショ: 更新の90分後 → 検知しない");
}

// ---- 選択式フィード（/custom.xml）。ASSETS は、rss.py が作った data/ を読む偽物
import { readFileSync, existsSync } from "node:fs";
const dataDir = process.env.PUBLIC_DIR;
if (dataDir) {
  const cenv = { ASSETS: { fetch: async (req) => {
    const p = dataDir + new URL(req.url).pathname;
    return existsSync(p) ? new Response(readFileSync(p)) : new Response("no", { status: 404 });
  } } };
  const get = async (qs) => watcher.fetch(new Request("https://hello-rss.example/custom.xml" + qs), cenv);
  const items = (xml) => (xml.match(/<item>/g) || []).length;
  const guids = (xml) => [...xml.matchAll(/<guid[^>]*>([^<]*)</g)].map((m) => m[1]);
  const titleOf = async (qs) => ((await (await get(qs)).text()).match(/<title>([^<]*)<\/title>/) || [])[1];
  const data = (name) => JSON.parse(readFileSync(`${dataDir}/data/${name}.json`)).items;
  const options = JSON.parse(readFileSync(dataDir + "/data/options.json")).sources;
  const norm = (t) => t.normalize("NFKC").toLowerCase();

  // --- 基本
  let r = await get("?site=hp&kind=news");
  let x = await r.text();
  assert(r.status === 200 && r.headers.get("content-type").startsWith("application/rss+xml") && items(x) === 50, "条件なし: 最新50件のRSS");
  r = await get("?site=hp&kind=news&who=angerme");
  x = await r.text();
  const hpNews = data("helloproject-news");
  assert(items(x) > 0 && x.includes("<title>ハロー！プロジェクト お知らせ ― アンジュルム</title>") && guids(x).every((g) => hpNews.find((i) => i.guid === g).who.includes("angerme")), "who=angerme: アンジュルムの記事だけ・題名に選んだ名前");
  r = await get("?site=hp&kind=news&who=angerme,juicejuice&cat=EVENT");
  x = await r.text();
  assert(x.includes("アンジュルム・Juice=Juice（イベント）") && guids(x).every((g) => { const i = hpNews.find((j) => j.guid === g); return i.cats.includes("EVENT") && (i.who.includes("angerme") || i.who.includes("juicejuice")); }), "複数のグループ × カテゴリ: どれか＋両方");
  r = await get("?site=jproom&kind=news&who=mizuki_fukumura");
  assert(r.status === 200 && (await r.text()).includes("譜久村聖"), "JPROOM（個人）");
  const ml = options.find((q) => q.site === "upfc-m-line").who[0];
  r = await get(`?site=mline&kind=news&who=${ml.key}&cat=ticket,goods`);
  assert(r.status === 200 && (await r.text()).includes(`M-line clubオフィシャルファンクラブ ファンクラブニュース ― ${ml.label}（チケット・グッズ）`), "M-line（個人）× カテゴリ");
  r = await get("?site=fc&kind=news&cat=goods");
  assert(r.status === 200, "ファンクラブのニュース");
  r = await get("?site=hp&kind=schedule&cat=RADIO");
  assert(r.status === 200, "スケジュールのカテゴリ");

  // --- A: 全体のものだけ（特定の人・グループに紐づかない）
  r = await get("?site=hp&kind=news&general=1");
  x = await r.text();
  assert(items(x) > 0 && guids(x).every((g) => hpNews.find((i) => i.guid === g).general) && x.includes("<title>ハロー！プロジェクト お知らせ ― 全体のもの</title>"), "全体のものだけ（general=1）");
  r = await get("?site=hp&kind=news&general=1&cat=EVENT");
  x = await r.text();
  assert(guids(x).every((g) => { const i = hpNews.find((j) => j.guid === g); return i.general && i.cats.includes("EVENT"); }) && x.includes("全体のもの（イベント）"), "全体のもの × カテゴリ");
  r = await get("?site=hp&kind=news&general=1&who=angerme");
  assert(r.status === 400, "全体のもの と 人・グループは、一緒に使えない（400）");
  // 全体のものを除く（general=0）: タグが付いた記事だけ
  r = await get("?site=hp&kind=news&who=angerme&general=0");
  x = await r.text();
  assert(items(x) > 0 && guids(x).every((g) => { const i = hpNews.find((j) => j.guid === g); return i.who.includes("angerme") && !i.general; }) && x.includes("<title>ハロー！プロジェクト お知らせ ― アンジュルム 全体のものを除く</title>"), "全体のものを除く（general=0）＋グループ: そのグループだけのタグの記事");
  r = await get("?site=hp&kind=news&who=angerme");
  assert(items(await r.text()) >= items(await (await get("?site=hp&kind=news&who=angerme&general=0")).text()), "除かないときは、全体のものも入る（除いたときより多いか同じ）");
  r = await get("?site=hp&kind=news&general=0");
  assert(guids(await r.text()).every((g) => !hpNews.find((i) => i.guid === g).general), "全体のものを除く（グループを選ばない）");
  r = await get("?site=hp&kind=news&general=x");
  assert(r.status === 400, "general が 1・0 以外は400");
  r = await get("?site=helloshop&kind=news&general=1");
  assert(r.status === 200 && items(await r.text()) > 0, "ハロショの全体のもの（店舗・お知らせなど）");

  // --- B: 題名の言葉（含む・含まない。全角半角・大文字小文字をそろえる）
  const named = hpNews.find((i) => /OCHA NORMA/.test(i.name));
  r = await get("?site=hp&kind=news&q=" + encodeURIComponent("ocha norma"));
  x = await r.text();
  assert(items(x) > 0 && guids(x).every((g) => /ocha/.test(norm(hpNews.find((i) => i.guid === g).name)) && /norma/.test(norm(hpNews.find((i) => i.guid === g).name))), "含む言葉: 大文字小文字をそろえ、スペース区切りは全部を含む");
  assert(x.includes("<title>ハロー！プロジェクト お知らせ ― 「ocha norma」</title>"), "題名: キーワードだけのときは「全部」を付けない");
  r = await get("?site=hp&kind=news&x=" + encodeURIComponent("OCHA"));
  x = await r.text();
  assert(items(x) > 0 && guids(x).every((g) => !norm(hpNews.find((i) => i.guid === g).name).includes("ocha")) && x.includes("除く「OCHA」"), "含まない言葉: 含むものを除く");
  r = await get("?site=hp&kind=news&q=" + encodeURIComponent("ocha") + "&x=" + encodeURIComponent("norma"));
  assert(guids(await r.text()).every((g) => { const n = norm(hpNews.find((j) => j.guid === g).name); return n.includes("ocha") && !n.includes("norma"); }), "含む と 含まない の組み合わせ（ocha を含み、norma を含まない）");
  r = await get("?site=hp&kind=news&q=" + encodeURIComponent("２０２６"));
  assert(items(await r.text()) === hpNews.filter((i) => norm(i.name).includes("2026")).slice(0, 50).length && hpNews.some((i) => norm(i.name).includes("2026")), "全角の数字（２０２６）も、半角にそろえて探す");
  // 飾り（日付・[NEWS]・[RADIO] など）は、探す対象にしない
  r = await get("?site=hp&kind=news&q=news");
  assert(items(await r.text()) === hpNews.filter((i) => norm(i.name).includes("news")).slice(0, 50).length, "題名の飾り（[NEWS] など）は探さない");
  r = await get("?site=hp&kind=schedule&q=" + encodeURIComponent("RADIO"));
  assert(guids(await r.text()).every((g) => norm(data("helloproject-schedule").find((i) => i.guid === g).name).includes("radio")), "スケジュールも、題名だけを探す（[RADIO] の印は探さない）");
  r = await get("?site=hp&kind=news&q=a+b+c+d+e+f");
  assert(r.status === 400, "言葉が多すぎる（6個）は400");
  r = await get("?site=hp&kind=news&x=" + "あ".repeat(61));
  assert(r.status === 400, "言葉が長すぎる（61文字）は400");
  assert(await titleOf("?site=hp&kind=news&who=angerme&cat=EVENT&q=" + encodeURIComponent("ツアー") + "&x=" + encodeURIComponent("抽選")) === "ハロー！プロジェクト お知らせ ― アンジュルム（イベント） 「ツアー」 除く「抽選」", "題名: 全部指定");

  // --- C: ハロショ（公式のRSSから溜めた記事を、タイトルだけで返す）
  r = await get("?site=helloshop&kind=news");
  x = await r.text();
  assert(r.status === 200 && items(x) >= 30 && !/<item>[\s\S]*?<description>/.test(x), "ハロショ: 溜めた30件以上（新着で増える）・タイトルだけ（記事に本文 description が無い）");
  r = await get("?site=helloshop&kind=news&who=beyooooonds");
  x = await r.text();
  assert(items(x) > 0 && x.split("<item>").slice(1).every((b) => b.includes("<category>BEYOOOOONDS</category>")), "ハロショ: タグで絞る");
  r = await get("?site=helloshop&kind=news&who=angerme&cat=goods");
  x = await r.text();
  assert(x.split("<item>").slice(1).every((b) => b.includes("<category>グッズ情報</category>") && b.includes("<category>アンジュルム</category>")) && x.includes("アンジュルム（グッズ情報）"), "ハロショ: グループ × カテゴリ");
  r = await get("?site=helloshop&kind=news&x=" + encodeURIComponent("生写真"));
  assert(guids(await r.text()).every((g) => !data("helloshop-news").find((i) => i.guid === g).name.includes("生写真")), "ハロショ: 含まない言葉（マイナス検索）");
  {
    // 店舗・販売（store）。カテゴリとは別の項目で、組み合わせて絞る。画面から外した「店舗」（shops）も、昔の URL のために受け付ける
    const hs = data("helloshop-news"), hsrc = options.find((q) => q.site === "helloshop");
    const has = (g, f) => f(hs.find((i) => i.guid === g));
    r = await get("?site=helloshop&kind=news&store=tokyo");
    let gs = guids(await r.text());
    assert(gs.length > 0 && gs.every((g) => has(g, (i) => (i.stores || []).includes("tokyo"))), "ハロショ: 店舗・販売（東京）で絞る");
    r = await get("?site=helloshop&kind=news&store=tokyo,osaka");
    gs = guids(await r.text());
    assert(gs.length > 0 && gs.every((g) => has(g, (i) => (i.stores || []).some((k) => ["tokyo", "osaka"].includes(k)))), "ハロショ: 店舗・販売は、複数なら「どれか」");
    r = await get("?site=helloshop&kind=news&cat=news&store=osaka");
    gs = guids(await r.text());
    assert(gs.length > 0 && gs.every((g) => has(g, (i) => i.cats.includes("news") && i.stores.includes("osaka"))), "ハロショ: カテゴリと店舗・販売は「かつ」（お知らせ かつ 大阪）");
    assert((await titleOf("?site=helloshop&kind=news&cat=news&store=osaka")).includes("お知らせ・大阪"), "ハロショ: 題名に、カテゴリと店舗・販売の名前が入る");
    r = await get("?site=helloshop&kind=news&store=mars");
    assert(r.status === 400 && (await r.text()).includes("store=mars"), "ハロショ: 選べない店舗・販売は400");
    r = await get("?site=hp&kind=news&store=tokyo");
    assert(r.status === 400, "店舗・販売（store）が無いサイトで store を付けると400");
    assert(hsrc.store.map((o) => o.key).join() === "tokyo,nagoya,osaka,webstore" && !hsrc.cat.some((o) => o.key === "shops") && hsrc.cat_hidden.some((o) => o.key === "shops"), "ハロショ: 選択肢は、店舗・販売の4つ。「店舗」は画面から外れて、受け付けだけ残る");
    r = await get("?site=helloshop&kind=news&cat=shops");
    gs = guids(await r.text());
    assert(r.status === 200 && gs.length > 0 && gs.every((g) => has(g, (i) => i.cats.includes("shops"))), "ハロショ: 昔の URL（cat=shops）は、今も使える");
    assert((await titleOf("?site=helloshop&kind=news&cat=shops")).includes("店舗"), "ハロショ: 画面から外した「店舗」も、題名に名前が出る");
    assert(hsrc.cat.map((o) => o.label).join() === "お知らせ,イベント,その他グッズ,生写真,ショップ情報,臨時店", "ハロショ: カテゴリの名前は、公式のメニューの呼び方");
  }
  if (options.some((q) => q.site === "webstore")) {
    // ハロショ WebStore: 公式にRSSが無い。言葉だけで絞る（人・カテゴリ・全体のものは無い）
    const wsrc = options.find((q) => q.site === "webstore"), ws = data("webstore-news");
    r = await get("?site=webstore&kind=news");
    assert(r.status === 200 && items(await r.text()) === ws.length, "WebStore: 全部");
    r = await get("?site=webstore&kind=news&q=" + encodeURIComponent("販売開始"));
    let gs = guids(await r.text());
    assert(gs.length > 0 && gs.every((g) => ws.find((i) => i.guid === g).name.includes("販売開始")), "WebStore: 含む言葉で絞る");
    r = await get("?site=webstore&kind=news&x=" + encodeURIComponent("販売開始"));
    assert(guids(await r.text()).every((g) => !ws.find((i) => i.guid === g).name.includes("販売開始")), "WebStore: 含まない言葉で除く");
    r = await get("?site=webstore&kind=news&who=angerme");
    assert(r.status === 400, "WebStore: 人・グループは選べない（400）");
    r = await get("?site=webstore&kind=news&general=1");
    assert(r.status === 400, "WebStore: 全体のもの（general）は指定できない（400）");
    assert(wsrc.who.length === 0 && wsrc.cat.length === 0 && wsrc.general === false && !wsrc.store, "WebStore: 選択肢は、言葉だけ");
    assert((await titleOf("?site=webstore&kind=news&q=" + encodeURIComponent("販売"))).includes("WebStore"), "WebStore: 題名にサイトの名前");
  }

  // --- site= の名前は、公式のURLの名前。昔の名前も、今の名前として受け付ける（登録済みのURLが切れない）
  for (const [oldName, newName] of Object.entries({ hp: "helloproject", jproom: "jp-r", upfront: "up-front-create", mline: "upfc-m-line", fc: "upfc-helloproject" })) {
    const ra = await get(`?site=${oldName}&kind=news`), rb = await get(`?site=${newName}&kind=news`);
    const ga = guids(await ra.text()), gb = guids(await rb.text());
    assert(ra.status === 200 && rb.status === 200 && ga.length > 0 && ga.join() === gb.join(), `site=${oldName}（昔の名前）は site=${newName}（公式のURLの名前）と同じ`);
  }
  assert(options.map((q) => q.site).every((n) => !["hp", "jproom", "upfront", "fc", "mline"].includes(n)), "選択肢の site は、公式のURLの名前だけ（昔の名前は出さない）");
  r = await get("?site=hp");
  assert(r.status === 400 && (await r.text()).includes("site=helloproject&kind=news"), "エラーの案内も、今の名前");

  // --- アップフロント: 人の選択肢は、ハロプロ関係の名簿の人だけ。名簿に無い人の記事も、全部・言葉の検索には出る
  const up = options.find((q) => q.site === "up-front-create" && q.kind === "schedule");
  const upLabels = up.who.map((w) => w.label);
  assert(upLabels.includes("鈴木愛理") && upLabels.includes("高橋愛") && upLabels.includes("藤本美貴") && !upLabels.includes("堀内孝雄") && !upLabels.includes("松原健之") && !upLabels.includes("ブラザーズ5"), "アップフロント: 人の選択肢は、ハロプロ関係の人だけ（歌手・グループなどは出ない）");
  const upn = options.find((q) => q.site === "up-front-create" && q.kind === "news");
  assert(!upn.who.some((w) => ["堀内孝雄", "松原健之", "ブラザーズ5"].includes(w.label)) && upn.who.length > 5, "アップフロントのお知らせも、人の選択肢は名簿の人だけ");
  r = await get("?site=upfront&kind=news&q=" + encodeURIComponent("松原健之"));
  assert(r.status === 200 && items(await r.text()) > 0, "名簿に無い人の記事も、言葉の検索には出る");

  // --- アメブロ（ハロプロのブログ。保存せず、取りに来たときに公式のRSSを取りに行く。本物のアクセス）
  const am = options.find((q) => q.site === "ameblo");
  assert(am && am.live && am.general === false && am.cat.length === 0 && am.who.filter((w) => w.type === "group").length >= 7 && am.who.filter((w) => w.type === "person").length >= 50 && am.who.every((w) => w.blogs.length > 0), "アメブロ: 選択肢（グループ・メンバーに、ブログのIDが付く）");
  const sampleRss = '<rss><channel><item><title><![CDATA[シチュー　川名凜 &amp; 友達]]></title><description>長い本文</description><link>https://ameblo.jp/x/entry-1.html</link><pubDate>Thu, 19 Nov 2026 13:22:00 +0000</pubDate></item><item><title>題なし</title><link>https://ameblo.jp/x/entry-2.html</link><pubDate>不正</pubDate></item></channel></rss>';
  const pr = parseRss(sampleRss);
  assert(pr.length === 1 && pr[0].title === "シチュー　川名凜 & 友達" && pr[0].date === "2026-11-19T13:22:00.000Z" && !("description" in pr[0]), "アメブロのRSSの読み取り（CDATA・実体参照。日付が不正な記事は捨てる。本文は読まない）");
  assert(compact("川名 凜") === compact("川名凜") && compact("ＯＣＨＡ　ＮＯＲＭＡ") === "ochanorma", "名前の照合: 空白・全角半角・大文字小文字をそろえる");
  assert(compact("山\uFA11愛生") === compact("山崎愛生") && compact("西\uFA11美空") === compact("西崎美空") && compact("櫻井梨央") === compact("桜井梨央") && compact("有澤一華") === compact("有沢一華") && compact("川嶋美楓") === compact("川島美楓"), "名前の照合: 異体字（﨑／崎、櫻／桜、澤／沢、嶋／島）をそろえる");
  r = await get("?site=hp&kind=news&q=" + encodeURIComponent("櫻井"));
  assert(r.status === 200, "含む言葉も、異体字をそろえる（櫻井／桜井）");
  r = await get("?site=ameblo&kind=blog");
  x = await r.text();
  assert(r.status === 200 && items(x) === 50 && x.split("<item>").slice(1).every((b) => /<title>\[[^\]]+\] /.test(b) && !b.includes("<description>")), "アメブロ: 全部 → 最新50件・題名の先頭にグループ名・本文なし");
  r = await get("?site=ameblo&kind=blog&who=angerme");
  x = await r.text();
  assert(items(x) > 0 && [...x.matchAll(/<link>([^<]*)</g)].slice(1).every((m) => m[1].includes("ameblo.jp/angerme-new")) && x.includes("<title>アメブロ（ハロプロ） ブログ（題名だけ） ― アンジュルム</title>"), "アメブロ: グループ → そのグループのブログの記事だけ");
  // メンバー: 題名にその名前がある記事だけ（記事の多いグループのメンバーを順に試して、1人でも見つかればよい）
  let found = null;
  for (const w of am.who.filter((q) => q.type === "person" && q.blogs.includes("angerme-new"))) {
    const rr = await get(`?site=ameblo&kind=blog&who=${w.key}`);
    const xx = await rr.text();
    if (items(xx) > 0) { found = { w, xx }; break; }
  }
  assert(found && found.xx.split("<item>").slice(1).every((b) => compact(b.match(/<title>([^<]*)</)[1]).includes(compact(found.w.label))), `アメブロ: メンバー（${found && found.w.label}）→ 題名にその名前がある記事だけ`);
  r = await get("?site=ameblo&kind=blog&who=juicejuice&x=" + encodeURIComponent("ライブ"));
  assert(r.status === 200 && !(await r.text()).includes("ライブ</title>".slice(0, 0) + "[Juice=Juice] ライブ"), "アメブロ: 含まない言葉");
  r = await get("?site=ameblo&kind=blog&who=ochanorma&q=" + encodeURIComponent("zzzzzz存在しない言葉"));
  assert(r.status === 200 && items(await r.text()) === 0, "アメブロ: 含む言葉に合う記事が無ければ0件（エラーにしない）");
  r = await get("?site=ameblo&kind=blog&general=1");
  assert(r.status === 400, "アメブロ: 全体のもの（general）は指定できない（400）");
  r = await get("?site=ameblo&kind=blog&cat=news");
  assert(r.status === 400, "アメブロ: カテゴリは無い（400）");
  r = await get("?site=ameblo&kind=blog&who=nobody");
  assert(r.status === 400, "アメブロ: 知らない人は400");
  failAmeba = true;
  r = await get("?site=ameblo&kind=blog&who=angerme");
  assert(r.status === 502, "アメブロ: ブログのRSSが1つも読めなければ502");
  failAmeba = false;

  // --- YouTube（ハロプロ公式のチャンネル。保存せず、取りに来たときに公式のRSSを取りに行く。本物のアクセス）
  const yt = options.find((q) => q.site === "youtube");
  assert(yt && yt.live && yt.embed && yt.general === false && yt.who.length >= 15 && yt.who.every((w) => /^UC[\w-]{22}$/.test(w.channels[0])) && yt.cat.map((c) => c.key).join() === "video,shorts", "YouTube: 選択肢（チャンネルのID付き・動画/Shorts）");
  const sampleAtom = '<feed xmlns:yt="http://www.youtube.com/xml/schemas/2015"><entry><yt:videoId>AAAAAAAAAAA</yt:videoId><title>歌って &amp; 踊る</title><link rel="alternate" href="https://www.youtube.com/shorts/AAAAAAAAAAA"/><published>2026-11-19T10:00:00+00:00</published><media:group><media:description>長い説明</media:description></media:group></entry><entry><yt:videoId>BBBBBBBBBBB</yt:videoId><title>日付なし</title><link rel="alternate" href="https://www.youtube.com/watch?v=BBBBBBBBBBB"/><published>不正</published></entry></feed>';
  const pa = parseAtom(sampleAtom);
  assert(pa.length === 1 && pa[0].title === "歌って & 踊る" && pa[0].short === true && pa[0].id === "AAAAAAAAAAA" && !JSON.stringify(pa[0]).includes("説明"), "YouTubeのRSSの読み取り（Shortsはリンクで判定。日付が不正なものは捨てる。説明は読まない）");
  r = await get("?site=youtube&kind=video");
  x = await r.text();
  assert(r.status === 200 && items(x) === 50 && x.split("<item>").slice(1).every((b) => /<title>\[[^\]]+\] /.test(b) && !b.includes("<description>")), "YouTube: 全部 → 最新50件・題名の先頭にチャンネル名・本文なし");
  r = await get("?site=youtube&kind=video&who=angerme");
  x = await r.text();
  assert(items(x) > 0 && x.split("<item>").slice(1).every((b) => b.includes("<category>アンジュルム</category>")) && x.includes("<title>YouTube（ハロプロ公式） 動画 ― アンジュルム</title>"), "YouTube: チャンネルを選ぶ");
  r = await get("?site=youtube&kind=video&cat=shorts");
  x = await r.text();
  assert(items(x) > 0 && x.split("<item>").slice(1).every((b) => b.includes("/shorts/")), "YouTube: Shorts だけ");
  r = await get("?site=youtube&kind=video&cat=video");
  x = await r.text();
  assert(items(x) > 0 && x.split("<item>").slice(1).every((b) => !b.includes("/shorts/")), "YouTube: 動画だけ（Shortsを除く）");
  r = await get("?site=youtube&kind=video&who=angerme&embed=1");
  x = await r.text();
  assert(items(x) > 0 && x.split("<item>").slice(1).every((b) => /&lt;iframe [^>]*youtube-nocookie\.com\/embed\/[\w-]{11}/.test(b)), "YouTube: embed=1 で、公式の埋め込みプレーヤーを入れる");
  r = await get("?site=hp&kind=news&embed=1");
  assert(r.status === 400, "embed は YouTube だけ（ほかは400）");
  r = await get("?site=youtube&kind=video&embed=2");
  assert(r.status === 400, "embed の値が不正なら400");
  r = await get("?site=youtube&kind=video&general=1");
  assert(r.status === 400, "YouTube: 全体のもの（general）は指定できない（400）");
  failYoutube = true;
  r = await get("?site=youtube&kind=video&who=angerme");
  assert(r.status === 502, "YouTube: チャンネルのRSSが1つも読めなければ502");
  failYoutube = false;

  // --- エラー
  r = await get("?site=hp");
  assert(r.status === 400, "kind が無いと400");
  r = await get("?site=hp&kind=music");
  assert(r.status === 400, "知らない kind は400");
  r = await get("?site=hp&kind=news&who=nobody");
  assert(r.status === 400 && (await r.text()).includes("who=nobody"), "選べない人・グループは400（誤ったURLを空のフィードにしない）");
  r = await get("?site=hp&kind=news&cat=TV");
  assert(r.status === 400, "お知らせに無いカテゴリは400");
  r = await get("?site=hp&kind=news&who=" + Array.from({ length: 50 }, (_, i) => "a" + i).join(","));
  assert(r.status === 400, "選びすぎは400");
  r = await get("?site=jproom&kind=news&who=angerme");
  assert(r.status === 400, "サイトをまたいだ指定（jproom に hp のグループ）は400");
  r = await get("?site=mline&kind=news&who=angerme");
  assert(r.status === 400, "M-line に、ハロプロのグループは選べない（サイトをまたがない）");
  r = await watcher.fetch(new Request("https://hello-rss.example/custom.xml?site=hp&kind=news"), { ASSETS: { fetch: async () => new Response("x", { status: 500 }) } });
  assert(r.status === 503, "データが読めないときは503");
}

// --- 番組のリンクを入れるページ（鍵つき）。GitHub と Worker の素材（ASSETS）は偽物
{
  const im = await import("./src/import.js");
  assert(im.jstDay(new Date("2026-11-22T16:00:00Z")) === "2026-11-23", "日付: 日本時間の日付");
  const K = "TV|hellomusiclab";
  assert(im.validate({ program: "x" }).error, "番組のキーの形が違えばエラー");
  assert(im.validate({ program: K, tver: "https://tver.jp/episodes/abc" }).error, "TVer は、番組のページ（series）だけ（エピソードのページはエラー）");
  assert(im.validate({ program: K, tver: "http://tver.jp/series/srabc" }).error, "TVer は https だけ");
  assert(im.validate({ program: K, radiko: "https://radiko.jp/r_seasons/123" }).error, "radiko は、ラジオの番組だけ");
  assert(im.validate({ program: "RADIO|x", tver: "https://tver.jp/series/srabc" }).error, "TVer は、テレビの番組だけ");
  assert(im.validate({ program: "RADIO|x", radiko: "https://radiko.jp/r_seasons/abc" }).error, "radiko の番組のページは、数字の番号");
  const ok = im.validate({ program: K, tver: " https://tver.jp/series/srabc12 " });
  assert(!ok.error && ok.tver === "https://tver.jp/series/srabc12" && ok.radiko === "", "正しい TVer の番組のページは通る（前後の空白は除く）");
  const f0 = { programs: { "TV|b": { cat: "TV", name: "B", tver: "https://tver.jp/series/srb", no_tver: true } } };
  const f1 = im.mergeProgram(f0, { key: "TV|a", tver: "https://tver.jp/series/sra", radiko: "" }, { cat: "TV", name: "A" });
  assert(Object.keys(f1.programs).join() === "TV|a,TV|b" && f1.programs["TV|a"].name === "A" && f1.programs["TV|a"].cat === "TV", "新しい番組は、名前・種類つきで足す（キーの順）");
  const f2 = im.mergeProgram({ programs: { "TV|c": { cat: "TV", name: "C", no_tver: true } } }, { key: "TV|c", tver: "https://tver.jp/series/src", radiko: "" }, { cat: "TV", name: "C" });
  assert(f2.programs["TV|c"].tver && !("no_tver" in f2.programs["TV|c"]), "TVer を入れたら、『TVer に無い』の印は外す");
  const f3 = im.mergeProgram(f0, { key: "TV|b", tver: "", radiko: "" }, { cat: "TV", name: "B" });
  assert(!("tver" in f3.programs["TV|b"]), "空にすると、リンクを消す");

  // ラジオの訂正（検査・合成）
  assert(im.validateFix({ action: "skip", program: "P", from: "KBS", date: "2026-12-11" }).fix.kind === "skip", "訂正: その日だけお休み");
  assert(!("date" in im.validateFix({ action: "skip_weekly", program: "P", from: "KBS" }).fix), "訂正: 毎週外す（日付なし）");
  assert(im.validateFix({ action: "skip", program: "P", from: "KBS", date: "12/11" }).error && im.validateFix({ action: "skip", program: "P", from: "K B", date: "2026-12-11" }).error, "訂正: 日付・局の形が違えばエラー");
  assert(im.validateFix({ action: "add", program: "P", to: ["RNC"], delay_days: 6 }).fix.delay_days === 6 && im.validateFix({ action: "add", program: "P", to: [], delay_days: 0 }).error && im.validateFix({ action: "add", program: "P", to: ["RNC"], delay_days: 99 }).error && im.validateFix({ action: "add", program: "P", to: ["RNC"], delay_days: 1.5 }).error, "訂正: 局を足す（遅れは-30〜30の整数。局は1つ以上）");
  assert(im.validateFix({ action: "replace", program: "P", from: "RKK", to: ["KRY"] }).fix.kind === "replace" && im.validateFix({ action: "replace", program: "P", from: "RKK" }).error && im.validateFix({ action: "zzz", program: "P" }).error && im.validateFix({ action: "skip", program: "", from: "A", date: "2026-12-11" }).error, "訂正: 読み替え・知らない操作・番組なしの扱い");
  const fx0 = { fixes: [{ program: "P", from: "RKK", to: ["KRY"], note: "n" }, { kind: "skip", program: "P", from: "KBS", date: "2026-11-01" }] };
  const fx1 = im.mergeFix(fx0, im.validateFix({ action: "skip", program: "P", from: "KBS", date: "2026-12-11" }), "2026-12-08");
  assert(fx1.fixes.length === 2 && !fx1.fixes.some((f) => f.date === "2026-11-01") && fx1.fixes.some((f) => f.date === "2026-12-11" && f.note.startsWith("ダッシュボード")), "訂正: 足す。日付が過ぎたお休みは整理する。ほかは残す");
  const fx2 = im.mergeFix(fx1, im.validateFix({ action: "skip", program: "P", from: "KBS", date: "2026-12-11", note: "あとで" }), "2026-12-08");
  assert(fx2.fixes.length === 2 && fx2.fixes.find((f) => f.date).note === "あとで", "訂正: 同じ訂正は、置き換える（増えない）");
  const fx3 = im.mergeFix(fx2, im.validateFix({ action: "remove", kind: "replace", program: "P", from: "RKK", to: ["KRY"] }), "2026-12-08");
  assert(fx3.fixes.length === 1 && fx3.fixes[0].kind === "skip", "訂正: 取り下げ（読み替え）");
  const fx4 = im.mergeFix(im.mergeFix({ fixes: [] }, im.validateFix({ action: "add", program: "P", to: ["B", "A"], delay_days: 0 }), "2026-12-08"), im.validateFix({ action: "remove", kind: "add", program: "P", to: ["A", "B"] }), "2026-12-08");
  assert(fx4.fixes.length === 0, "訂正: 取り下げ（足した局。局の順は問わない）");

  const prev = globalThis.fetch;
  const realFetch = prev;
  const log = [];
  let fixFile = { fixes: [{ program: "ラジオ番組", from: "RKK", to: ["KRY"] }] };
  let file = { programs: { "RADIO|ラジオ番組": { cat: "RADIO", name: "ラジオ番組" } } };
  let putStatus = 200;
  globalThis.fetch = async (url, opts = {}) => {
    const u = String(url);
    if (u.startsWith("https://api.github.com/")) {
      log.push({ url: u, opts });
      if (u.includes("/contents/manual/programs.json")) {
        if (opts.method === "PUT") {
          if (putStatus !== 200) return new Response("conflict", { status: putStatus });
          file = JSON.parse(Buffer.from(JSON.parse(opts.body).content, "base64").toString("utf8"));
          return Response.json({ content: { sha: "new" } });
        }
        return Response.json({ sha: "s1", content: Buffer.from(JSON.stringify(file)).toString("base64") });
      }
      if (u.includes("/contents/manual/radio_fixes.json")) {
        if (opts.method === "PUT") {
          if (putStatus !== 200) return new Response("conflict", { status: putStatus });
          fixFile = JSON.parse(Buffer.from(JSON.parse(opts.body).content, "base64").toString("utf8"));
          return Response.json({ content: { sha: "new" } });
        }
        return Response.json({ sha: "f1", content: Buffer.from(JSON.stringify(fixFile)).toString("base64") });
      }
      if (u.includes("/actions/workflows/")) return new Response(null, { status: 204 });
    }
    return realFetch(url, opts);
  };
  try {
    const assets = { fetch: async (req) => {
      const p = new URL(req.url).pathname;
      if (p === "/data/programs.json") return Response.json({ updated: "x", programs: [
        { key: "TV|hellomusiclab", cat: "TV", name: "Hello! Music Lab。", tver: "", radiko: "", no_tver: false },
        { key: "RADIO|ラジオ番組", cat: "RADIO", name: "ラジオ番組", tver: "", radiko: "", no_tver: false },
      ] });
      if (p === "/data/radio_check.json") return Response.json({ updated: "2026-12-08T12:00:00+09:00", programs: [{ program: "ラジオ番組", key: "RADIO|ラジオ番組", stations: [], cands: [], scanned: "" }], withdraw: [{ fix: { program: "ラジオ番組", from: "RKK", to: ["KRY"] }, reason: "公式の予定から、RKK が無くなりました" }] });
      return new Response("no", { status: 404 });
    } };
    const kenv = { GH_REPO: "o/r", GH_TOKEN: "tok", GH_DATA_TOKEN: "dtok", DASHBOARD_KEY: "secret-key-1", ASSETS: assets };
    const ask = (path, b, headers = {}) => watcher.fetch(new Request("https://hello-rss.example" + path, { method: "POST", body: JSON.stringify(b), headers }), kenv);

    let r = await watcher.fetch(new Request("https://hello-rss.example/import"), kenv);
    const html = await r.text();
    assert(r.status === 200 && html.includes("番組のリンク") && html.includes("ラジオの訂正") && !html.includes("secret-key-1") && !html.includes("Hello! Music Lab"), "ページ: 開けるが、鍵もデータも入っていない");
    assert(!html.includes("ゲスト") && !html.includes("メモ"), "ページ: 回ごとのリンク・ゲスト・メモの入力は無い");
    r = await ask("/import/state", { key: "wrong" });
    assert(r.status === 403 && log.length === 0, "一覧: 鍵が違えば403（GitHub にも触らない）");
    r = await ask("/import/save", { key: "wrong", program: "TV|hellomusiclab", tver: "https://tver.jp/series/srx" });
    assert(r.status === 403 && log.length === 0, "保存: 鍵が違えば403");
    r = await ask("/import/state", { key: "secret-key-1" });
    const st = await r.json();
    assert(r.status === 200 && st.programs.length === 2 && st.programs[0].tver === "", "一覧: 鍵が合えば、番組の一覧が読める");
    r = await ask("/import/save", { key: "secret-key-1", program: "TV|hellomusiclab", tver: "https://tver.jp/episodes/x" });
    assert(r.status === 400, "保存: エピソードのページは400");
    r = await ask("/import/save", { key: "secret-key-1", program: "TV|nonexistent", tver: "https://tver.jp/series/srx" });
    assert(r.status === 400, "保存: 一覧に無い番組は400");
    log.length = 0;
    r = await ask("/import/save", { key: "secret-key-1", program: "TV|hellomusiclab", tver: "https://tver.jp/series/srlnqjxe9p" });
    assert(r.status === 200 && file.programs["TV|hellomusiclab"].tver.endsWith("srlnqjxe9p") && file.programs["RADIO|ラジオ番組"], "保存: programs.json に、番組のページを書く（ほかの番組は残す）");
    assert(log.some((x) => x.url.includes("/workflows/rss.yml/dispatches")), "保存: rss.yml を呼ぶ");
    r = await ask("/import/save", { key: "secret-key-1", program: "RADIO|ラジオ番組", radiko: "https://radiko.jp/r_seasons/4321" });
    assert(r.status === 200 && file.programs["RADIO|ラジオ番組"].radiko === "https://radiko.jp/r_seasons/4321", "保存: ラジオは、radiko の番組のページ");
    st.programs = (await (await ask("/import/state", { key: "secret-key-1" })).json()).programs;
    assert(st.programs.find((p) => p.key === "RADIO|ラジオ番組").radiko.endsWith("4321"), "一覧: 保存した分は、すぐ一覧に出る（リポジトリの中身を見る）");
    r = await ask("/import/save", { key: "secret-key-1", program: "TV|hellomusiclab", tver: "" });
    assert(r.status === 200 && !("tver" in file.programs["TV|hellomusiclab"]), "保存: 空にすると、消える");
    putStatus = 502;
    r = await ask("/import/save", { key: "secret-key-1", program: "TV|hellomusiclab", tver: "https://tver.jp/series/srx" });
    assert(r.status === 502, "保存: GitHub の書き込みが失敗したら502");
    putStatus = 200;

    // ラジオの訂正（ダッシュボード）
    r = await ask("/import/radio", { key: "wrong" });
    assert(r.status === 403, "ラジオの訂正: 鍵が違えば403");
    r = await ask("/import/radio", { key: "secret-key-1" });
    let rj = await r.json();
    assert(r.status === 200 && rj.programs[0].program === "ラジオ番組" && rj.fixes.length === 1 && rj.withdraw.length === 1, "ラジオの訂正: 確認用データと、いまの訂正と、取り下げてよさそうな訂正を返す");
    r = await ask("/import/fix", { key: "wrong", action: "skip", program: "ラジオ番組", from: "KBS", date: "2026-12-11" });
    assert(r.status === 403, "ラジオの訂正: 保存は、鍵が違えば403");
    r = await ask("/import/fix", { key: "secret-key-1", action: "skip", program: "ラジオ番組", from: "KBS", date: "bad" });
    assert(r.status === 400, "ラジオの訂正: 形が違えば400");
    log.length = 0;
    r = await ask("/import/fix", { key: "secret-key-1", action: "skip", program: "ラジオ番組", from: "KBS", date: "2026-12-11" });
    assert(r.status === 200 && fixFile.fixes.length === 2 && fixFile.fixes.some((f) => f.kind === "skip" && f.from === "KBS"), "ラジオの訂正: お休みを書く（ほかの訂正は残す）");
    assert(log.some((x) => x.url.includes("/workflows/rss.yml/dispatches")), "ラジオの訂正: rss.yml を呼ぶ");
    r = await ask("/import/fix", { key: "secret-key-1", action: "remove", kind: "skip", program: "ラジオ番組", from: "KBS", date: "2026-12-11" });
    assert(r.status === 200 && fixFile.fixes.length === 1 && fixFile.fixes[0].from === "RKK", "ラジオの訂正: 取り下げ");
    putStatus = 502;
    r = await ask("/import/fix", { key: "secret-key-1", action: "skip_weekly", program: "ラジオ番組", from: "KBS" });
    assert(r.status === 502, "ラジオの訂正: GitHub の書き込みが失敗したら502");
    putStatus = 200;

    // ログイン（鍵は1回。Cookie で30日・HttpOnly）
    const now = Date.now();
    const tok = await im.makeSession("secret-key-1", now);
    assert(await im.validSession("secret-key-1", tok, now + 1000), "ログイン: 作った印は、期限の中なら通る");
    assert(!(await im.validSession("secret-key-1", tok, now + 31 * 86400e3)), "ログイン: 30日を過ぎたら通らない");
    assert(!(await im.validSession("other-key", tok, now)), "ログイン: 鍵を変えると、前の印は通らない");
    const bad = tok.slice(0, -2) + (tok.endsWith("aa") ? "bb" : "aa");
    assert(!(await im.validSession("secret-key-1", bad, now)), "ログイン: 印を書き換えたら通らない");
    assert(im.cookieValue("a=1; hr_import=xyz; b=2", "hr_import") === "xyz", "Cookie の読み取り");
    r = await ask("/import/login", { key: "wrong" });
    assert(r.status === 403, "ログイン: 鍵が違えば403");
    r = await ask("/import/login", { key: "secret-key-1" });
    const cookie = (r.headers.get("set-cookie") || "").split(";")[0];
    assert(r.status === 200 && /HttpOnly/.test(r.headers.get("set-cookie")) && cookie.startsWith("hr_import="), "ログイン: Cookie（HttpOnly）を渡す");
    r = await ask("/import/state", {}, { cookie });
    assert(r.status === 200, "一覧: 鍵を入れなくても、ログインの Cookie で読める");
    r = await ask("/import/state", {}, { cookie: "hr_import=" + tok.slice(0, -2) + "zz" });
    assert(r.status === 403, "一覧: 印が違う Cookie は403");
    r = await ask("/import/logout", {});
    assert((r.headers.get("set-cookie") || "").includes("Max-Age=0"), "ログアウト: Cookie を消す");
  } finally {
    globalThis.fetch = prev;
  }
}

// 一覧の「確かめる」ボタン用の中継（/feedcheck）。許可した公式のRSS以外は取りに行かない
{
  const { allowed } = await import("./src/feedcheck.js");
  const ok = ["https://www.helloshop.info/feed", "https://www.helloshop.info/category/info/feed", "https://www.helloshop.info/category/event/feed", "https://www.helloshop.info/category/news/feed",
    "https://www.helloshop.info/category/goods-all/feed", "https://www.helloshop.info/category/goods/feed", "https://www.helloshop.info/category/photo/feed", "https://www.helloshop.info/category/mall/feed", "https://www.helloshop.info/category/shop/feed",
    "https://www.helloshop.info/tag/morningmusume/feed", "https://www.helloshop.info/tag/ocha-norma/feed",
    "https://rssblog.ameba.jp/angerme-new/rss20.xml", "https://www.youtube.com/feeds/videos.xml?channel_id=UCAnEQSCJ8zlKFlJ6Wb7sXDA"];
  const ng = ["https://example.com/feed", "http://www.helloshop.info/feed", "https://www.helloshop.info.evil.test/feed", "https://www.helloshop.info/wp-admin/", "https://www.helloshop.info/category/../feed", "https://www.helloshop.info/tag/a/b/feed", "https://www.helloshop.info/tag/UP/feed", "https://www.helloshop.info/category/secret/feed",
    "https://rssblog.ameba.jp/a/b/rss20.xml", "https://www.youtube.com/feeds/videos.xml?channel_id=a&x=1", "https://www.youtube.com/feeds/videos.xml", ""];
  assert(ok.every(allowed) && !ng.some(allowed), "確かめる: 許可した公式のRSSだけ取りに行く（ほかのホスト・http・寄り道の URL は取らない）");
  const calls2 = [];
  const prev = globalThis.fetch;
  globalThis.fetch = async (url, opts = {}) => { calls2.push(String(url)); return new Response('<rss><channel><item><title>題</title></item></channel></rss>', { status: 200 }); };
  try {
    const ask = (u, method = "GET") => watcher.fetch(new Request("https://hello-rss.example/feedcheck?u=" + encodeURIComponent(u), { method }), env);
    let r = await ask("https://example.com/feed");
    assert(r.status === 400 && calls2.length === 0, "確かめる: 許可していない URL は400で、取りに行かない");
    r = await ask("https://www.helloshop.info/category/event/feed", "POST");
    assert(r.status === 405 && calls2.length === 0, "確かめる: GET 以外は405");
    r = await ask("https://www.helloshop.info/category/event/feed");
    assert(r.status === 200 && (await r.text()).includes("<title>題</title>") && /xml/.test(r.headers.get("content-type")) && calls2.length === 1, "確かめる: 許可した URL は、中身をそのまま返す");
    globalThis.fetch = async () => new Response("x", { status: 404 });
    r = await ask("https://rssblog.ameba.jp/angerme-new/rss20.xml");
    assert(r.status === 502, "確かめる: 公式がエラーなら502");
  } finally {
    globalThis.fetch = prev;
  }
}
