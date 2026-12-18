"""ファンクラブ・ハロショ・アメブロ・YouTube の取得と整形（rss.py から分けたもの）"""
import datetime as dt
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from html import unescape
from urllib.parse import urljoin
from xml.sax.saxutils import escape, quoteattr

import hpwatch
import selectable
import common
from common import JST, NEWS_LATE_DAYS, as_dt, newest, rss_xml, save_state, write


# ---------- ファンクラブニュース ----------

FC_BASE = "https://www.upfc.jp"
FC_KEEP = 300   # 状態ファイルに残す記事数
FC_PAGES = 3    # 「すべて」を1回に見るページ数の上限（1ページ15件）
FC_ITEM_RE = re.compile(
    r'<li>\s*<a href="([^"]+)">\s*<p class="news__date[^"]*">\s*([\d.]+)\s*<span class="news__ctg">([^<]*)</span>\s*</p>'
    r'\s*<p class="news__txt[^"]*">(.*?)</p>', re.S)

# ファンクラブごとの設定。cats は公式のタブの順（ニュースはタブには無いが「すべて」の中にある分類）。
# who はグループ別（フィード名・ファンクラブのページの uid・名前）。None なら、ファンクラブのトップのページにあるメンバーの一覧から読む
FC_SITES = {
    "fc": {
        "label": "ハロプロFC", "title": "ファンクラブ ニュース", "path": "/helloproject",
        "official": "Hello! Projectオフィシャルファンクラブ", "url": "https://www.upfc.jp/helloproject/news_list.php",
        "note": "Hello! Project オフィシャルファンクラブのニュース。公式のタブどおりに分けています（ニュースだけは、タブには無い分類です）。",
        "cats": [("news", "ニュース"), ("event", "イベント"), ("concert", "コンサート"), ("goods", "グッズ"), ("stream", "配信"), ("other", "その他")],
        "who": [("morningmusume", "MORNING", "モーニング娘。'26"), ("angerme", "ANGERME", "アンジュルム"),
                ("juicejuice", "JUICEJUICE", "Juice=Juice"), ("tsubakifactory", "TSUBAKIFACTORY", "つばきファクトリー"),
                ("beyooooonds", "BEYOOOOONDS", "BEYOOOOONDS"), ("ochanorma", "OCHANORMA", "OCHA NORMA"),
                ("rosychronicle", "ROSYCHRONICLE", "ロージークロニクル"), ("helloprokenshusei", "KENSYUSEI", "ハロプロ研修生")],
        "who_type": "group", "static_who": True,  # グループ別のフィードも作る
    },
    "mline": {
        "label": "M-line club FC", "title": "M-line club ファンクラブ ニュース", "path": "/m-line",
        "official": "M-line clubオフィシャルファンクラブ", "url": "https://www.upfc.jp/m-line/news_list.php",
        "note": "M-line club オフィシャルファンクラブのニュース。公式のタブどおりに分けています（ニュースだけは、タブには無い分類です）。人ごとに見たいときは「好きな人・グループ・カテゴリだけの RSS」で選べます。",
        "cats": [("news", "ニュース"), ("fcevent", "FCイベント"), ("ticket", "チケット"), ("goods", "グッズ"), ("contents", "コンテンツ"), ("other", "その他")],
        "who": None,
        "who_type": "member", "static_who": False,  # 29人分の静的なフィードは作らない（選択式で選ぶ）
    },
}


def fc_get(url):
    time.sleep(0.3)  # 続けて取りに行かない
    return hpwatch.get(url)


def fc_parse(page, url, prefix):
    """一覧（news_list.php。「すべて」の ctg00）の記事。上から新しい順。1件も読めなければ、作りが変わったとみなして失敗にする"""
    m = re.search(r'<div class="filter-atc news_list_wrap[^"]*" data-category="ctg00">(.*?)(?=<div class="filter-atc news_list_wrap|\Z)', page, re.S)
    rows = []
    for href, d, cat, title in FC_ITEM_RE.findall(m.group(1) if m else ""):
        title = unescape(re.sub(r"<[^>]+>", "", title)).strip()
        link = urljoin(url, unescape(href).strip())
        y, mo, da = (int(x) for x in d.split("."))
        # 記事ごとのIDがあるのは news_detail だけ。ほかは同じページを指す記事が複数あるので、中身から作る
        uid = re.search(r"news_detail\.php\?@uid=(\w+)", link)
        key = uid.group(1) if uid else "h" + hashlib.sha1(f"{d}|{cat}|{title}|{link}".encode()).hexdigest()[:12]
        rows.append({"guid": f"{prefix}-{key}", "d": d, "jd": dt.date(y, mo, da), "cat": cat.strip(), "title": title, "link": link})
    if not rows:
        raise RuntimeError(f"ファンクラブニュース: 記事が1件も読めない（サイトの作りが変わった？）{url}")
    return rows


def fc_item(r, idx, when, groups):
    return {
        "guid": r["guid"],
        "sort": f"{r['jd'].isoformat()}{99 - idx:02d}",  # 同じ日・同じ時刻の中は、ページの上にあるほうが新しい
        "title": f"{r['d']} [{r['cat']}] {r['title']}",
        "link": r["link"],
        "date": when.isoformat(),
        "html": f"<p>{escape(r['cat'])} ・ {escape(r['d'])}</p><p><a href={quoteattr(r['link'])}>ファンクラブサイトで読む</a></p>",
        "categories": [r["cat"]],
        "cat": r["cat"],
        "name": r["title"],
        "fcgroups": sorted(groups),  # 載っているグループ／人の一覧のキー
    }


def fc_people(cfg, state):
    """グループ／人の [(キー, ファンクラブのページの uid, 名前)]。設定に無ければ、トップのページから読む（読めなければ前回の分）"""
    if cfg["who"] is not None:
        return cfg["who"]
    try:
        top = fc_get(FC_BASE + cfg["path"] + "/")
        out, seen = [], set()
        for uid, x in re.findall(r'<a href="[^"]*artist/\?@uid=([A-Za-z0-9_-]+)[^"]*"[^>]*>(.*?)</a>', top, re.S):
            name = unescape(re.sub(r"<[^>]+>|\s+", " ", x)).strip()
            if name and uid not in seen:
                seen.add(uid)
                out.append((uid.lower(), uid, name))
        if not out:
            raise RuntimeError("メンバーの一覧が読めない")
        return out
    except Exception as e:
        if state and state.get("people"):
            print(f"warn: fc {cfg['path']}: {e}（前回のメンバーの一覧を使う）", file=sys.stderr)
            return [tuple(p) for p in state["people"]]
        raise


def update_fc(state, stamp, site, cfg):
    """一覧を見て、新しく載った記事を足す。戻り値: (記事, 新しい状態, 新しく見つけた件数)"""
    first = state is None
    items = list((state or {}).get("items") or [])
    gids = dict((state or {}).get("gids") or {})
    by_guid = {i["guid"]: i for i in items}
    list_url = FC_BASE + cfg["path"] + "/news_list.php"
    people = fc_people(cfg, state)

    # 「すべて」。初回は2ページ分で始める。ふだんは、見たことのある記事に当たったら、それより先は新しくない
    fetched = []
    for pg in range(1, FC_PAGES + 1):
        url = list_url + ("?@rst=all" if pg == 1 else f"?@pg={pg}&@tbl=news")
        rows = fc_parse(fc_get(url), url, site)
        fetched += [(r, len(fetched) + n) for n, r in enumerate(rows)]
        if (first and pg >= 2) or (not first and any(r["guid"] in by_guid for r in rows)):
            break
    in_all = {r["guid"] for r, _ in fetched}

    # グループ別・人別（1ページ目だけ）。記事そのものにはグループ・人の印が無いので、どの一覧に載っているかで決める。
    # 2ページ目以降は、絞り込みがセッションに依るので見ない。1つが失敗しても、ほかは続ける
    member = {}
    for slug, uid, _ in people:
        try:
            if slug not in gids:  # 番号（gid）は、そのページの「view more」のリンクにある
                m = re.search(r"news_list\.php\?gid=(\d+)", fc_get(f"{FC_BASE}{cfg['path']}/artist/?@uid={uid}&@rst=all"))
                if not m:
                    raise RuntimeError("番号が見つからない")
                gids[slug] = int(m.group(1))
            url = f"{list_url}?gid={gids[slug]}&@rst=all"
            rows = fc_parse(fc_get(url), url, site)
        except Exception as e:
            print(f"warn: {site} {slug}: {e}", file=sys.stderr)
            continue
        for pos, r in enumerate(rows):
            member.setdefault(r["guid"], set()).add(slug)
            if r["guid"] not in in_all:  # 「すべて」の範囲より古いが、その一覧にはある記事
                in_all.add(r["guid"])
                fetched.append((r, 50 + pos))

    for i in items:  # 既に持っている記事に、グループ／人を足す
        g = member.get(i["guid"])
        if g:
            i["fcgroups"] = sorted(set(i.get("fcgroups") or []) | g)

    recent = stamp.date() - dt.timedelta(days=NEWS_LATE_DAYS)
    new = []
    for r, idx in fetched:
        if r["guid"] in by_guid:
            continue
        noon = dt.datetime.combine(r["jd"], dt.time(12), JST)
        # 初回と、公式の日付が古い記事は、日付の正午のまま。新しい記事は、見つけた時刻（分・秒は0）
        it = fc_item(r, idx, noon if first or r["jd"] < recent else stamp, member.get(r["guid"], set()))
        by_guid[r["guid"]] = it
        new.append(it)
    items = sorted(new + items, key=lambda i: (as_dt(i["date"]), str(i["sort"])), reverse=True)[:FC_KEEP]
    return items, {"items": items, "gids": gids, "people": [list(p) for p in people]}, 0 if first else len(new)


def build_fc(out, state_dir, feed_base, stamp, site):
    """ファンクラブニュースのフィードを書き出す。取得に失敗しても、前回の状態があればそれで書く（他のフィードの公開を止めない）"""
    cfg = FC_SITES[site]
    path = os.path.join(state_dir, "rss_fc.json" if site == "fc" else f"rss_fc_{site}.json")
    state = None
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            state = json.load(f)
    try:
        items, new_state, found = update_fc(state, stamp, site, cfg)
        common.HEALTH.ok(f"ファンクラブニュース（{cfg['official']}）")
    except Exception as e:
        if state is None:
            raise
        common.HEALTH.fail(f"ファンクラブニュース（{cfg['official']}）", e)
        print(f"warn: {site}: {e}（前回の状態で書く）", file=sys.stderr)
        items, new_state, found = state["items"], None, 0
    people = [tuple(p) for p in (new_state or state).get("people") or cfg["who"] or []]
    list_url = FC_BASE + cfg["path"] + "/news_list.php"
    slug_of = {label: slug for slug, label in cfg["cats"]}

    feeds = []

    def emit(rel, name, part, subset):
        url = f"{feed_base}/{rel}"
        write(os.path.join(out, rel), rss_xml(
            f"{cfg['title']} ― {name}", f"{FC_BASE}{cfg['path']}/ のファンクラブニュース（{name}）・非公式",
            list_url + "?@rst=all", url, newest(subset)))
        feeds.append({"site": site, "kind": "news", "name": name, "url": url, "part": part})

    emit(f"{site}/all.xml", "全体", "category", items)
    for slug, name in cfg["cats"]:
        emit(f"{site}/{slug}.xml", name, "category", [i for i in items if slug_of.get(i["cat"]) == slug])
    if cfg["static_who"]:
        for slug, _, name in people:
            emit(f"{site}/group/{slug}.xml", name, "group", [i for i in items if slug in (i.get("fcgroups") or [])])
    if new_state is not None:
        save_state(path, new_state)
    print(f"{site} news: 記事{len(items)} 新規{found}{'（初回）' if state is None else ''}")
    rows = [dict(i, who=i.get("fcgroups") or [], cats=[slug_of[i["cat"]]] if i["cat"] in slug_of else [],
                 general=not i.get("fcgroups")) for i in items]
    source = selectable.make_source(out, site, cfg["official"], "news", "ファンクラブニュース", rows,
                                    [(slug, name, cfg["who_type"]) for slug, _, name in people], cfg["cats"], who_all=True)
    return feeds, [source]


# ---------- ハロショ（helloshop.info） ----------
# 公式が WordPress で RSS（/feed）を出している。記事（題名・リンク・公開時刻・カテゴリ）を、状態ファイルに溜めていく。
# 本文・画像は持たない（公式のRSSに入っているが、読まない）。更新の確認は時計（Cloudflare）が /feed の Last-Modified を見る。
# 取りに行くときは、前回の ETag を付ける（変わっていなければ 304 で、中身は送られない）

SHOP_BASE = "https://www.helloshop.info"
SHOP_KEEP = 300   # 状態ファイルに残す記事数
SHOP_PAGES = 3    # 初回に見るページ数（1ページ10件。約30日分）。ふだんは1ページ目だけ（全部新しければ次のページも）
# タグ（グループ。公式の /tag/{ID}/）とカテゴリ（公式の /category/{ID}/）。新しいものが増えたら、ここに足す
SHOP_WHO = [("morningmusume", "モーニング娘。'26"), ("angerme", "アンジュルム"), ("juicejuice", "Juice=Juice"),
            ("tsubakifactory", "つばきファクトリー"), ("beyooooonds", "BEYOOOOONDS"), ("ocha-norma", "OCHA NORMA"),
            ("rosychronicle", "ロージークロニクル"), ("sotsugyo", "ハロプロ卒業メンバー"), ("kensyu", "ハロプロ研修生"), ("other", "その他")]
# 画面（選んで作る RSS）に出すカテゴリ。名前は、公式のメニューの呼び方（2026-12 のリニューアル後）。キーは、保存済みの URL が使えるように、変えない
SHOP_CATS = [("news", "お知らせ"), ("event", "イベント"), ("goods", "その他グッズ"), ("photo", "生写真"),
             ("shop", "ショップ情報"), ("extra", "臨時店")]
# 画面からは外したが、キーは受け付けるカテゴリ（リニューアルで付かなくなった。昔の記事には付いている）
SHOP_RETIRED = {"shops": "店舗"}
# 公式のRSSのカテゴリの名前 → キー。リニューアルで、呼び名が変わった（グッズ情報→グッズ、生写真情報→生写真、ショップ情報→ショップ、店舗→店頭）。
# 溜めた記事には、昔の呼び名も新しい呼び名も混ざる。画面（公式のメニュー）では「お知らせ」「イベント」が前に出たが、RSS の呼び名は同じ。
# 呼び名が変わったら、ここに足す（知らせが Discord に来る: shop_unknown）
SHOP_CAT_LABELS = {"お知らせ": "news", "イベント": "event", "グッズ": "goods", "グッズ情報": "goods", "生写真": "photo", "生写真情報": "photo",
                   "ショップ": "shop", "ショップ情報": "shop", "店頭": "shops", "店舗": "shops", "臨時店": "extra"}
# 店舗・販売の印（リニューアルで、「店舗」の代わりに付くようになった）。画面では、カテゴリとは別の項目（カテゴリと組み合わせて絞れる）
SHOP_STORES = [("tokyo", "東京"), ("nagoya", "名古屋"), ("osaka", "大阪"), ("webstore", "WebStore")]
# 記事に、あとから付く状態の印（知っている呼び名だが、出なくなっても知らせない）
SHOP_STATUS_LABELS = {"掲載期間終了"}


def shop_get(url, etag=None):
    """戻り値: (本文, ETag)。前回から変わっていなければ (None, 前回のETag)。
    接続が途中で切れたとき（一時的なことが多い）は、少し待って3回まで試す。404・500 など、公式が返したエラーは、すぐ失敗にする"""
    headers = {"User-Agent": hpwatch.UA}
    if etag:
        headers["If-None-Match"] = etag
    for i in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as r:
                return r.read().decode("utf-8"), r.headers.get("ETag")
        except urllib.error.HTTPError as e:
            if e.code == 304:
                return None, etag
            raise
        except (urllib.error.URLError, ConnectionError, TimeoutError):
            if i == 2:
                raise
            time.sleep(3 * (i + 1))


def shop_classify(labels):
    """公式のカテゴリ・タグの名前 → (グループのキー, カテゴリのキー, グループの印が無いか)"""
    who_of = {label: key for key, label in SHOP_WHO}
    who = [who_of[x] for x in labels if x in who_of]
    return who, list(dict.fromkeys(SHOP_CAT_LABELS[x] for x in labels if x in SHOP_CAT_LABELS)), not who or set(who) <= {"other"}


def shop_stores(labels):
    """公式のカテゴリ・タグの名前 → 店舗・販売のキー（東京・名古屋・大阪・WebStore）"""
    of = {label: key for key, label in SHOP_STORES}
    return [of[x] for x in dict.fromkeys(labels) if x in of]


def shop_unknown(items):
    """分類できない呼び名（カテゴリ・グループ・店舗・販売のどれでもない名前）と、カテゴリが1つも付かない記事の数。
    公式がカテゴリを作り替えたとき（リニューアルで起きた）に、気づくため"""
    known = {l for _, l in SHOP_WHO} | set(SHOP_CAT_LABELS) | {l for _, l in SHOP_STORES} | SHOP_STATUS_LABELS
    labels = sorted({l for i in items for l in i["categories"]} - known)
    return labels, sum(1 for i in items if not shop_classify(i["categories"])[1])


SHOP_SILENT_MIN = 40    # 「出なくなった」と見る、最低の件数（その分類の最後の記事より新しい記事が、これより多い）
SHOP_SILENT_DAYS = 14   # 同じく、最低の日数（最後の記事が、最新の記事より、これより前）。一度に何十件も載る日があるので、件数だけでは見ない
SHOP_SILENT_MULT = 2    # 過去の最大の間隔（日）の、この倍まで待つ
SHOP_SILENT_HISTORY = 3  # 過去に、これ以上出ていた分類だけ見る


def shop_units(labels):
    """見張る単位: カテゴリはキー（新旧の呼び名を、まとめる。付かなくなったものは見ない）、店舗・販売の印は、呼び名そのまま"""
    names = dict(SHOP_CATS)
    cats = [k for k in shop_classify(labels)[1] if k in names]
    stores = {l for _, l in SHOP_STORES}
    return [("cat:" + k, names[k]) for k in cats] + [("label:" + l, l) for l in dict.fromkeys(labels) if l in stores]


def shop_silent(items, seen_units):
    """前は付いていたのに、出なくなった分類（キー → 名前）。items は新しい順。
    その分類の最後の記事より、新しい記事が SHOP_SILENT_MIN 件より多く、かつ、最新の記事より max(SHOP_SILENT_DAYS, 過去の最大の間隔（日）× SHOP_SILENT_MULT) 日より前のとき。
    溜めた記事がまだ SHOP_SILENT_MIN 件に届かない間は、見ない。溜めた記事から消えたもの（seen_units にだけ残る）も、出なくなった扱い"""
    pos, name = {}, {}
    for n, i in enumerate(items):
        for u, label in shop_units(i["categories"]):
            pos.setdefault(u, []).append((n, as_dt(i["date"]).date()))
            name[u] = label
    if len(items) < SHOP_SILENT_MIN:
        return {}
    latest = as_dt(items[0]["date"]).date()
    out = {}
    for u, v in pos.items():
        if len(v) < SHOP_SILENT_HISTORY:
            continue
        gap = max((a[1] - b[1]).days for a, b in zip(v, v[1:]))
        if v[0][0] > SHOP_SILENT_MIN and (latest - v[0][1]).days > max(SHOP_SILENT_DAYS, SHOP_SILENT_MULT * gap):
            out[u] = name[u]
    retired = {"cat:" + k for k in SHOP_RETIRED}
    for u in seen_units:
        if u not in pos and u not in retired:
            out[u] = u.split(":", 1)[1]
    return out


def shop_notice(items, state_dir, hook=None):
    """公式のカテゴリが変わったかもしれないとき、Discord（hook）か標準出力に知らせる。同じことは1回だけ（また出たら、次の知らせに備える）。
    ・見たことの無い呼び名／カテゴリが1つも付かない記事（呼び名が変わった・増えた）
    ・前は付いていたのに、出なくなった分類（無くなった）
    記録は state/shop_labels_notified.json。戻り値: 知らせた件数"""
    path = os.path.join(state_dir, "shop_labels_notified.json")
    done = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            done = json.load(f) or {}
    labels, _ = shop_unknown(items)
    new = [l for l in labels if l not in (done.get("labels") or [])]
    nocat_guids = [i["guid"] for i in items if not shop_classify(i["categories"])[1]]
    new_nocat = [g for g in nocat_guids if g not in (done.get("nocat") or [])]
    seen_units = set(done.get("units") or []) | {u for i in items for u, _ in shop_units(i["categories"])}
    silent = shop_silent(items, set(done.get("units") or []))
    new_silent = {u: n for u, n in silent.items() if u not in (done.get("silent") or [])}
    lines = []
    if new:
        lines.append("見たことの無いカテゴリ・タグ: " + "、".join(f"「{l}」" for l in new))
        lines += [f"・「{l}」 例: " + " / ".join(i["title"][:40] for i in [i for i in items if l in i["categories"]][:2]) for l in new]
    if new_nocat:
        lines.append(f"カテゴリが付かない記事: {len(new_nocat)}件（選んで作る RSS で、カテゴリで絞ると出ません）")
        lines += ["・" + next(i["title"] for i in items if i["guid"] == g)[:50] for g in new_nocat[:5]]
    if new_silent:
        lines.append("前は付いていたのに、出なくなったカテゴリ・印: " + "、".join(f"「{n}」" for n in new_silent.values())
                     + f"（最後の記事から、新しい記事が{SHOP_SILENT_MIN}件より多く、{SHOP_SILENT_DAYS}日以上たっています。公式が止めた・呼び名を変えたのかもしれません）")
    state_out = {"labels": sorted(set(done.get("labels") or []) | set(labels)),
                 "nocat": (nocat_guids + [g for g in done.get("nocat") or [] if g not in nocat_guids])[:100],
                 "units": sorted(seen_units), "silent": sorted(silent)}   # 出なくなった分類は、また出たら外れる（次に消えたとき、また知らせる）
    if not (new or new_nocat or new_silent):
        save_state(path, state_out)
        return 0
    lines.append("fc_shop.py の SHOP_CATS・SHOP_CAT_LABELS・SHOP_STORES・SHOP_WHO・SHOP_STATUS_LABELS に足す／直す（https://www.helloshop.info/feed と /category/info/feed・/category/event/feed で確かめる）。")
    embed = {"title": "ハロショ: カテゴリが変わったかもしれません", "description": "\n".join(lines)[:3500], "color": 0xE0A000}
    if hook:
        hpwatch.send_embeds(hook, [embed], "ハロショ", suffix="")
    else:
        print(embed["title"] + "\n" + embed["description"])
    save_state(path, state_out)
    return len(new) + len(new_nocat) + len(new_silent)


def shop_parse(xml_text):
    rows = []
    for it in ET.fromstring(xml_text).find("channel").findall("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        guid = (it.findtext("guid") or link).strip()
        pub = it.findtext("pubDate")
        if not (title and pub):
            continue
        labels = [c.text.strip() for c in it.findall("category") if c.text]
        pid = re.search(r"[?&]p=(\d+)", guid)
        who, cats, general = shop_classify(labels)
        rows.append({
            "guid": "shop-" + (pid.group(1) if pid else hashlib.sha1(guid.encode()).hexdigest()[:12]),
            "sort": parsedate_to_datetime(pub).astimezone(JST).isoformat(),
            "title": title, "name": title, "link": link, "html": "",
            "date": parsedate_to_datetime(pub).astimezone(JST).isoformat(),
            "categories": labels,  # 公式のカテゴリ・タグの名前をそのまま
            "who": who, "cats": cats, "stores": shop_stores(labels),
            "general": general,  # グループのタグが無い（店舗・お知らせなど）
        })
    return rows


def update_wp(state, feed, parse, pages, keep=SHOP_KEEP, reseed=False):
    """WordPress の公式のRSS（ハロショ・ジャストプロ）を見て、新しい記事を足す。戻り値: (記事, 新しい状態, 新しく見つけた件数)
    parse(本文) は、対象の記事の行（rows）と、見た記事の全部の guid（seen。対象外も含む）を返す。
    reseed: 溜めた記事は残したまま、初回と同じように、最初のページから pages ページ分を取り直す（対象を増やしたとき、さかのぼって拾うため）。
    対象外の記事が多いサイトでも、「前に見た記事に着いたら、次のページを見ない」が効くように、見た guid も状態に持つ"""
    first = state is None or reseed
    items = list((state or {}).get("items") or [])
    seen = [] if reseed else list((state or {}).get("seen") or [])
    etag = None if reseed else (state or {}).get("etag")
    have = {i["guid"] for i in items} | set(seen)
    fetched, new_etag, all_seen = [], etag, []
    for pg in range(1, pages + 1):
        body, e = shop_get(feed + (f"?paged={pg}" if pg > 1 else ""), None if first or pg > 1 else etag)
        if pg == 1:
            new_etag = e
        if body is None:  # 前回から変わっていない
            break
        rows, guids = parse(body)
        fetched += rows
        all_seen += guids
        if (first and pg >= pages) or (not first and any(g in have for g in guids)):
            break
        time.sleep(0.5)
    by_guid = {i["guid"]: i for i in items}
    for r in fetched:   # 公式は、載せたあとに、カテゴリ・タグを付け替える（リニューアルのときも、掲載期間が終わったときも）。取り直した分は、最新のものにする
        if r["guid"] in by_guid:
            for k in ("categories", "who", "cats", "stores", "general"):
                by_guid[r["guid"]][k] = r[k]
    new = []
    stored = {i["guid"] for i in items}
    for r in fetched:
        if r["guid"] not in stored:
            stored.add(r["guid"])
            new.append(r)
    items = sorted(new + items, key=lambda i: (i["date"], i["guid"]), reverse=True)[:keep]
    seen = list(dict.fromkeys(all_seen + seen))[:100]
    state_out = {"items": items, "etag": new_etag}
    if seen and any(g not in stored for g in seen):  # 対象外の記事を見たサイトだけ、見た記事の記録を持つ
        state_out["seen"] = seen
    return items, state_out, 0 if first else len(new)


def update_shop(state):
    return update_wp(state, SHOP_BASE + "/feed", lambda t: (lambda r: (r, [x["guid"] for x in r]))(shop_parse(t)), SHOP_PAGES)


def build_shop(out, state_dir, now):
    """ハロショの選択式フィードの元データを書く。取得に失敗しても、前回の状態があればそれで書く"""
    path = os.path.join(state_dir, "rss_helloshop.json")
    state = None
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            state = json.load(f)
    try:
        items, new_state, found = update_shop(state)
        common.HEALTH.ok("ハロー！プロジェクト オフィシャルショップ")
    except Exception as e:
        if state is None:
            raise
        common.HEALTH.fail("ハロー！プロジェクト オフィシャルショップ", e)
        print(f"warn: helloshop: {e}（前回の状態で書く）", file=sys.stderr)
        items, new_state, found = state["items"], None, 0
    for i in items:   # 溜めた記事も、今の対応表で分け直す（公式が呼び名を変えたとき、昔の分も合わせる）
        i["who"], i["cats"], i["general"] = shop_classify(i["categories"])
        i["stores"] = shop_stores(i["categories"])
    if new_state is not None:
        new_state["items"] = items
    shop_notice(items, state_dir, os.environ.get("DISCORD_WEBHOOK_URL"))
    source = selectable.make_source(
        out, "helloshop", "ハロー！プロジェクト オフィシャルショップ", "news", "新着情報（タイトルだけ）", items,
        [(k, n, "group") for k, n in SHOP_WHO], SHOP_CATS, who_all=True, store_info=SHOP_STORES, cat_hidden=list(SHOP_RETIRED.items()),
        note="ハロショの公式のRSSから溜めた記事の、タイトルだけを返します（本文・画像は返しません）。最初は直近30日分から始まります。")
    if new_state is not None:
        save_state(path, new_state)
    print(f"helloshop news: 記事{len(items)} 新規{found}{'（初回）' if state is None else ''}")
    return [source]


# ---------- アメブロ（ハロプロのグループ・メンバーのブログ） ----------
# 保存しない。リーダーが取りに来たときに、Worker（watcher/src/ameblo.js）が選んだブログのRSSを取りに行って、題名だけにして返す。
# ここでは、選ぶ画面と Worker に渡す選択肢（グループ・メンバーと、そのブログのID）だけを作る。
# ブログのIDは、公式のプロフィールの blogSlug（グループ: そのグループのブログ全部／メンバー: その人のブログ）。手で持つ対応表は無い。
# ブログ全体を見たいだけなら、公式のRSS（https://rssblog.ameba.jp/{ブログのID}/rss20.xml）をそのまま使うほうが確実なので、そのURLを一覧に載せる。
# JPROOM・アップフロントは、1人に1つのブログなので、対象にしない（ブログ全体＝その人の公式のRSS）。
# 人で絞れるのは、グループのブログに複数のメンバーの記事が混ざっていて、テーマ（カテゴリ）でも分かれていないハロプロだけ

def ameblo_source(profiles, pm):
    groups, persons = [], []
    for pid in sorted(profiles, key=lambda k: int(k)):
        p = profiles[pid]
        key, name, typ = pm[str(pid)]
        blogs = [b for b in (p.get("blogSlug") or []) if b]
        if not blogs or not name.strip():
            continue
        row = {"key": key, "label": name, "blogs": blogs}
        if typ == "group":
            groups.append(dict(row, type="group"))
        elif typ == "member":
            persons.append(dict(row, type="person"))
    return {
        "site": "ameblo", "siteLabel": "アメブロ（ハロプロ）", "kind": "blog", "kindLabel": "ブログ（題名だけ）",
        "live": {"type": "ameblo"}, "general": False, "who": groups + persons, "cat": [],
        "note": "ハロプロのグループ・メンバーのブログから、題名だけを返します（本文は返しません）。グループは、そのグループのブログの記事全部。"
                "メンバーは、そのメンバーのブログのうち、題名にその名前がある記事です（名前を書かない記事は拾えません）。"
                "ブログ全体を見たいときは、トップの一覧にある公式のRSSを使ってください。",
    }


# ---------- YouTube（公式のチャンネル。保存しない・リーダーが取りに来たときに取りに行く） ----------
# 公式の一覧（https://helloproject.com/link/）にあるチャンネルと、JPRTube・decarbo46。個人のチャンネルは、今の事務所に所属している人だけ。
# RSS: https://www.youtube.com/feeds/videos.xml?channel_id=UC…（最新15件・公式のもの）。チャンネルのIDは、チャンネルのページの
# RSSの印（<link rel="alternate" type="application/rss+xml">）から1回だけ引いて、state/youtube_channels.json に残す（毎回は引かない）。
# 動画とShortsは、リンクの形（/shorts/）で見分ける。保存しないので、本文の説明は持たない。埋め込み（embed=1）は、公式の埋め込みプレーヤー

YT_CHANNELS = [
    # (key, チャンネルのURL[, 種別: 省略は group（チャンネル）／person（個人）])  名前は、ページから引く
    ("morningmusume", "https://www.youtube.com/user/morningmusumechannel"),
    ("angerme", "https://www.youtube.com/c/angerme"),
    ("juicejuice", "https://www.youtube.com/user/juicejuicechannel"),
    ("tsubakifactory", "https://www.youtube.com/c/tsubakifactory"),
    ("hapisugo", "https://www.youtube.com/c/hapisugo"),
    ("beyooooonds", "https://www.youtube.com/c/beyooooonds"),
    ("beyonobi", "https://www.youtube.com/c/beyonobi"),
    ("ochanorma", "https://www.youtube.com/c/ochanorma"),
    ("rosychronicle", "https://www.youtube.com/@rosychronicle"),
    ("kenshusei", "https://www.youtube.com/user/helloprokenshusei"),
    ("helloprojectstation", "https://www.youtube.com/helloprojectstation"),
    ("mlinemusic", "https://www.youtube.com/c/mlinemusic"),
    ("upfrontchannel", "https://www.youtube.com/@upfrontchannel"),
    ("satoyama", "https://www.youtube.com/user/satoyamachannel"),
    ("omake", "https://www.youtube.com/@omake"),
    ("kimitsuta", "https://www.youtube.com/@kimitsuta"),
    ("uffanclub", "https://www.youtube.com/@UFfanclub"),
    ("jprtube", "https://www.youtube.com/@JPR_Tube"),
    ("decarbo46", "https://www.youtube.com/@decarbo46"),
    # 個人（今の事務所に所属している人だけ。アップフロントクリエイト・JPROOM・ジャストプロ）。画面では「メンバー・個人」に入る
    ("takahashi_ai", "https://www.youtube.com/@lab3546", "person"),
    ("suzuki_airi", "https://www.youtube.com/@airisuzukich", "person"),
    ("rina_katsuta", "https://www.youtube.com/@rinakatsuta_official", "person"),
    ("miyamoto_karin", "https://www.youtube.com/@miyamotokarin", "person"),
    ("mai_ozeki", "https://www.youtube.com/@ozeki_mai", "person"),
    ("miki_fujimoto", "https://www.youtube.com/@hello_mikitty", "person"),
    ("rika_shimakura", "https://www.youtube.com/@shimakurarika", "person"),   # JPROOM に移った（BEYOOOOONDS を卒業）
]
YT_ID_RE = re.compile(r'<link rel="alternate" type="application/rss\+xml"[^>]*channel_id=(UC[\w-]{22})')
YT_ID_RE2 = re.compile(r'"externalId":"(UC[\w-]{22})"')
YT_NAME_RE = re.compile(r"<title>([^<]*?)(?: - YouTube)?</title>")


def youtube_resolve(url):
    """チャンネルのページから (チャンネルのID, 名前) を引く。引けなければ None"""
    req = urllib.request.Request(url, headers={"User-Agent": hpwatch.UA, "Accept-Language": "ja"})
    with urllib.request.urlopen(req, timeout=30) as r:
        html = r.read().decode("utf-8", "replace")
    m = YT_ID_RE.search(html) or YT_ID_RE2.search(html)
    n = YT_NAME_RE.search(html)
    if not m:
        return None
    return m.group(1), unescape(n.group(1)).strip() if n else url


def youtube_source(state_dir):
    path = os.path.join(state_dir, "youtube_channels.json")
    known = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            known = json.load(f)
    changed, who = False, []
    for key, url, *typ in YT_CHANNELS:
        rec = known.get(key)
        if not rec or rec.get("url") != url:
            try:
                got = youtube_resolve(url)
            except (urllib.error.URLError, OSError) as e:
                got = None
                print(f"YouTube: {key} のチャンネルのIDを引けませんでした（{e}）", file=sys.stderr)
            if not got:
                continue
            rec = known[key] = {"url": url, "id": got[0], "name": got[1]}
            changed = True
        who.append({"key": key, "label": rec["name"], "type": typ[0] if typ else "group", "channels": [rec["id"]], "url": rec["url"]})
        time.sleep(0.5)
    if changed:
        save_state(path, known)
    if not who:
        return None
    return {
        "site": "youtube", "siteLabel": "YouTube（ハロプロ公式）", "kind": "video", "kindLabel": "動画",
        "live": {"type": "youtube"}, "general": False, "embed": True, "who": who,
        "cat": [{"key": "video", "label": "動画"}, {"key": "shorts", "label": "Shorts"}],
        "note": "ハロプロ公式のYouTubeチャンネル（グループ・ハロ！ステ・M-line Music・JPRTubeなど）の新しい動画の題名を返します。"
                "動画とShortsは分けて選べます。保存はしません。最新15件までなので、チャンネルによっては数日分です。"
                "「動画を埋め込む」を選ぶと、公式の埋め込みプレーヤーを記事に入れます（リーダーによっては表示されません）。",
    }
