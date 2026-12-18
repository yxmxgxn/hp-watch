// 一覧の「確かめる」ボタン用: /feedcheck?u=<公式のRSSのURL>
// ブラウザは、ほかのサイトのRSSを直接は読めない（CORS）ので、Worker が取りに行って、そのまま返す。
// 取りに行くのは、一覧に載せている、公式のRSSだけ（アメブロ・YouTube・ハロショ）。それ以外の URL は400
// 保存しない。同じRSSは、Cloudflare のキャッシュで1分使い回す

const UA = "hello-rss (feed check)";
const CACHE_SEC = 60;
const MAX_BYTES = 2_000_000;
const ALLOW = [
  /^https:\/\/www\.helloshop\.info\/(?:category\/(?:news|info|event|goods-all|goods|photo|mall|shop)\/|tag\/[a-z0-9-]{1,40}\/)?feed$/,
  /^https:\/\/rssblog\.ameba\.jp\/[A-Za-z0-9_-]{1,64}\/rss20\.xml$/,
  /^https:\/\/www\.youtube\.com\/feeds\/videos\.xml\?channel_id=[A-Za-z0-9_-]{1,64}$/,
];

const text = (status, body) => new Response(body + "\n", { status, headers: { "content-type": "text/plain; charset=utf-8" } });

export const allowed = (u) => ALLOW.some((re) => re.test(u));

export async function feedCheck(req) {
  if (req.method !== "GET") return text(405, "GET だけです");
  const target = new URL(req.url).searchParams.get("u") || "";
  if (!allowed(target)) return text(400, "確かめられるのは、一覧に載っている公式のRSSだけです");
  let r;
  try {
    r = await fetch(target, { headers: { "User-Agent": UA }, redirect: "manual", cf: { cacheTtl: CACHE_SEC, cacheEverything: true } });
  } catch (e) {
    return text(502, "取得できませんでした");
  }
  if (!r.ok) return text(502, `取得できませんでした（${r.status}）`);
  const body = await r.text();
  if (body.length > MAX_BYTES) return text(502, "大きすぎます");
  return new Response(body, {
    headers: { "content-type": "application/xml; charset=utf-8", "cache-control": `public, max-age=${CACHE_SEC}`, "x-content-type-options": "nosniff" },
  });
}
