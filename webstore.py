"""ハロショ WebStore（webstore.helloshop.info）のお知らせ。公式にRSSが無いので、お知らせの一覧のページを読んで、フィードにする。

- 一覧（/news/list）は、全件が1ページに並ぶ（ページ分けは無い。?page=2 も同じ中身）。件数は少ない（2026-12 で6件）。
- 1件ごとのURLは無い。「#newsId-N」は一覧の並び順の番号で、新しいお知らせが載るとずれるので、リンクには使わない。
  リンクは、一覧のページに、記事ごとに違う「#hr-…」を付ける（ページは、普通に開く。リーダーが、リンクで重複を判定しても、潰れないように）。
- 更新の印（ETag・Last-Modified）が無い（HEAD も使えない）ので、rss.yml が動くたびに、一覧を取って、新しく載ったものだけを足す。
- 題名は、お知らせの見出し（最初の <strong>）。見出しが変わったもの（【更新】が付くなど）は、新しいお知らせとして出る。本文は持たない。
- 記事の時刻は、ファンクラブと同じ決め方: 初回と、公式の日付が古い記事は、日付の正午。新しい記事は、見つけた時刻（分・秒は0）。
- 取得に失敗したとき・記事が1件も読めないとき（書式が変わった）は、前回の状態で書く（失敗の見張りが知らせる）
"""
import datetime as dt
import hashlib
import json
import os
import re
import sys
from html import unescape

import common
import fc_shop
import selectable
from common import JST, NEWS_LATE_DAYS, as_dt, newest, rss_xml, save_state, write
from siteconf import WEBSTORE

KEEP = 100   # 状態ファイルに残す記事数


def parse(html):
    """一覧のページ → お知らせの行（ページの上＝新しい順）。1件も読めなければ、ValueError"""
    rows, seen = [], set()
    for idx, m in enumerate(re.finditer(r'<article class="p-newsList-content__main"[^>]*>(.*?)</article>', html, re.S)):
        body = m.group(1)
        d = re.search(r'date-posted">\s*(\d{4})\.(\d{1,2})\.(\d{1,2})\s*<', body)
        if not d:
            continue
        day = dt.date(int(d.group(1)), int(d.group(2)), int(d.group(3)))
        s = re.search(r"<strong>(.*?)</strong>", body, re.S)
        raw = s.group(1) if s else re.sub(r'<p class="p-newsList-content__article-date-posted">.*?</p>', "", body, flags=re.S)
        title = re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", raw))).strip()[:200]
        if not title:
            continue
        key = hashlib.sha1(f"{day.isoformat()}|{title}".encode()).hexdigest()
        if key in seen:   # 同じ日の同じ見出しが2つ（まれ）は、1つにする
            continue
        seen.add(key)
        rows.append({"guid": "webstore-" + key[:12], "day": day, "title": title, "idx": idx,
                     "link": f"{WEBSTORE['list']}#hr-{day:%Y%m%d}-{key[:6]}"})
    if not rows:
        raise ValueError("お知らせが1件も読めない（書式が変わったかもしれない）")
    return rows


def item(r, when):
    return {"guid": r["guid"], "sort": f"{r['day'].isoformat()} {99 - r['idx']:02d}",   # 同じ日は、ページの上のほうが新しい
            "title": r["title"], "name": r["title"], "link": r["link"], "html": "", "date": when.isoformat(), "categories": [],
            "who": [], "cats": []}


def update(state, stamp, html):
    """一覧を見て、新しく載ったお知らせを足す。戻り値: (記事, 新しい状態, 新しく見つけた件数)。出したあとの記事は、編集しない"""
    first = state is None
    items = list((state or {}).get("items") or [])
    have = {i["guid"] for i in items}
    recent = stamp.date() - dt.timedelta(days=NEWS_LATE_DAYS)
    new = []
    for r in parse(html):
        if r["guid"] in have:
            continue
        have.add(r["guid"])
        noon = dt.datetime.combine(r["day"], dt.time(12), JST)
        new.append(item(r, noon if first or r["day"] < recent else stamp))
    items = sorted(new + items, key=lambda i: (as_dt(i["date"]), str(i["sort"])), reverse=True)[:KEEP]
    return items, {"items": items}, 0 if first else len(new)


def build(out, state_dir, feed_base, stamp):
    """フィード（/webstore/news/all.xml）と、選んで作る RSS の元データを書く。戻り値: (フィード, [選ぶ画面の元データ])"""
    path = os.path.join(state_dir, "rss_webstore.json")
    state = None
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            state = json.load(f)
    try:
        body, _ = fc_shop.shop_get(WEBSTORE["list"])
        items, new_state, found = update(state, stamp, body)
        common.HEALTH.ok(WEBSTORE["title"])
    except Exception as e:
        if state is None:
            raise
        common.HEALTH.fail(WEBSTORE["title"], e)
        print(f"warn: webstore: {e}（前回の状態で書く）", file=sys.stderr)
        items, new_state, found = state["items"], None, 0
    url = f"{feed_base}/webstore/news/all.xml"
    write(os.path.join(out, "webstore/news/all.xml"), rss_xml(
        f"{WEBSTORE['title']} ― お知らせ", f"{WEBSTORE['label']}のお知らせ（公式にRSSが無いので、一覧のページから作っています）・非公式",
        WEBSTORE["list"], url, newest(items)))
    feeds = [{"site": "webstore", "kind": "news", "name": "お知らせ", "url": url}]
    source = selectable.make_source(
        out, "webstore", WEBSTORE["label"], "news", "お知らせ（タイトルだけ）", items, [], [],
        note="WebStore の公式にはRSSが無いので、お知らせの一覧のページから作っています（タイトルだけ）。人・グループ・カテゴリは無いので、言葉で絞ります。")
    source["general"] = False   # 「全体のもの」の項目は出さない
    if new_state is not None:
        save_state(path, new_state)
    print(f"webstore news: 記事{len(items)} 新規{found}{'（初回）' if state is None else ''}")
    return feeds, [source]
