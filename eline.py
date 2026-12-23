"""e-LineUP!（e-lineup.com。旧 e-LineUP!Mall の後の、オンラインストア）のお知らせ。Shopify の公式の Atom（/blogs/news.atom）を読んで、フィードにする。

- 公式の Atom に、記事の題名・URL・公開日時（時刻つき）が入っている。本文・画像・担当者名は持たない。
- タグ（カテゴリ）は、公式の記事に付いていない（2026-12 時点）。付いたら、人・グループ・カテゴリの絞り込みを考える。いまは、言葉だけで絞る。
- 日付は公開日時（published）を、そのまま使う。公式が後から直した記事（updated）は、編集しない（出したあとの記事は、編集しない）。
- guid・リンクは、公式の記事の URL。公式が URL を変えたら、新しい記事として出る。
- 更新の印（ETag）は、毎回変わる（中身が同じでも）ので、検知には使わない。rss.yml が動くたびに取る（軽い）。
- 取得に失敗したとき・記事が1件も読めないとき（書式が変わった）は、前回の状態で書く（失敗の見張りが知らせる）
"""
import datetime as dt
import hashlib
import json
import os
import sys
import xml.etree.ElementTree as ET
from html import unescape

import common
import fc_shop
import selectable
from common import as_dt, newest, rss_xml, save_state, write
from siteconf import ELINE

KEEP = 100   # 状態ファイルに残す記事数
ATOM = "{http://www.w3.org/2005/Atom}"


def parse(xml_text):
    """公式の Atom → お知らせの行（新しい順）。1件も読めなければ、ValueError"""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as e:
        raise ValueError(f"Atom が読めない: {e}")
    rows, seen = [], set()
    for e in root.findall(f"{ATOM}entry"):
        title = " ".join(unescape((e.findtext(f"{ATOM}title") or "")).split())[:200]
        link_el = e.find(f"{ATOM}link[@rel='alternate']")
        if link_el is None:
            link_el = e.find(f"{ATOM}link")
        link = (link_el.get("href") if link_el is not None else "") or ""
        when = e.findtext(f"{ATOM}published") or e.findtext(f"{ATOM}updated") or ""
        if not title or not link.startswith("https://") or not when:
            continue
        try:
            date = dt.datetime.fromisoformat(when)
        except ValueError:
            continue
        if date.tzinfo is None:
            date = date.replace(tzinfo=common.JST)
        key = e.findtext(f"{ATOM}id") or link
        if key in seen:
            continue
        seen.add(key)
        rows.append({"guid": "elineup-" + hashlib.sha1(key.encode()).hexdigest()[:12], "title": title, "link": link, "date": date})
    if not rows:
        raise ValueError("お知らせが1件も読めない（書式が変わったかもしれない）")
    return rows


def item(r):
    return {"guid": r["guid"], "sort": r["date"].isoformat(), "title": r["title"], "name": r["title"], "link": r["link"], "html": "",
            "date": r["date"].isoformat(), "categories": [], "who": [], "cats": []}


def update(state, html):
    """Atom を見て、新しく載ったお知らせを足す。戻り値: (記事, 新しい状態, 新しく見つけた件数)。出したあとの記事は、編集しない"""
    first = state is None
    items = list((state or {}).get("items") or [])
    have = {i["guid"] for i in items}
    new = [item(r) for r in parse(html) if r["guid"] not in have]
    items = sorted(new + items, key=lambda i: (as_dt(i["date"]), str(i["sort"])), reverse=True)[:KEEP]
    return items, {"items": items}, 0 if first else len(new)


def build(out, state_dir, feed_base):
    """フィード（/e-lineup/news/all.xml）と、選んで作る RSS の元データを書く。戻り値: (フィード, [選ぶ画面の元データ])"""
    path = os.path.join(state_dir, "rss_e-lineup.json")
    state = None
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            state = json.load(f)
    try:
        body, _ = fc_shop.shop_get(ELINE["atom"])
        items, new_state, found = update(state, body)
        common.HEALTH.ok(ELINE["title"])
    except Exception as e:
        if state is None:
            raise
        common.HEALTH.fail(ELINE["title"], e)
        print(f"warn: e-lineup: {e}（前回の状態で書く）", file=sys.stderr)
        items, new_state, found = state["items"], None, 0
    url = f"{feed_base}/e-lineup/news/all.xml"
    write(os.path.join(out, "e-lineup/news/all.xml"), rss_xml(
        f"{ELINE['title']} ― お知らせ", f"{ELINE['label']}のお知らせ（題名とリンクだけ）・非公式", ELINE["list"], url, newest(items)))
    feeds = [{"site": "e-lineup", "kind": "news", "name": "お知らせ", "url": url}]
    source = selectable.make_source(
        out, "e-lineup", ELINE["label"], "news", "お知らせ（タイトルだけ）", items, [], [],
        note="e-LineUP! の公式のAtomから溜めた記事の、タイトルだけを返します（本文・画像は返しません）。人・グループ・カテゴリは付いていないので、言葉（含む・含まない）で絞ります。")
    source["general"] = False   # 「全体のもの」の項目は出さない
    if new_state is not None:
        save_state(path, new_state)
    print(f"e-lineup news: 記事{len(items)} 新規{found}{'（初回）' if state is None else ''}")
    return feeds, [source]
