"""一覧ページ・OPML・about・今日の予定・いま見られる・聴けるものの各ページ（rss.py から分けたもの）"""
import json
import time
from xml.sax.saxutils import escape, quoteattr

import radiko
import sitemeta
from fc_shop import FC_SITES
from siteconf import SITES, KINDS, SHOP_NAV, WEBSTORE, ELINE, md, TODAY_PAGES, NOW_TV, NOW_RADIO, NOW_DAYS, NOW_GROUPS, PAGE_BACK, PAGE_AHEAD, now_group_url, now_page_url, today_page_url
from links import load_programs

from common import JST


def feed_title(f):
    if f["site"] == "webstore":
        return f"{WEBSTORE['title']} ― {f['name']}"
    if f["site"] == "e-lineup":
        return f"{ELINE['title']} ― {f['name']}"
    if f["site"] in FC_SITES:
        return f"{FC_SITES[f['site']]['title']} ― {f['name']}"
    return f"{SITES[f['site']]['label']} {KINDS[f['kind']]} ― {f['name']}"


def opml(feeds):
    out = ['<?xml version="1.0" encoding="UTF-8"?>', '<opml version="2.0">', "<head><title>hello-rss</title></head>", "<body>"]
    for f in feeds:
        t = feed_title(f)
        out.append(f'<outline type="rss" text={quoteattr(t)} title={quoteattr(t)} xmlUrl={quoteattr(f["url"])}/>')
    out += ["</body>", "</opml>", ""]
    return "\n".join(out)


INDEX_CSS = """
:root{--bg:#fff;--fg:#222;--mute:#666;--line:#ddd;--accent:#0080cb;--link:#0074bb}
@media (prefers-color-scheme:dark){:root{--bg:#161616;--fg:#e8e8e8;--mute:#999;--line:#333;--accent:#0080cb;--link:#55b4ee}}
body{margin:0;padding:24px 16px;background:var(--bg);color:var(--fg);font:16px/1.7 "Noto Sans JP",system-ui,sans-serif}
main{max-width:720px;margin:0 auto}h1{font-size:1.5rem;margin:0 0 4px}h2{font-size:1.1rem;margin:28px 0 4px}
p,.mute{color:var(--mute);margin:4px 0}a{color:var(--link)}ul{padding:0;list-style:none;margin:0}
li{padding:8px 0;border-bottom:1px solid var(--line);display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap}
code{font-size:.8rem;color:var(--mute);word-break:break-all}
li.feed .act,li.feed .chk{flex-basis:100%}
.act{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.act button{font:inherit;font-size:.85rem;color:var(--fg);background:transparent;border:1px solid var(--line);border-radius:6px;padding:2px 12px;cursor:pointer}
.act button:hover{border-color:var(--accent);color:var(--link)}.act button:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.act .msg{font-size:.85rem;color:var(--mute)}
ol.chk{margin:4px 0 0;padding-left:1.6em;font-size:.9rem}ol.chk li{display:list-item;border:0;padding:2px 0}
ol.chk .d{color:var(--mute);font-size:.8rem;margin-right:6px}
details.sec{margin-top:8px}
details.sec>summary{cursor:pointer;list-style:none;font-size:1.1rem;font-weight:700;margin:20px 0 4px}
details.sec>summary::-webkit-details-marker{display:none}
details.sec>summary::before{content:"＋ ";color:var(--mute)}
details.sec[open]>summary::before{content:"－ "}
"""
INDEX_CSS += sitemeta.FOOTER_CSS


KIND_NOTE = {
    "news": "公式のお知らせ（イベントの発表を含む）。載った日に配信。",
    "media": "テレビ・ラジオ・雑誌・WEB の新しく載った出演予定（だいたい1週間前）。毎週の番組は含みません。ラジオには radiko のリンク付き。",
    "today": "その日の予定を毎朝1本にまとめたもの。毎週の番組も含めて全部。",
}


ABOUT_BODY = (
    "<p>ハロー！プロジェクト関係の公式サイトの情報を、RSS リーダーで読めるようにした、非公式のサイトです。"
    "公式の情報の題名とリンクだけを配ります（本文・画像は載せません。読むときは公式のページへ）。</p>"
    "<h3>どのサイトを読んでいるか</h3><ul>"
    "<li><b>ハロー！プロジェクト</b>・<b>JPROOM</b>・<b>アップフロント</b>: お知らせとスケジュール。</li>"
    "<li><b>ファンクラブ</b>（Hello! Project オフィシャルファンクラブ・M-line club）: ニュース。</li>"
    "<li><b>ハロショ</b>: 新着情報。</li>"
    "<li><b>ハロショ WebStore</b>: お知らせ。公式にRSSが無いので、お知らせの一覧のページから作っています。</li>"
    "<li><b>e-LineUP!</b>（e-lineup.com。旧 e-LineUP!Mall の後のオンラインストア）: お知らせ。</li>"
    "<li><b>アメブロ・YouTube</b>: 公式が出している RSS（ハロプロのブログ、公式チャンネルと、今の事務所に所属している人の個人チャンネル）。</li>"
    "<li>放送のあとに付くリンクのために、radiko・TVer も見ています（ポッドキャスト・YouTube は、番組のリンクだけです）。</li>"
    "</ul>"
    "<h3>どういう仕組みか</h3><ul>"
    "<li>公式が更新されたかを15分おきに確かめて、変わったときだけ、フィードを作り直します。「今日の予定」は、毎朝5時にも作ります。</li>"
    "<li>公式のお知らせとスケジュールには、記事ごとに、<b>グループ・人のタグ</b>（そのグループ・人のプロフィールへの導線）が付いています。"
    "グループ別・人別のフィードや、選んで作る RSS の「人・グループ」は、このタグで分けています。題名の文字から当てているわけではありません。</li>"
    "<li>本文は持ちません。持つのは、題名・リンク・日時・タグ・カテゴリだけです。</li>"
    "</ul>"
    "<h3>どういうフィードか</h3><ul>"
    "<li><b>お知らせ</b>: 公式のお知らせが載った日に、1回だけ配ります。グループ別と全体があります。</li>"
    "<li><b>MEDIA（出演）</b>: テレビ・ラジオ・雑誌・WEB に、新しく載った出演の予定です（だいたい1週間前）。毎週・毎月の番組は含めません。ラジオには radiko のリンクが付きます。</li>"
    "<li><b>いま見られる・聴けるもの</b>: <a href=\"/now/\">/now/</a>。放送のあとに、TVer で見られる回と、radiko のタイムフリーで聴ける局を、番組ごとにまとめたページです。毎週の番組は、いちばん新しい回だけです。</li>"
    "<li><b>今日の予定</b>: その日の予定を、毎朝1本にまとめます。毎週の番組も含めて全部です。サイトの<a href=\"/today/\">今日の予定のページ</a>では、7日前から3日後まで、リンクがいつでも最新で見られます（リーダーの記事は、あとから付くリンクが反映されないことがあるので）。</li>"
    "<li><b>ファンクラブ</b>: ニュースを、タブ別（ニュース・イベント・コンサート・グッズなど）とグループ別に配ります。"
    "更新の印が無いので、動かすたびに「すべて」の一覧を見て、新しい記事を足します。グループ別は、そのグループのページの一覧に載っているかで決めます。</li>"
    "<li><b>ハロショ</b>: 公式の RSS から、題名・リンク・日時・カテゴリだけにして溜めます。選んで作る RSS で読みます。</li>"
    "<li><b>ハロショ WebStore</b>: 公式にRSSが無いので、お知らせの一覧のページ（全件が1ページに並んでいます）を、フィードを作り直すたびに読んで、新しく載ったお知らせを足します。"
    "お知らせごとのページが無いので、リンクは一覧のページです（お知らせごとの位置には飛びません）。見出しが変わったお知らせ（【更新】など）は、新しいお知らせとして出ます。選んで作る RSS では、言葉だけで絞れます。</li>"
    "<li><b>e-LineUP!</b>: 公式の Atom から、題名・リンク・公開日時だけにして溜めます（担当者名・本文は持ちません）。公式の記事にタグが付いていないので、選んで作る RSS では、言葉だけで絞れます。</li>"
    "<li><b>アメブロ・YouTube</b>: 溜めずに、読むたびに、公式の RSS を取りに行って、題名・リンク・日時だけにして返します。</li>"
    "<li><b>JPROOM・アップフロント</b>は、所属が個人なので、全員まとめて1本です。人ごとに見たいときは、選んで作る RSS で選びます。</li>"
    "</ul>"
    "<h3>選んで作る RSS の、絞り込み</h3><ul>"
    "<li><b>人・グループ・カテゴリ</b>: 上の、公式が付けたタグで絞ります。</li>"
    "<li><b>言葉（含む・含まない）</b>: <b>題名だけ</b>を探します（本文は持っていないので、本文の言葉は探せません）。全角・半角・大文字・小文字・異体字（﨑／崎、櫻／桜など）はそろえて探します。</li>"
    "<li><b>アメブロのメンバー</b>: グループのブログには、複数のメンバーの記事が混ざっています。ブログのテーマ（カテゴリ）は、書き手の付け方に左右されてそろっていないので、使いません。"
    "その代わり、<b>題名にその人の名前があるか</b>で絞っています。名前を書かない記事・ニックネームだけの記事は、漏れることがありますが、まれです。</li>"
    "</ul>"
    "<h3>放送のあとに付くリンク</h3>"
    "<p>放送が終わると、記事の後ろに、見られるリンク（TVer・radiko など）が付くことがあります。"
    "毎週の番組には、放送の前から、TVer の番組のページ、Spotify・YouTube の番組のページが付きます。</p>"
)


ABOUT_CSS = """
main.about h1{margin-bottom:8px}
main.about h3{font-size:1.05rem;margin:28px 0 4px;padding-bottom:2px;border-bottom:1px solid var(--line)}
main.about ul{list-style:disc;padding-left:1.4em;margin:6px 0}
main.about li{display:list-item;border:0;padding:3px 0;margin:0}
main.about p{margin:8px 0}
.back{margin:0 0 12px}
.td label{display:block;margin:12px 0 2px;font-size:.9rem}
.td input,.td textarea{display:block;width:100%;box-sizing:border-box;font:inherit;color:var(--fg);background:var(--bg);border:1px solid var(--line);border-radius:6px;padding:6px 8px;margin-top:2px}
.td button{margin-top:12px;font:inherit;color:#fff;background:var(--accent);border:1px solid var(--accent);border-radius:6px;padding:6px 20px;cursor:pointer}
.td button:disabled{opacity:.5;cursor:default}
.td .hp{position:absolute;left:-9999px;width:1px;height:1px;opacity:0}
.note{font-size:.9rem}
main.about ul.log{list-style:none;padding-left:0}
"""


# 更新履歴（新しい順。更新したら、先頭に1行足す）。利用者に関係のあることだけを、短く（内部のページ・仕組みのことは書かない。古いものは、まとめる）
CHANGELOG = [
    ("2026/12/23", "e-LineUP!（e-lineup.com）のお知らせを、フィードにしました（選んで作る RSS では、言葉だけで絞れます）"),
    ("2026/12/18", "ハロショ WebStore のお知らせを、フィードにしました（公式にRSSが無いので、お知らせの一覧から作っています）"),
    ("2026/12/18", "トップページのハロショの欄を、公式のメニューと同じ並びにしました。どのフィードにも「確かめる」ボタンを付けました"),
    ("2026/12/18", "選んで作る RSS（ハロショ）に、店舗・販売（東京・名古屋・大阪・WebStore）の項目を足しました。カテゴリの名前も、公式に合わせました"),
    ("2026/12/11", "ハロショのサイトのリニューアルに対応しました（カテゴリの名前が変わったので、合わせました）"),
    ("2026/12/02", "「いま見られる・聴けるもの」のページを作りました。TVer で見られる回と、radiko のタイムフリーで聴ける局を、番組ごとにまとめています"),
    ("2026/12/01", "TVer は、同じ放送日の回だけ付けるようにしました。ポッドキャスト・YouTube は、番組のリンクだけにしました"),
    ("2026/11/24", "ひな形完成"),
]


# ご連絡（何かあったときのために）。フォームは /report（watcher/src/report.js）へ送る
CONTACT_HTML = (
    '<h3 id="contact">運営について・ご連絡</h3>'
    "<p>ハロー！プロジェクト・アップフロント・JPROOM などの公式サイトとは関係のない、<strong>個人が作った非公式のサイト</strong>です。"
    "記事・動画などの著作権は、それぞれの公式サイト・書いた人・公開した人にあります。このサイトは、題名とリンクだけを配っています。</p>"
    "<p>広告は載せておらず、お金は一切受け取っていません。サイトの運営費（Cloudflare などの利用料）は作者が払っています。</p>"
    "<p>公式サイトの運営元・ご本人・所属事務所から連絡があれば、確認のうえ速やかに、該当のフィード・記事の配信の停止、またはサイトの公開停止をします。"
    "そのほかの方からの「消してほしい・載せないでほしい」というご連絡にも対応します。"
    "ご連絡は、下のフォームから送ってください。フィードのURL（または、記事の題名）だけで送れます。"
    "返事が必要な場合は、連絡先も書いてください（返事のためだけに使います）。</p>"
    '<form id="td" class="td" autocomplete="off">'
    '<label>不具合があるフィード（必須）'
    '<input name="target" required maxlength="300" placeholder="例: https://hello-rss.karin-archive.com/hp/news/all.xml"></label>'
    '<label>連絡先（任意・メールアドレスなど）<input name="contact" maxlength="200"></label>'
    '<label>ひとこと（任意）<textarea name="message" rows="3" maxlength="2000"></textarea></label>'
    '<input name="website" class="hp" tabindex="-1" aria-hidden="true">'
    '<button type="submit">送る</button>'
    '<p id="td-msg" class="note" aria-live="polite"></p>'
    "</form>"
    '<p class="note">フィードの誤りや追加のご要望も、上のフォームからどうぞ。同じ作者のサイト: <a href="https://karin-archive.com/">karin-archive</a></p>'
)


FORM_JS = r"""
(function () {
  var f = document.getElementById("td"), msg = document.getElementById("td-msg");
  if (!f) return;
  f.addEventListener("submit", function (ev) {
    ev.preventDefault();
    var b = f.querySelector("button[type=submit]");
    b.disabled = true; msg.textContent = "送っています…";
    var d = {}; ["target", "contact", "message", "website"].forEach(function (k) { d[k] = f.elements[k].value; });
    fetch("/report", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(d) })
      .then(function (r) { return r.json().catch(function () { return {}; }).then(function (j) { return { ok: r.ok, j: j }; }); })
      .then(function (x) {
        if (x.ok) { msg.textContent = "送りました。ありがとうございます。"; f.reset(); }
        else msg.textContent = (x.j && x.j.error) || "送れませんでした。時間をおいて、もう一度お試しください";
      })
      .catch(function () { msg.textContent = "送れませんでした。時間をおいて、もう一度お試しください"; })
      .then(function () { b.disabled = false; });
  });
})();
"""


def changelog_html():
    rows = "".join(f'<li><time datetime="{d.replace("/", "-")}">{escape(d)}</time>　{escape(t)}</li>' for d, t in CHANGELOG)
    return f'<h3 id="changes">更新履歴</h3><ul class="log">{rows}</ul>'


TODAY_CSS = """
.fix{color:#b45f06;font-weight:700}
@media (prefers-color-scheme:dark){.fix{color:#f0a04b}}
main.today h1{margin-bottom:6px}
main.today .tabs{display:flex;gap:14px;flex-wrap:wrap;margin:10px 0 16px}
main.today .tabs a{text-decoration:none;padding:2px 0;border-bottom:2px solid transparent}
main.today .tabs a.on{font-weight:700;border-bottom-color:var(--accent)}
main.today h2{font-size:1.1rem;margin:22px 0 6px}
main.today ul{list-style:none;padding:0;margin:4px 0}
main.today li{display:block;padding:8px 0;border-bottom:1px solid var(--line)}
main.today details.day{margin:6px 0}
main.today details.day>summary,main.today details.grp>summary{cursor:pointer;font-weight:700;padding:4px 0}
main.today details.grp>summary{font-size:1.05rem;margin-top:14px}
main.today details.grp>.inner{margin-left:8px}
main.today [hidden]{display:none!important}
"""


TODAY_JS = r"""
(function () {
  var h = decodeURIComponent(location.hash.slice(1));
  if (!h) return;
  var el = document.getElementById(h), t = el;
  while (el) { if (el.tagName === "DETAILS") el.open = true; el = el.parentElement; }
  if (t) t.scrollIntoView();
})();
// radiko のタイムフリーは、確実に聴けるようになる時刻（data-from。番組の終了の30分後）まで隠す（JS が無ければ、そのまま出る）
(function () {
  function show() {
    var now = Date.now();
    document.querySelectorAll("a[data-from]").forEach(function (a) { a.hidden = Date.parse(a.getAttribute("data-from")) > now; });
    document.querySelectorAll("span.rk").forEach(function (s) {
      var any = false;
      s.querySelectorAll("a").forEach(function (a) { if (!a.hidden) any = true; });
      s.hidden = !any;
      var b = s.previousElementSibling;
      if (b && b.tagName === "BR") b.hidden = !any;
    });
  }
  show();
  setInterval(show, 300000);
})();
"""


def _day_block(d, open_=False):
    return f'<details class="day" id="d-{d["date"]}"{" open" if open_ else ""}><summary>{escape(d["title"])}</summary>{d["html"]}</details>'


def today_page(site, now):
    """今日の予定のページ（今日・これから3日先まで・これまで7日前まで）。サイトを作り直すたびに、最新になる。
    ハロプロは /today/、ほかは /today/{サイト}/。フィードのリーダーの記事が古いときに、ここで最新を見る"""
    days = TODAY_PAGES.get(site) or []
    today = [d for d in days if d["offset"] == 0]
    ahead = sorted((d for d in days if d["offset"] > 0), key=lambda d: d["date"])
    past = sorted((d for d in days if d["offset"] < 0), key=lambda d: d["date"], reverse=True)
    label = SITES[site]["label"]
    tabs = ""
    for k in SITES:
        href = today_page_url(k)[len(sitemeta.SITE_URL.rstrip("/")):]
        tabs += f"<a href={quoteattr(href)}" + (' class="on"' if k == site else "") + f">{escape(SITES[k]['label'])}</a>"
    body = [
        f"<h1>今日の予定（{escape(label)}）</h1>",
        f'<p class="mute">今日の前後の予定です。TVer・radiko のリンクは、見つかったら付きます。ポッドキャスト・YouTube は、番組のリンクだけです。ラジオの radiko のタイムフリーは、放送が終わって、しばらくたってから出ます（このページは、サイトを作り直すたびに、最新になります。更新: {now:%Y-%m-%d %H:%M} JST）。</p>',
        f'<nav class="tabs">{tabs}</nav>',
        f'<p><a href={quoteattr(now_page_url(site)[len(sitemeta.SITE_URL.rstrip("/")):])}>いま見られる・聴けるもの（{escape(label)}）</a>も、あります。</p>',
        f'<h2>今日 {escape(md(now.date().isoformat()))}</h2>',
        _day_block(today[0], open_=True) if today else "<p>今日の予定は、ありません。</p>",
        f'<details class="grp"><summary>これから（明日〜{PAGE_AHEAD}日後）</summary><div class="inner">'
        + ("".join(_day_block(d) for d in ahead) or "<p>予定は、まだ載っていません。</p>") + "</div></details>",
        f'<details class="grp"><summary>これまで（昨日〜{PAGE_BACK}日前）</summary><div class="inner">'
        + ("".join(_day_block(d) for d in past) or "<p>予定は、ありません。</p>") + "</div></details>",
        "<p class=\"mute\">それより前の日と、{0}日より先の日は、載せません。</p>".format(PAGE_AHEAD),
    ]
    return (
        '<!doctype html><html lang="ja"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        + sitemeta.head_tags(f"今日の予定（{label}） ― {sitemeta.SITE_NAME}",
                             f"{label}の、今日の前後（{PAGE_BACK}日前から{PAGE_AHEAD}日後まで）の予定。TVer・radiko のリンクつき。",
                             "/today/" if site == "hp" else f"/today/{site}/")
        + f"<style>{INDEX_CSS}{TODAY_CSS}</style></head>"
        '<body><main class="today">' + "".join(body) + sitemeta.footer_html()
        + f"</main><script>{TODAY_JS}</script></body></html>\n"
    )


NOW_CSS = """
main.now h1{margin-bottom:6px}
main.now .tabs{display:flex;gap:14px;flex-wrap:wrap;margin:10px 0 16px}
main.now .tabs a{text-decoration:none;padding:2px 0;border-bottom:2px solid transparent}
main.now .tabs a.on{font-weight:700;border-bottom-color:var(--accent)}
main.now h2{font-size:1.1rem;margin:22px 0 6px}
main.now h3{font-size:1rem;margin:14px 0 4px}
main.now ul{list-style:none;padding:0;margin:4px 0}
main.now li{display:block;padding:8px 0;border-bottom:1px solid var(--line)}
main.now .occ,main.now .ep{margin:2px 0 0 1em;font-size:.95rem}
main.now [hidden]{display:none!important}
"""


NOW_JS = r"""
// radiko のタイムフリーは、聴ける時刻（data-from）になるまで・期限（data-until）を過ぎたら、隠す。聴けるものが無い番組は、番組ごと隠す（JS が無ければ、全部出る）
(function () {
  function show() {
    var now = Date.now();
    document.querySelectorAll("[data-from]").forEach(function (a) {
      a.hidden = Date.parse(a.getAttribute("data-from")) > now || Date.parse(a.getAttribute("data-until")) < now;
    });
    document.querySelectorAll("li.rkprog").forEach(function (li) {
      var any = false;
      li.querySelectorAll("[data-from]").forEach(function (a) { if (!a.hidden) any = true; });
      li.hidden = !any;
    });
  }
  show();
  setInterval(show, 300000);
})();
"""


def _with_who(name, who):
    """番組名（A・B）。「番組」内「コーナー」は、かぎかっこごと出す（今日の予定と同じ）。出演者は、公式のタグどおり"""
    shown = f"「{name}」" if ("「" in name or "」" in name) else name
    return f"{shown}（{'・'.join(who)}）" if who else shown


def _now_programs_html(groups, programs, kind):
    """groups: [(名前, key, [行のHTML])]。番組ごとに1つの li"""
    out = []
    for name, key, rows in groups:
        cfg = programs.get(key) or {}
        links = []
        if kind == "tv" and str(cfg.get("tver") or "").startswith("https://"):
            links.append(("TVer（番組）", cfg["tver"]))
        head = f"<b>{escape(name)}</b>" + "".join(f" <a href={quoteattr(u)}>{escape(n)}</a>" for n, u in links)
        out.append(f'<li class="{"rkprog" if kind == "radio" else "tvprog"}">{head}' + "".join(rows) + "</li>")
    return "<ul>" + "".join(out) + "</ul>" if out else "<p>いまは、ありません。</p>"


def now_page(site, now, group=None):
    """今、見られる（TVer）・聴ける（radiko）ものの一覧（ハロプロは /now/、ほかは /now/{サイト}/）。テレビ・ラジオ、単発・毎週に分ける。サイトごとに作る（サイトをまたいで同じ番組があれば、それぞれに出る）。
    番組名の後ろに、出演者（公式のタグ）を（A・B）の形で付ける。
    TVer は、自動で入った回ごとのリンクの期限（放送から3日）まで。毎週の番組は、いちばん新しい回だけ（次の回が出たら、置き換わる）。
    radiko は、タイムフリーの期限（放送から1週間）まで。毎週の番組は、局ごとに、いちばん新しい放送だけ。局は、番組ごとに並べる"""
    label = SITES[site]["label"]
    tabs = ""
    for k in SITES:
        href = now_page_url(k)[len(sitemeta.SITE_URL.rstrip("/")):]
        tabs += f"<a href={quoteattr(href)}" + (' class="on"' if k == site else "") + f">{escape(SITES[k]['label'])}</a>"
    programs = load_programs()
    now_tv = [r for r in NOW_TV if r["site"] == site and (not group or group in r["groups"])]
    now_radio = [r for r in NOW_RADIO if r["site"] == site and (not group or group in r["groups"])]
    groups = {k: n for k, n in NOW_GROUPS.get(site, {}).items() if any(k in r["groups"] for r in NOW_TV + NOW_RADIO if r["site"] == site)} if SITES[site]["by_group"] else {}
    gnav = ""
    if groups:   # グループごとの絞り込み（静的なページ。/now/group/{グループ}/）
        gnav = '<nav class="tabs groups">' + f"<a href={quoteattr(now_page_url(site)[len(sitemeta.SITE_URL.rstrip('/')):])}" + ('' if group else ' class="on"') + ">すべて</a>" + "".join(
            f"<a href={quoteattr(now_group_url(k)[len(sitemeta.SITE_URL.rstrip('/')):])}" + (' class="on"' if k == group else "") + f">{escape(n)}</a>"
            for k, n in sorted(groups.items(), key=lambda kv: kv[1])) + "</nav>"
    glabel = f"・{NOW_GROUPS.get(site, {}).get(group, group)}" if group else ""
    # --- TVer
    weekly_keys = {r["key"] for r in now_tv + now_radio if r["weekly"]}   # 回によって単発・毎週の見方が違う番組は、毎週にそろえる
    tv = {}
    for r in now_tv:
        tv.setdefault((r["key"] in weekly_keys, r["key"]), {"name": r["name"], "rows": {}, "who": []})["rows"][r["url"]] = r
        for w in r.get("who") or []:
            if w not in tv[(r["key"] in weekly_keys, r["key"])]["who"]:
                tv[(r["key"] in weekly_keys, r["key"])]["who"].append(w)
    tv_groups = {True: [], False: []}
    for (weekly, key), g in tv.items():
        rows = sorted(g["rows"].values(), key=lambda r: ((r.get("ep") or {}).get("date") or r["air"], r["air"]), reverse=True)
        if weekly:
            rows = rows[:1]
        lines = []
        for r in rows:
            ep = r.get("ep") or {}
            when = f"{md(ep['date'])}放送分" if ep.get("date") else f"{md(r['air'])}放送"
            sub = f"　{escape(ep['title'])}" if ep.get("title") else ""
            lines.append(f'<div class="ep"><a href={quoteattr(r["url"])}>{escape(r["label"])} {escape(when)}</a>{sub}</div>')
        tv_groups[weekly].append((_with_who(g["name"], g["who"]), key, lines, rows[0]["air"]))
    # --- radiko
    rk_ = {}
    for r in now_radio:
        rk_.setdefault((r["key"] in weekly_keys, r["key"]), {"name": r["name"], "occ": {}, "who": []})["occ"][r["url"]] = r
        for w in r.get("who") or []:
            if w not in rk_[(r["key"] in weekly_keys, r["key"])]["who"]:
                rk_[(r["key"] in weekly_keys, r["key"])]["who"].append(w)
    rk_groups = {True: [], False: []}
    for (weekly, key), g in rk_.items():
        occ = list(g["occ"].values())
        if weekly:   # 局ごとに、聴けるようになっている放送のうち、いちばん新しい1つ。それより新しい、まだ聴けない放送も残す（リンクは、聴けるまで JS が隠す）
            now_iso = now.isoformat()
            order = lambda r: (r["air"], r["start"])
            newest_ready, newest_any = {}, {}
            for r in occ:
                if r["from"] <= now_iso and (r["sid"] not in newest_ready or order(r) > order(newest_ready[r["sid"]])):
                    newest_ready[r["sid"]] = r
                if r["sid"] not in newest_any or order(r) > order(newest_any[r["sid"]]):
                    newest_any[r["sid"]] = r
            occ = [r for r in occ if order(r) >= order(newest_ready.get(r["sid"]) or newest_any[r["sid"]])]
        occ.sort(key=lambda r: (r["air"], r["start"], r["station"]), reverse=True)
        lines = []
        for page in dict.fromkeys(r["page"] for r in occ if r["page"]):   # 番組のページ（ふつうは1つ。局が違っても、同じ番組は同じページ）
            lines.append(f'<div class="occ"><a href={quoteattr(page)}>radiko（番組ページ）</a></div>')
        for r in occ:
            area = f"（無料で聴けるのは{escape(r['area'])}）" if r["area"] else ""
            lines.append(f'<div class="occ"><a href={quoteattr(r["url"])} data-from={quoteattr(r["from"])} data-until={quoteattr(r["until"])}>'
                         f'{escape(r["station"])} {escape(md(r["air"]))} {escape(r["start"])}〜</a>{area}'
                         + ('<span class="fix"> 【訂正】公式に無い局</span>' if r.get("fix") else "") + "</div>")
        rk_groups[weekly].append((_with_who(g["name"], g["who"]), key, lines, occ[0]["air"]))
    def section(groups, kind):
        parts = []
        for weekly, label in ((False, "単発"), (True, "毎週・毎月")):
            gs = sorted(groups[weekly], key=lambda g: (g[3], g[0]), reverse=True)
            parts.append(f"<h3>{label}</h3>" + _now_programs_html([(n, k, rows) for n, k, rows, _ in gs], programs, kind))
        return "".join(parts)
    body = [
        f"<h1>いま見られる・聴けるもの（{escape(label)}{escape(glabel)}）</h1>",
        '<p class="mute">放送のあとに、TVer で見られるもの・radiko のタイムフリーで聴けるものを、番組ごとにまとめています。'
        "毎週の番組は、いちばん新しい回だけです。番組名の後ろの（　）は、出演者です。"
        f'<a href={quoteattr(today_page_url(site)[len(sitemeta.SITE_URL.rstrip("/")):])}>今日の予定</a>は、日ごとの予定です（このページの更新: {now:%Y-%m-%d %H:%M} JST）。</p>',
        f'<nav class="tabs">{tabs}</nav>',
        gnav,
        "<h2>TVer</h2>",
        '<p class="mute">自動で探した、番組名と放送日が合う回です（放送から約3日。TVer での配信期間は、番組によります）。</p>',
        section(tv_groups, "tv"),
        "<h2>radiko（タイムフリー）</h2>",
        f'<p class="mute">放送から{NOW_DAYS}日以内。局ごとに、その局の放送です。無料で聴けるのは、自分の地域の局だけです（ほかの地域は、エリアフリー〔有料〕が必要）。'
        "番組が終わって30分たつまでは、リンクを出しません。</p>",
        section(rk_groups, "radio"),
    ]
    return (
        '<!doctype html><html lang="ja"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        + sitemeta.head_tags(f"いま見られる・聴けるもの（{label}{glabel}） ― {sitemeta.SITE_NAME}",
                             f"{label}{glabel}の、放送のあとに、TVer で見られる回と、radiko のタイムフリーで聴ける局を、番組ごとにまとめたページ。",
                             f"/now/group/{group}/" if group else ("/now/" if site == "hp" else f"/now/{site}/"))
        + f"<style>{INDEX_CSS}{NOW_CSS}</style></head>"
        '<body><main class="now">' + "".join(body) + sitemeta.footer_html()
        + f"</main><script>{NOW_JS}</script></body></html>\n"
    )


def about_page(now):
    """このサイトについて（about/index.html）。どのサイトを読んでいるか・仕組み・フィードごとの扱い・絞り込み"""
    return (
        '<!doctype html><html lang="ja"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        + sitemeta.head_tags(f"このサイトについて ― {sitemeta.SITE_NAME}",
                             "ハロプロ RSS アンオフィシャルが、どのサイトを読んで、どういう仕組みで、どんなフィードを作っているか。", "/about/") +
        f"<style>{INDEX_CSS}{ABOUT_CSS}</style></head>"
        '<body><main class="about"><p class="back"><a href="../">← フィードの一覧へ</a></p>'
        "<h1>このサイトについて</h1>"
        f"<p>{escape(sitemeta.SITE_NAME)}</p><p>{escape(sitemeta.TAGLINE)}</p>"
        "<p>公式サイトの情報を RSS にしたものです。リーダーにURLを登録して使います。</p>" + ABOUT_BODY
        + CONTACT_HTML + changelog_html() + sitemeta.footer_html() +
        f'<p class="mute">更新: {now:%Y-%m-%d %H:%M} JST</p></main><script>{FORM_JS}</script></body></html>\n'
    )


# 一覧の、フィード1本分。URL の下に、コピーと、確かめる（最新の5件を、その下に並べる）のボタン
def feed_li(f):
    u = quoteattr(f["url"])
    return (f'<li class="feed"><a href={u}>{escape(f["name"])}</a><code>{escape(f["url"])}</code>'
            f'<div class="act"><button type="button" class="cp" data-url={u}>コピー</button>'
            f'<button type="button" class="ck" data-url={u}>確かめる</button><span class="msg" role="status"></span></div>'
            '<ol class="chk" hidden></ol></li>')


FEED_JS = r"""
(function () {
  var fmt = new Intl.DateTimeFormat("ja-JP", { timeZone: "Asia/Tokyo", month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false });
  function copyText(t) {
    if (navigator.clipboard && navigator.clipboard.writeText) return navigator.clipboard.writeText(t);
    return new Promise(function (ok, ng) {
      var a = document.createElement("textarea"); a.value = t; a.style.position = "fixed"; a.style.opacity = "0";
      document.body.appendChild(a); a.select();
      try { document.execCommand("copy") ? ok() : ng(); } catch (e) { ng(e); } finally { document.body.removeChild(a); }
    });
  }
  function txt(el, sel) { var n = el.querySelector(sel); return n ? n.textContent.trim() : ""; }
  // RSS は link が文字、Atom（YouTube）は link の href
  function linkOf(el) { var t = txt(el, "link"); if (t) return t; var n = el.querySelector("link[href]"); return n ? n.getAttribute("href") : ""; }
  document.addEventListener("click", function (ev) {
    var b = ev.target.closest && ev.target.closest("button.cp, button.ck");
    if (!b) return;
    var li = b.closest("li.feed"), msg = li.querySelector(".msg"), url = b.getAttribute("data-url");
    if (b.classList.contains("cp")) {
      copyText(url).then(function () { msg.textContent = "コピーしました"; }, function () { msg.textContent = "コピーできませんでした（URL を選んでコピーしてください）"; });
      return;
    }
    var list = li.querySelector("ol.chk");
    msg.textContent = "確かめています…";
    var u = new URL(url, location.href);
    // 自分のサイトのフィードは、そのまま読む。ほかのサイト（アメブロ・YouTube・ハロショ）は、読めないので、Worker に取りに行ってもらう
    var target = u.origin === location.origin ? u.pathname : "/feedcheck?u=" + encodeURIComponent(u.href);
    fetch(target, { cache: "no-store" }).then(function (r) {
      if (!r.ok) throw new Error(r.status);
      return r.text();
    }).then(function (t) {
      var doc = new DOMParser().parseFromString(t, "application/xml");
      var items = doc.querySelectorAll("item, entry");
      list.textContent = "";
      Array.prototype.slice.call(items, 0, 5).forEach(function (it) {
        var row = document.createElement("li"), d = document.createElement("span"), link = linkOf(it), title = txt(it, "title") || "（題名なし）";
        d.className = "d";
        var p = new Date(txt(it, "pubDate") || txt(it, "published") || txt(it, "updated"));
        d.textContent = isNaN(p) ? "" : fmt.format(p);
        row.appendChild(d);
        if (/^https?:\/\//.test(link)) { var a = document.createElement("a"); a.href = link; a.target = "_blank"; a.rel = "noopener"; a.textContent = title; row.appendChild(a); }
        else row.appendChild(document.createTextNode(title));
        list.appendChild(row);
      });
      list.hidden = items.length === 0;
      msg.textContent = items.length ? "最新の" + Math.min(5, items.length) + "件（全" + items.length + "件）" : "記事はまだありません";
    }).catch(function () { list.hidden = true; msg.textContent = "取得できませんでした"; });
  });
})();
"""


def index_html(feeds, now, sources=()):
    out = [
        '<!doctype html><html lang="ja"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width,initial-scale=1">',
        sitemeta.head_tags(sitemeta.SITE_NAME, sitemeta.DESCRIPTION, "/"),
        f"<style>{INDEX_CSS}</style></head><body><main>",
        f"<h1>{escape(sitemeta.SITE_NAME)}</h1>",
        f"<p>{escape(sitemeta.TAGLINE)}</p>",
        "<p>公式サイトの情報を RSS にしたものです。リーダーにURLを登録して使います。</p>",
        '<p><a href="all.opml">全部まとめて登録する（OPML）</a></p>',
        '<p><a href="custom/">好きな人・グループ・カテゴリだけの RSS を作る</a></p>',
        '<p><a href="today/"><b>今日の予定</b></a>（7日前から3日後まで。リンクは、いつでも最新です）</p>',
        '<p><a href="now/"><b>いま見られる・聴けるもの</b></a>（TVer で見られる回と、radiko のタイムフリーで聴ける局。番組ごと）</p>',
        '<p><a href="about/"><b>このサイトについて</b></a>（どのサイトを読んでいるか・仕組み・フィードの説明）</p>',
    ]
    for site in SITES:
        for kind in KINDS:
            group = [f for f in feeds if f["site"] == site and f["kind"] == kind]
            if not group:
                continue
            u = SITES[site]["urls"].get(kind) or SITES[site]["urls"].get("*") or SITES[site]["base"]
            out.append(f'<details class="sec"><summary>{escape(SITES[site]["official"])} {KINDS[kind]}</summary>'
                       f'<p>{escape(KIND_NOTE[kind])}（公式: <a href={quoteattr(u)}>{escape(u)}</a>）</p><ul>')
            for f in group:
                out.append(feed_li(f))
            out.append("</ul></details>")
    for fsite, cfg in FC_SITES.items():
        fc = [f for f in feeds if f["site"] == fsite]
        if not fc:
            continue
        out.append(f'<details class="sec"><summary>{escape(cfg["official"])} ファンクラブニュース</summary>'
                   f'<p>{escape(cfg["note"])}（公式: <a href={quoteattr(cfg["url"])}>{escape(cfg["url"])}</a>）</p>')
        for part, label in (("category", "タブ"), ("group", "グループ別")):
            group = [f for f in fc if f.get("part") == part]
            if group:
                out.append(f'<p class="mute">{label}</p><ul>')
                for f in group:
                    out.append(feed_li(f))
                out.append("</ul>")
        out.append("</details>")
    ameblo = next((s for s in sources if s["site"] == "ameblo"), None)
    if ameblo:
        out.append('<details class="sec"><summary>アメブロ（公式のRSSがあります）</summary>'
                   "<p>ハロプロのグループ・メンバーのブログは、ブログごとに公式のRSSがあります。ブログ全体を見たいときは、これが一番確実です。"
                   "人で絞りたいとき（題名にその名前がある記事）や、言葉で絞りたいときは、"
                   '<a href="custom/">選んで作る RSS</a> の「アメブロ（ハロプロ）」が使えます。</p><ul>')
        for g in [w for w in ameblo["who"] if w["type"] == "group"]:
            for b in g["blogs"]:
                u = f"https://rssblog.ameba.jp/{b}/rss20.xml"
                out.append(feed_li({"name": f'{g["label"]}（{b}）', "url": u}))
        out.append("</ul></details>")
    yt = next((s for s in sources if s["site"] == "youtube"), None)
    if yt:
        out.append('<details class="sec"><summary>YouTube（公式のRSSがあります）</summary>'
                   "<p>チャンネルごとに公式のRSSがあります（動画とShortsが混ざります）。動画とShortsを分けたいとき、複数のチャンネルをまとめたいとき、"
                   "動画を埋め込みたいときは、"
                   '<a href="custom/">選んで作る RSS</a> の「YouTube（ハロプロ公式）」が使えます。</p><ul>')
        for w in yt["who"]:
            u = f"https://www.youtube.com/feeds/videos.xml?channel_id={w['channels'][0]}"
            out.append(feed_li({"name": w["label"], "url": u}))
        out.append("</ul></details>")
    out.append('<details class="sec"><summary>ハロー！プロジェクト オフィシャルショップ（公式のRSSがあります）</summary>'
               "<p>ハロー！プロジェクト オフィシャルショップ（<a href=\"https://www.helloshop.info/\">https://www.helloshop.info/</a>）は、公式がRSSを出しています（本文・画像つき）。"
               "公式サイトのメニューと同じ並びです。「Web Store 限定」は、公式では RSS の無いページなので、同じ WebStore の印の付いた記事のRSSです。"
               "タイトルだけにしたいときや、カテゴリ・店舗・人名・言葉で絞りたいときは、"
               '<a href="custom/">選んで作る RSS</a> の「ハロー！プロジェクト オフィシャルショップ」が使えます。</p>')
    for head, rows in SHOP_NAV:
        out.append(f'<p class="mute">{escape(head)}</p><ul>')
        for name, path in rows:
            out.append(feed_li({"name": name, "url": f"https://www.helloshop.info/{path}/feed"}))
        out.append("</ul>")
    out.append("</details>")
    ws = [f for f in feeds if f["site"] == "webstore"]
    if ws:
        out.append(f'<details class="sec"><summary>{escape(WEBSTORE["label"])}（RSSはありません。このサイトが作ります）</summary>'
                   f'<p>WebStore（<a href={quoteattr(WEBSTORE["base"] + "/")}>{escape(WEBSTORE["base"])}/</a>）の公式には、RSSがありません。'
                   f'<a href={quoteattr(WEBSTORE["list"])}>お知らせの一覧</a>を読んで作っています（題名とリンクだけ。リンクは一覧のページで、お知らせごとの位置には飛びません）。'
                   '言葉で絞りたいときは、<a href="custom/">選んで作る RSS</a> の「ハロー！プロジェクト オフィシャルショップ WebStore」が使えます。</p><ul>')
        for f in ws:
            out.append(feed_li(f))
        out.append("</ul></details>")
    el = [f for f in feeds if f["site"] == "e-lineup"]
    if el:
        out.append(f'<details class="sec"><summary>{escape(ELINE["label"])}（公式のAtomから、このサイトが作ります）</summary>'
                   f'<p>e-LineUP!（<a href={quoteattr(ELINE["base"] + "/")}>{escape(ELINE["base"])}/</a>）の<a href={quoteattr(ELINE["list"])}>お知らせ</a>です。'
                   '公式のAtomから、題名とリンクと日時だけにしています（本文は入れません）。'
                   '言葉で絞りたいときは、<a href="custom/">選んで作る RSS</a> の「e-LineUP!」が使えます。</p><ul>')
        for f in el:
            out.append(feed_li(f))
        out.append("</ul></details>")
    out.append(sitemeta.footer_html())
    out.append(f'<p class="mute">更新: {now:%Y-%m-%d %H:%M} JST</p></main><script>{FEED_JS}</script></body></html>\n')
    return "\n".join(out)


# Cloudflare（Workers の静的配信）に渡すヘッダー。フィードの種類を正しく伝える
def headers_file():
    rss = "  Content-Type: application/rss+xml; charset=utf-8"
    rules = [f"/{k}/*\n{rss}" for k in (*SITES, *FC_SITES, "webstore", "e-lineup")]
    rules += ["/all.opml\n  Content-Type: text/x-opml; charset=utf-8", "/data/*\n  Cache-Control: public, max-age=300"]
    return "\n".join(rules) + "\n"
