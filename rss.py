"""公式のJSONから RSS（と一覧ページ・OPML）を作る

  python rss.py --out public [--state-dir state] [--feed-base https://hello-rss.karin-archive.com]

お知らせ（news）
  記事ID・公開日・リンクが最初からJSONに入っているので、前回の状態は持たない
  （毎回JSONだけから作り直しても、記事ID(guid)が同じなのでリーダー側で重複しない）。
  更新は追わない。載った日に1回配信して終わり。

MEDIA（media）
  スケジュールの TV / RADIO / MAGAZINE / WEB で、前回なかった予定を配信する（テレビ・ラジオはだいたい1週間前に載る）。
  毎週の番組は出さない。放送日を過ぎてから載った予定は出さない（WEB・雑誌は「掲載済」を付けて出す）。
  ラジオには radiko のリンク（番組のページと、その回のタイムフリー）を付ける（radiko.py）。
  状態ファイル state/rss_media_{site}.json に「見た予定」と「配信した記事」を持つ。
  初回は今日から1週間分の予定を入れて始める。

今日の予定（today）
  その日の予定を、毎週の番組も含めて全部、時刻順に1記事にまとめる（1日1記事、記事の時刻は朝5時）。
  同じ番組・同じ時刻で局だけ違うものは1行にまとめる。直近7日分をJSONから毎回作り直す（状態は持たない）。

ファンクラブニュース（fc）
  Hello! Project オフィシャルファンクラブ（upfc.jp/helloproject）のニュース。HTMLを読む（JSONは無い）。
  「すべて」の一覧（1ページ15件）を見て、新しく載った記事を状態ファイル state/rss_fc.json に足す。
  更新を見分ける印（Last-Modified など）が無いので、動かすたびに1ページ目を見る。記事の時刻はお知らせと同じ決め方。
  グループ別は、グループのページの一覧（news_list.php?gid=…の1ページ目）に載っているかどうかで決める（記事にはグループの印が無い）。
  フィード: 全体、ニュース（公式のタブには無い分類）、イベント、コンサート、グッズ、配信、その他、グループ別8本。

ハロショ（helloshop）
  公式の WordPress の RSS（/feed）から、記事の題名・リンク・公開時刻・カテゴリを state/rss_helloshop.json に溜める（本文・画像は持たない）。
  静的なフィードは作らず、選んで作る RSS（/custom/）の元データだけを書く。更新は時計（Cloudflare）が /feed の Last-Modified を見て知らせる。

e-LineUP!（e-lineup）
  公式の Shopify の Atom（/blogs/news.atom）から、記事の題名・URL・公開日時を state/rss_e-lineup.json に溜める（eline.py）。本文・担当者名は持たない。タグは、公式の記事に付いていない（付いたら考える）。

ハロショ WebStore（webstore）
  公式にRSSが無いので、お知らせの一覧（/news/list。全件が1ページ）を読んで、記事の題名・日付を state/rss_webstore.json に溜める（webstore.py）。
  リンクは一覧のページに、記事ごとの「#hr-…」を付ける（一覧の並び順の番号「#newsId-N」は、新しいお知らせでずれるので使わない）。

フィード（out 配下）:
  hp/news/{グループslug}.xml, hp/news/all.xml     … ハロプロのお知らせ（グループ別）
  hp/media/{グループslug}.xml, hp/media/all.xml   … ハロプロの MEDIA（グループ別）
  fc/{all,news,event,concert,goods,stream,other}.xml, fc/group/{グループ}.xml … ファンクラブニュース
  hp/today.xml                                    … ハロプロの今日の予定（全体で1本、1日1記事）
  jproom/news/all.xml, jproom/media/all.xml, jproom/today.xml … JPROOM（所属が個人なので全員まとめて1本）
  upfront/news/all.xml, upfront/media/all.xml, upfront/today.xml … アップフロント（同じ作り）
  webstore/news/all.xml                           … ハロショ WebStore のお知らせ
  e-lineup/news/all.xml                           … e-LineUP! のお知らせ
  mline/…                                         … M-line club のファンクラブ
  index.html, about/index.html, all.opml          … 一覧ページ・このサイトについて・まとめて登録するファイル
  favicon.ico, icon-*.png, apple-touch-icon.png, og.png … ファビコンと、共有したときの画像（static/ からコピー。sitemeta.py が <head> に入れる）

選んで作る RSS の元データ（out 配下）:
  data/{site}-{kind}.json, data/options.json, custom/index.html … Worker（watcher/src/custom.js）が読む（selectable.py）
  data/watch.json                                  … 作り直しで使った公式のJSONの ETag。Worker が、変わったときだけ rss.yml を呼ぶのに使う

自動で入った分（state/tver_episodes.json）は、期限（放送日から3日）の内の記事の後ろに足す（load_manual）。
毎週の番組の行き先（manual/programs.json・manual/sources.json）は、毎週の番組の行に、放送の前から付ける（standing_links）。
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sys
import time
from xml.sax.saxutils import escape, quoteattr

import hpwatch
import radiko
import health
import roster as roster_mod
import selectable
import sitemeta
import common
from common import JST, NEWS_LATE_DAYS, newest, rss_xml, save_state, write
from fc_shop import FC_SITES, build_fc, build_shop, ameblo_source, youtube_source
from webstore import build as build_webstore
from eline import build as build_eline
from pages import opml, today_page, now_page, about_page, index_html, headers_file
from siteconf import SITES, KINDS, md, TODAY_PAGES, NOW_TV, NOW_RADIO, NOW_DAYS, RADIO_SCAN, RADIO_CHECK, NOW_GROUPS, PAGE_BACK, PAGE_AHEAD, today_page_url
from links import strip_generation, _fixed, radiko_links, split_station, norm_name, program_key, has_radiko_page, load_radio_fixes, radio_mismatch_notice, radio_extra_scan, withdraw_candidates, radio_withdraw_notice, fix_key, load_programs, load_sources, standing_links, radiko_link_list, skip_marks, _skipped, _extras

CAT_LABELS = {"NEWS": "お知らせ", "EVENT": "イベント", "TV": "テレビ", "RADIO": "ラジオ", "MAGAZINE": "雑誌", "WEB": "WEB"}


MEDIA_CATS = ("TV", "RADIO", "MAGAZINE", "WEB")
MEDIA_KEEP = 300  # 状態ファイルに残す配信済みの記事数
SERIES_RUN = 3     # 同じ局の同じ番組が、連続する週に、この日数（別の日）以上あれば、毎週の番組とみなす（MEDIA の新着に入れない）
SERIES_GAP = 8     # 前の放送との間が、この日数以内なら、続いているとみなす
SEEN_DAYS = 60    # 「見た予定」は放送日からこの日数で忘れる
LATE_DAYS = 30    # 放送日を過ぎて載った WEB・雑誌を「掲載済」で出す範囲
SEED_DAYS = 7     # 初回に入れる先の日数
TODAY_DAYS = 7    # 「今日の予定」に残す日数
TODAY_HOUR = 5    # 「今日の予定」の記事の時刻（radiko の1日の始まりに合わせる）


def abs_link(base, link):
    if not link:
        return ""
    return base + link if link.startswith("/") else link


# ---------- お知らせ ----------

def fetch_news(base, version, years):
    items = []
    for y in years:
        try:
            items += json.loads(hpwatch.get(f"{base}/json/{version}/{y}_news_list.json"))["items"]
        except Exception as e:  # 年が変わった直後などで前年・今年のどちらかが無いことがある
            print(f"warn: {y}_news_list.json: {e}", file=sys.stderr)
    return items


def news_item(site, base, x, pm):
    """タイトルは「2026.11.16 [NEWS] 題名」（公式サイトの並びと日付の書き方）。種類は [NEWS] か [EVENT] だけ。公式の UPDATE / NEW の印は後から付いたり外れたりするので、
    タイトルには入れずカテゴリ欄にだけ残す"""
    title = hpwatch.text_of(x.get("title")).strip()
    cat = x.get("category") or "NEWS"
    # リンク欄があればそれ。無ければ /news/{id}/（NEWS の記事にだけ存在する）
    link = abs_link(base, (x.get("link") or {}).get("link")) or f"{base}/news/{x['id']}/"
    who = selectable.who_of(x.get("artistsSearch"), pm)
    return {
        "guid": f"{site}-news-{x['id']}",
        "sort": x["id"],
        "title": f"{ymd(x['date'])} [{cat}] {title}",
        "link": link,
        # JSONには日付しか無い。0時ちょうどだと、リーダーによっては前日の23:59と表示されるので、正午にしておく
        "date": dt.datetime.fromisoformat(x["date"]).replace(hour=12, tzinfo=JST),
        "html": news_html(x, cat, link),
        "categories": [cat] + ([x["flag"]] if x.get("flag") else []) + list(x.get("tags") or []),
        "groups": [str(i) for i in x.get("artistsSearch") or []],
        "who": who,  # 選択式フィード用
        "cats": [cat],
        "name": title,  # 言葉で探すときに見る、飾りの無い題名
        "general": selectable.is_general(who, x.get("tags")),  # 特定の人・グループに紐づかない全体のもの
    }


def news_html(x, cat, link):
    """本文はタイトルの繰り返しにしない。グループ・種類・日付の1行と、公式へのリンク"""
    kind = {"NEWS": "お知らせ", "EVENT": "イベント"}.get(cat, cat)
    line = " ・ ".join(p for p in ["・".join(x.get("tags") or []), kind, ymd(x["date"])] if p)
    return f"<p>{escape(line)}</p><p><a href={quoteattr(link)}>公式サイトで読む</a></p>"


def stamp_news(items, state_path, now):
    """記事の時刻（pubDate）を決める。お知らせのJSONには日付しか無いので、こちらが初めて見た時刻を使う。
    - 初回（状態ファイルなし）: 今ある分は公式の日付の正午のまま
    - 状態に無い新しい記事: 今の時刻。ただし公式の日付が NEWS_LATE_DAYS より前なら公式の日付（正午）のまま
    - 一度決めた時刻は変えない（同じ記事の pubDate が動くと、リーダーで並びが乱れる）"""
    state = None
    if os.path.exists(state_path):
        with open(state_path, encoding="utf-8") as f:
            state = json.load(f)
    first = state is None
    seen = dict((state or {}).get("seen") or {})
    recent = now.date() - dt.timedelta(days=NEWS_LATE_DAYS)
    found = 0  # 今回はじめて見つけた記事（初回は数えない）
    for i in items:
        t = seen.get(i["guid"])
        if t:
            i["date"] = dt.datetime.fromisoformat(t)
            continue
        if not first:
            found += 1
        if not first and i["date"].date() >= recent:
            i["date"] = now
        seen[i["guid"]] = i["date"].isoformat()
    cutoff = (now - dt.timedelta(days=730)).isoformat()  # 2年より古い記事は忘れる（時刻はすべて JST なので文字列で比べられる）
    seen = {k: v for k, v in seen.items() if v >= cutoff}
    return items, {"seen": seen}, found


# ---------- MEDIA ----------

def _is_weekly(x, regulars):
    """毎週・毎月などの番組か（公式の regular の印・定期の書き方）"""
    kind, _ = hpwatch.ical_id(x)
    label = (x.get("schedule") or {}).get("label") or ""
    return kind == "regular" or hpwatch.regular_key(x) in regulars or bool(re.search(hpwatch.RECURRING, label))


def _regulars(profiles):
    return {hpwatch.regular_key(r) for p in profiles.values() for r in p.get("regular") or []}


def media_candidates(schedules, profiles):
    """MEDIA の単発の予定（毎週の番組を除く）"""
    regulars = _regulars(profiles)
    return [x for x in schedules if x.get("category") in MEDIA_CATS and x.get("date") and not _is_weekly(x, regulars)]


def series_key(cat, title):
    """番組のキー（種類＋番組名。局は区別しない）。毎週の番組が、初めて載ったかを見るのに使う"""
    return f"{cat}|{norm_name(split_station(cat, title)[1])}"


def series_ids(cands, run=SERIES_RUN, gap=SERIES_GAP):
    """公式が「毎週」の印を付けず、1回ごとの単発として登録している、連続する週の番組（遅れ局が、毎週1回ずつ出るものなど）の予定の id の集合。
    **局は区別する**（同じ局の同じ番組が、前の放送との間 gap 日以内で、run 日以上続く）。テレビ・ラジオだけ（WEB・雑誌は、1件ずつが別の記事）"""
    groups = {}
    for x in cands:
        cat = x.get("category")
        if cat not in ("TV", "RADIO"):
            continue
        station, prog = split_station(cat, hpwatch.text_of(x.get("title")).strip())
        groups.setdefault((cat, norm_name(prog), norm_name(station or "")), []).append(x)
    out = set()

    def close(chain):
        if len({x["date"] for x in chain}) >= run:
            out.update(id(x) for x in chain)

    for xs in groups.values():
        xs.sort(key=lambda x: x["date"])
        chain = [xs[0]]
        for x in xs[1:]:
            if (dt.date.fromisoformat(x["date"]) - dt.date.fromisoformat(chain[-1]["date"])).days <= gap:
                chain.append(x)
            else:
                close(chain)
                chain = [x]
        close(chain)
    return out


def weekly_candidates(schedules, profiles):
    """毎週・毎月などの番組の、1回分ずつ（MEDIA のフィードには出さない分）"""
    regulars = _regulars(profiles)
    return [x for x in schedules if x.get("category") in MEDIA_CATS and x.get("date") and _is_weekly(x, regulars)]


def media_keys(x):
    """同じ予定かどうかを見るキー。中身のハッシュと、あれば公式のID（s{id}）。
    放送日を過ぎると公式のIDが外れ、タイトルが直るとハッシュが変わるので、どちらかが合えば同じ予定とみなす"""
    s = x.get("schedule") or {}
    raw = json.dumps([x.get("date"), s.get("start"), x.get("category"),
                      hpwatch.text_of(x.get("title")).strip(), hpwatch.link_of(x)], ensure_ascii=False)
    keys = ["h" + hashlib.sha1(raw.encode()).hexdigest()[:16]]
    kind, iid = hpwatch.ical_id(x)
    if kind == "schedule":
        keys.append(f"s{iid}")
    return keys


def ymd(date):
    """公式サイトの日付の書き方（2026.11.6）"""
    d = dt.date.fromisoformat(date)
    return f"{d.year}.{d.month}.{d.day}"


def perf_of(x):
    """出演は公式のタグに従う（HELLO! PROJECT ／ BEYOOOOONDS ／ BEYOOOOONDS：平井美葉 など）"""
    return list(x.get("tags") or [])


def media_who(x, pm):
    """グループ（artistsSearch）と、出るメンバー（membersSearch）のキー"""
    return selectable.who_of(list(x.get("artistsSearch") or []) + list(x.get("membersSearch") or []), pm)


def media_item(site, base, x, rk, now, late, pm, programs=None, sources=(), series_start=False):
    s = x.get("schedule") or {}
    cat = x["category"]
    title = hpwatch.text_of(x.get("title")).strip()
    start = s.get("start") or ""
    tags = (["FC限定"] if x.get("isFc") else []) + ([x["status"]] if x.get("status") else []) + (["掲載済"] if late else []) + (["毎週の番組"] if series_start else [])
    head = " ".join(p for p in [f"[{cat}]", md(x["date"]), start, title] if p)
    head += "".join(f" [{t}]" for t in tags)

    link = abs_link(base, hpwatch.link_of(x))
    paras = []
    perf = perf_of(x)
    if series_start:   # 毎週の番組が、初めて載った回（以降の放送は、フィードに入れない）
        paras.append("毎週の番組が、新しく載りました。これからの放送は、フィードには入れません（今日の予定のページで見られます）。")
    if perf:
        paras.append(f"出演: {'、'.join(perf)}")
    note = hpwatch.text_of(x.get("note")).strip()
    if note:
        paras.append(note)
    links = [("番組ページ", link)] if link else []
    if cat == "RADIO" and start and not x.get("status"):
        rl, notes = radiko_links(x, title, start, rk, skip_page=has_radiko_page(cat, split_station(cat, title)[1], programs))
        links += rl
        paras += notes
    if programs is not None:   # 番組のリンク（TVer の番組ページ・Spotify・YouTube のチャンネルなど）。分かっている番組だけ、最初に出すときに付ける
        station, prog = split_station(cat, title)
        have = {u for _, u in links}
        links += [(n, u) for n, u in standing_links(cat, prog, [x], rk, programs, sources) if u not in have]
    gcal = (x.get("calendar") or {}).get("google")
    if gcal and not late:
        links.append(("Googleカレンダーに追加", gcal))

    html = "".join(f"<p>{escape(p).replace(chr(10), '<br>')}</p>" for p in paras)
    if links:
        html += "<ul>" + "".join(f"<li><a href={quoteattr(u)}>{escape(t)}</a></li>" for t, u in links) + "</ul>"
    return {
        "guid": f"{site}-media-{media_keys(x)[0]}",
        "sort": f"{x['date']} {start}",
        "title": head,
        "link": link or f"{base}/schedule/",
        "date": now.isoformat(),
        "html": html,
        "categories": [cat] + tags + perf,
        "groups": [str(i) for i in x.get("artistsSearch") or []],
        "who": media_who(x, pm),  # 選択式フィード用
        "cats": [cat],
        "name": title,
        "general": selectable.is_general(media_who(x, pm), x.get("tags")),
    }


def update_media(site, base, schedules, profiles, state_path, now, rk, programs=None, sources=()):
    """新しく載った MEDIA の予定を状態ファイルの記事に足す。戻り値: (記事, 新しい状態)"""
    state = None
    if os.path.exists(state_path):
        with open(state_path, encoding="utf-8") as f:
            state = json.load(f)
    first = state is None
    seen = dict((state or {}).get("seen") or {})
    items = list((state or {}).get("items") or [])
    pm = selectable.people_map(profiles)

    # 選択式フィード用の「人・グループ」「カテゴリ」を持たない、これまでの記事に付ける（公式のJSONに残っているものだけ。
    # 無いものは、グループだけ付ける）
    who_by_guid = {f"{site}-media-{media_keys(x)[0]}": media_who(x, pm) for x in media_candidates(schedules, profiles)}
    for i in items:
        if "who" not in i:
            i["who"] = who_by_guid.get(i["guid"]) or selectable.who_of(i.get("groups"), pm)
        if "cats" not in i:
            i["cats"] = i["categories"][:1]
        if "general" not in i:
            i["general"] = selectable.is_general(i["who"], i.get("categories"))
        if "name" not in i:
            i["name"] = selectable.plain_title(i["title"])

    today = now.date()
    seed_end = (today + dt.timedelta(days=SEED_DAYS)).isoformat()
    late_from = (today - dt.timedelta(days=LATE_DAYS)).isoformat()
    today = today.isoformat()

    new = []
    cands = media_candidates(schedules, profiles)
    series = series_ids(cands)   # 連続する週の番組。新着に入れない（「見た」ことにはする。あとで判定が変わっても、急に新着に出ない）

    # 毎週の番組（公式の印のあるもの＋連続する週の番組）。キー（種類＋番組名）ごとの、いま見えている予定
    groups = {}
    weekly_xs = [c for c in cands if id(c) in series] + weekly_candidates(schedules, profiles)
    for x in weekly_xs:
        groups.setdefault(series_key(x["category"], hpwatch.text_of(x.get("title")).strip()), []).append(x)
    known_series = {}
    for k, v in ((state or {}).get("series") or {}).items():   # 昔の記録の、モーニング娘。の年（'26 など）が入ったキーも、年を外したキーにそろえる（早い日付を残す）
        cat, _, name = k.partition("|")
        nk = f"{cat}|{strip_generation(name)}"
        known_series[nk] = min(v, known_series.get(nk, v))
    if "series" not in (state or {}):
        known_series = {k: today for k in groups}   # このしくみの最初の回: いま見えている番組は、すべて「始まっている」ことにする（開始の記事は出さない）

    # すでに出した記事のうち、連続する週の番組の、2件目以降を外す（いちばん早い1件＝開始だけ残す。出す前の記事が、あとから連続する週と分かることもある）。
    # 外すのは、記事を持つフィードの一覧からだけ。リーダーが持っている記事は、そのまま
    flagged = {f"{site}-media-{k}" for x in weekly_xs for k in media_keys(x)}
    by_prog = {}
    for i in items:
        if i["guid"] in flagged:
            by_prog.setdefault(series_key(i["cats"][0], i["name"]), []).append(i)
    started = {series_key(i["cats"][0], i["name"]) for i in items if i["guid"] not in flagged}   # 連続する週と判定されていない記事が、すでにある番組（開始は、出ている）
    drop = set()
    for key, its in by_prog.items():
        its.sort(key=lambda i: i["sort"])
        drop.update(id(i) for i in (its if key in started else its[1:]))
    items = [i for i in items if id(i) not in drop]
    for x in sorted(cands, key=lambda x: (x["date"], (x.get("schedule") or {}).get("start") or "")):
        keys = media_keys(x)
        known = any(k in seen for k in keys)
        for k in keys:  # 公式のIDとハッシュの組を覚え直す（片方が変わっても追える）
            seen[k] = x["date"]
        if known or id(x) in series:
            continue
        late = x["date"] < today
        if first:
            if not (today <= x["date"] <= seed_end):
                continue
        elif late and not (x["category"] in ("WEB", "MAGAZINE") and x["date"] >= late_from):
            continue  # 放送日を過ぎてから載ったテレビ・ラジオは出さない
        new.append(media_item(site, base, x, rk, now, late, pm, programs, sources))

    # 毎週の番組が、初めて載ったときは、いちばん早い1件を、「開始」として出す（今日以降の放送のときだけ。もう始まっている番組は、出さない）
    for key, xs in sorted(groups.items()):
        if key in known_series:
            continue
        known_series[key] = today
        x0 = min(xs, key=lambda x: (x["date"], (x.get("schedule") or {}).get("start") or ""))
        if x0["date"] < today:
            continue
        for k in media_keys(x0):
            seen[k] = x0["date"]
        new.append(media_item(site, base, x0, rk, now, False, pm, programs, sources, series_start=True))
    known_series = {k: d for k, d in known_series.items() if d >= (now.date() - dt.timedelta(days=400)).isoformat()}

    cutoff = (now.date() - dt.timedelta(days=SEEN_DAYS)).isoformat()
    seen = {k: d for k, d in seen.items() if d >= cutoff}
    have = {i["guid"] for i in items}
    items = [i for i in new if i["guid"] not in have] + items
    items.sort(key=lambda i: (i["date"], i["sort"]), reverse=True)
    items = items[:MEDIA_KEEP]
    print(f"{site} media: 候補{len(cands)} 連続する週の番組{len(series)} 新規{len(new)}{'（初回）' if first else ''}")
    return items, {"seen": seen, "items": items, "series": known_series}, (0 if first else len(new))


# ---------- 今日の予定 ----------


def time_key(start):
    if not start:
        return -1  # 時刻なし（雑誌・発売日・誕生日など）は先頭
    h, m = map(int, start.split(":"))
    return h * 60 + m


def today_rows(xs):
    """その日の予定を行にする。同じ番組・同じ時刻・同じ出演者で局だけ違うものは1行にまとめる"""
    rows = {}
    for x in xs:
        s = x.get("schedule") or {}
        cat = x.get("category") or ""
        title = hpwatch.text_of(x.get("title")).strip()
        station, prog = split_station(cat, title)
        start = s.get("start") or ""
        who = "、".join(perf_of(x))
        key = (start, cat, prog, who, x.get("status") or "", bool(x.get("isFc")))
        r = rows.setdefault(key, {"start": start, "cat": cat, "prog": prog, "who": who, "status": x.get("status"),
                                  "fc": bool(x.get("isFc")), "stations": [], "items": []})
        if station and station not in r["stations"]:
            r["stations"].append(station)
        r["items"].append(x)
    return sorted(rows.values(), key=lambda r: (time_key(r["start"]), r["cat"], r["prog"]))


def today_row_html(r, base, rk, site="", ctx=None, timefree=True, gate=False):
    x = r["items"][0]
    link = abs_link(base, hpwatch.link_of(x))
    prog = r["prog"]
    if r["stations"] and ("「" in prog or "」" in prog):  # 「番組」内「コーナー」は、かぎかっこごと出す
        prog = f"「{prog}」"
    name = f"<a href={quoteattr(link)}>{escape(prog)}</a>" if link else escape(prog)
    head = f"<b>{escape(r['start'] or '—')}</b> [{escape(r['cat'])}] {name}"
    if r["stations"]:
        head += f"（{escape(' / '.join(r['stations']))}）"
    tags = (["FC限定"] if r["fc"] else []) + ([r["status"]] if r["status"] else [])
    head += "".join(f" [{escape(t)}]" for t in tags)
    lines = [head]
    if r["who"]:
        lines.append(f"出演: {escape(r['who'])}")
    for m in skip_marks(r["items"], rk) if r["cat"] == "RADIO" else []:   # 手で訂正した、お休み
        lines.append(f'<span class="fix">{escape(m)}</span>')
    if r["cat"] == "RADIO" and r["start"] and not r["status"]:   # まだ放送していない日（timefree=False）は、番組のページだけ
        ready = {}
        rl = [f"<a href={quoteattr(u)}" + (f" data-from={quoteattr(ready[u])}" if gate and u in ready else "") + f">{escape(n)}</a>"
              for n, u in radiko_link_list(r["items"], rk, timefree=timefree, ready=ready, skip_page=has_radiko_page(r["cat"], r["prog"], (ctx or {}).get("programs")))]
        if rl:
            # gate（今日の予定のページ）: タイムフリーは、確実に聴ける時刻（data-from）まで、ブラウザが隠す（JS が無ければ、そのまま出る）
            lines.append(('<span class="rk">' + " ".join(rl) + "</span>") if gate else " ".join(rl))
    ctx = ctx or {}
    # 番組のリンク（TVer の番組・Spotify・YouTube のチャンネルなど。分かっている番組だけ）。毎週の番組も、単発も、すべての行に出す
    if ctx.get("programs") is not None:
        sl = [f"<a href={quoteattr(u)}>{escape(n)}</a>" for n, u in standing_links(r["cat"], r["prog"], r["items"], rk, ctx["programs"], ctx.get("sources") or ())]
        if sl:
            lines.append(" ".join(sl))
    # 自動で入った分（TVer の回ごとのリンク）。同じ行にまとめた局の分も、まとめて出す
    manual = ctx.get("manual")
    for it in r["items"] if manual else []:
        e = manual.get(f"{site}-media-{media_keys(it)[0]}")
        if e:
            ls = manual_links(e)
            if ls:
                lines.append(" ".join(f"<a href={quoteattr(u)}>{escape(lab)}</a>" for lab, u in ls))
    return "<li>" + "<br>".join(lines) + "</li>"


def today_days(site, base, schedules, now, rk, ctx=None, back=PAGE_BACK, ahead=PAGE_AHEAD):
    """今日の予定のページの、日ごとの中身（今日の back 日前から ahead 日先まで。古い順）。予定が無い日は入れない。
    これからの日（今日より先）は、まだ放送していないので、radiko のタイムフリーは出さない（番組のリンクだけ）"""
    by_date = {}
    for x in schedules:
        if x.get("date"):
            by_date.setdefault(x["date"], []).append(x)
    out = []
    today = now.date()
    for i in range(-back, ahead + 1):
        day = today + dt.timedelta(days=i)
        d = day.isoformat()
        rows = today_rows(by_date.get(d) or [])
        if not rows:
            continue
        out.append({"date": d, "offset": i, "title": f"{md(d)}の予定（{len(rows)}件）",
                    "html": "<ul>" + "".join(today_row_html(r, base, rk, site, ctx, timefree=i <= 0, gate=True) for r in rows) + "</ul>"})
    return out


def today_items(site, base, schedules, now, rk, ctx=None, state_path=None):
    """直近 TODAY_DAYS 日の「今日の予定」。**最初に作ったあとは、編集しない**（state_path に、その日の記事を保存して、そのまま返す）。
    今日の分は、TODAY_HOUR 時に（その時刻の最初の作り直しで）作る。過去の分で、まだ保存が無いものは、今ある JSON から作って保存する。
    回ごとのリンク（TVer・手で入れた分）は、フィードに入れない（今日の予定のページだけ）。リーダーは最初の記事を持ち続けるので、
    最新の内容は、記事の先頭のリンクから、ページで見る"""
    by_date = {}
    for x in schedules:
        if x.get("date"):
            by_date.setdefault(x["date"], []).append(x)
    frozen = {}
    if state_path and os.path.exists(state_path):
        with open(state_path, encoding="utf-8") as f:
            frozen = (json.load(f) or {}).get("items") or {}
    feed_ctx = {**(ctx or {}), "manual": None}   # フィードには、回ごとのリンクを入れない
    out = []
    for i in range(TODAY_DAYS):
        day = now.date() - dt.timedelta(days=i)
        d = day.isoformat()
        guid = f"{site}-today-{d}"
        if guid in frozen:
            out.append(frozen[guid])
            continue
        if i == 0 and now.hour < TODAY_HOUR:
            continue   # 今日の記事は、TODAY_HOUR 時になってから作る
        rows = today_rows(by_date.get(d) or [])
        if not rows:
            continue
        html = (f"<p><a href={quoteattr(today_page_url(site, d))}>最新の内容を見る</a>（リーダーの記事は、あとから付くリンクが、反映されないことがあります）</p>"
                "<ul>" + "".join(today_row_html(r, base, rk, site, feed_ctx) for r in rows) + "</ul>"
                "<p>ラジオの radiko のリンクは、番組のページ（最新回・過去の放送回の一覧）と、その局のその回のタイムフリー（放送後1週間。放送が終わって、しばらくたつまでは、まだ聴けないことがあります）です。放送回があるかは、番組のページで、ご確認ください。</p>")
        cats = sorted({r["cat"] for r in rows if r["cat"]})
        frozen[guid] = {
            "guid": guid,
            "sort": d,
            "title": f"{md(d)}の予定（{len(rows)}件）",
            "link": f"{base}/schedule/",
            "date": dt.datetime.combine(day, dt.time(TODAY_HOUR), JST).isoformat(),
            "html": html,
            "categories": cats,
            "groups": [],
        }
        out.append(frozen[guid])
    if state_path:
        keep = {f"{site}-today-{(now.date() - dt.timedelta(days=i)).isoformat()}" for i in range(TODAY_DAYS)}
        save_state(state_path, {"items": {g: v for g, v in frozen.items() if g in keep}})
    return out


# ---------- 書き出し ----------

def emit_feeds(site, cfg, kind, items, profiles, out, feed_base, site_link):
    """全体1本と（ハロプロは）グループ別を書き出し、一覧用の情報を返す"""
    feeds = []

    def emit(slug, name, subset):
        path = f"{site}/{kind}/{slug}.xml"
        url = f"{feed_base}/{path}"
        write(os.path.join(out, path), rss_xml(
            f"{cfg['label']} {KINDS[kind]} ― {name}", f"{cfg['base']} の{KINDS[kind]}（{name}）・非公式",
            site_link, url, newest(subset)))
        feeds.append({"site": site, "kind": kind, "name": name, "url": url})

    emit("all", "全体" if cfg["by_group"] else "全員", items)
    if cfg["by_group"]:
        for pid, p in sorted(profiles.items(), key=lambda kv: int(kv[0])):
            if p.get("type") == "group" and p.get("slug"):
                emit(p["slug"], p.get("nameJa") or p["slug"], [i for i in items if pid in i["groups"]])
    return feeds


# ---------- 自動で入った分（state/tver_episodes.json。tver.py が入れる。放送日から3日を過ぎたら出さない） ----------
AUTO_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "state", "tver_episodes.json")  # tver.py が自動で入れた分


def _load_entries(path, today):
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        entries = (json.load(f) or {}).get("items") or []
    return {e["guid"]: e for e in entries if e.get("guid") and str(e.get("until") or "") >= today}


def load_manual(now):
    """まだ期限の内の、自動で入った分（tver.py の、回ごとの TVer のリンク）。戻り値: 記事のguid → 入れた内容"""
    return _load_entries(AUTO_PATH, now.date().isoformat())


def manual_links(e):
    """入れたリンク（名前, URL）。https のものだけ。前の形（tver だけ）の分は「TVer」として先頭に"""
    links = [(str(l.get("label") or "")[:20], str(l.get("url") or "")) for l in e.get("links") or []]
    if e.get("tver"):
        links.insert(0, ("TVer", str(e["tver"])))
    return [(lab or "リンク", u) for lab, u in links if u.startswith("https://")]


PROGRAM_LIST = {}   # 番組のキー → {"key", "cat", "name"}（手で入れるページが、番組のリンクを入れる番組の一覧。data/programs.json になる。build_site が足す）
PROGRAM_BACK = 14   # 今日から何日前の予定まで
PROGRAM_AHEAD = 10  # 今日から何日先の予定まで


def collect_programs(schedules, now):
    """今日の前後の、テレビ・ラジオの予定（毎週も単発も）の番組を、PROGRAM_LIST に足す"""
    today = now.date()
    lo, hi = today - dt.timedelta(days=PROGRAM_BACK), today + dt.timedelta(days=PROGRAM_AHEAD)
    for x in schedules:
        cat = x.get("category")
        if cat not in ("TV", "RADIO") or not x.get("date"):
            continue
        if not (lo <= dt.date.fromisoformat(x["date"]) <= hi):
            continue
        _station, prog = split_station(cat, hpwatch.text_of(x.get("title")).strip())
        if prog:
            PROGRAM_LIST.setdefault(program_key(cat, prog), {"key": program_key(cat, prog), "cat": cat, "name": prog})


def collect_radio_scan(schedules, now, rk):
    """ほかの局も放送していないかを探す番組（今日の前後のラジオ）と、公式が、その番組の局としている局を、RADIO_SCAN に足す"""
    today = now.date()
    lo, hi = today - dt.timedelta(days=PROGRAM_BACK), today + dt.timedelta(days=PROGRAM_AHEAD)
    for x in schedules:
        if x.get("category") != "RADIO" or not x.get("date") or not (lo <= dt.date.fromisoformat(x["date"]) <= hi):
            continue
        title = hpwatch.text_of(x.get("title")).strip()
        station, prog = split_station("RADIO", title)
        if not prog or x.get("status"):
            continue
        chk = RADIO_CHECK.setdefault(prog, {})
        ids = rk.station_ids(title)
        if not ids:   # 局が引けない（JFN などのネットワーク名・コミュニティ FM）
            e = chk.setdefault("", {"name": station or "（局なし）", "airings": {}})
            e["airings"][x["date"]] = (x.get("schedule") or {}).get("start") or ""
        for sid in ids:
            chk.setdefault(sid, {"name": rk.name(sid), "airings": {}})["airings"][x["date"]] = (x.get("schedule") or {}).get("start") or ""
        sids = RADIO_SCAN.setdefault(prog, set())
        for sid in rk.station_ids(title):
            sids.add(sid)
            sids.update(_fixed(rk, sid, prog) or [])
        sids.update(e[0] for e in _extras(rk, prog))   # 手で足した局も、公式と同じに、知っている局とする（また知らせない）


CHECK_BACK = 3   # 確認用データに入れる、今日から何日前の放送から


def radio_check_data(rk, state_dir, now, withdraw=()):
    """ダッシュボードの「ラジオの訂正」が読む、確認用データ（data/radio_check.json）。番組ごとに、
    公式の局・放送日・開始と、いまの radiko の番組表での状態（ok＝合う／mismatch＝合わない／unchecked＝番組表の外／replaced・skipped＝訂正済み）、
    ほかの局の候補（遅れ局の探し直しの記録。遅れの日数の案つき）。放送の確認用に、radiko のリンクも付ける"""
    today = now.date()
    lo = (today - dt.timedelta(days=CHECK_BACK)).isoformat()
    rec = {}
    path = os.path.join(state_dir, "radiko_extra.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            rec = json.load(f) or {}
    items = []
    for prog, stations in sorted(RADIO_CHECK.items()):
        sts, first = [], None
        for sid, e in sorted(stations.items(), key=lambda kv: kv[1]["name"]):
            airs = []
            for d, start in sorted(e["airings"].items()):
                if d < lo or not start:
                    continue
                first = first or d
                a = {"date": d, "start": start}
                if not sid:
                    a["status"] = "no_station"
                elif _skipped(rk, sid, prog, d) is not None:
                    a["status"] = "skipped"
                elif _fixed(rk, sid, prog) is not None:
                    a["status"] = "replaced"
                else:
                    ft = radiko.ft_of(d, start)
                    p = rk.lookup(sid, ft, prog)
                    if p is None:
                        a["status"], a["radiko"] = "mismatch", ((rk.mismatches.get((prog, sid)) or {}).get("radiko") or (rk._lookup(sid, ft) or {}).get("title") or "")
                    elif p.get("unchecked"):
                        a["status"] = "unchecked"
                    else:
                        a["status"], a["radiko"] = "ok", p.get("title") or ""
                        if p["ft"] != ft:
                            a["actual"] = f"{p['ft'][4:6]}/{p['ft'][6:8]} {p['ft'][8:10]}:{p['ft'][10:12]}"
                    if sid:
                        a["url"] = radiko.timefree_url(sid, ft)
                airs.append(a)
            extra = []   # radiko の番組表にはあるが、公式の予定に無い放送（公式の載せ忘れ・まだ載っていない）。今日の2日先まで
            off = [dt.datetime.strptime(radiko.ft_of(d, st_), "%Y%m%d%H%M%S") for d, st_ in e["airings"].items() if st_]
            hi_d = (today + dt.timedelta(days=2)).strftime("%Y%m%d")
            cnt = {}
            for o in off:
                cnt[(o.weekday(), o.hour * 60 + o.minute)] = cnt.get((o.weekday(), o.hour * 60 + o.minute), 0) + 1
            weekly = [k for k, n in cnt.items() if n >= 2]
            for q in (getattr(rk, "_weekly", {}).get(sid) or []) if sid else []:
                if q["ts_ng"] or not radiko.same_program(prog, q["title"]) or not (lo.replace("-", "") <= q["ft"][:8] <= hi_d):
                    continue
                t = dt.datetime.strptime(q["ft"], "%Y%m%d%H%M%S")
                # 毎週の番組だけ（公式が、同じ曜日・同じ時刻で、2回以上載せているもの。出演する回だけを載せている番組・帯番組は、見ない）。公式の放送の2時間以内は、載っているものとする
                if any(t.weekday() == w and abs(t.hour * 60 + t.minute - m) <= 120 for (w, m) in weekly) and all(abs((t - o).total_seconds()) > 7200 for o in off):
                    extra.append({"date": f"{q['ft'][:4]}-{q['ft'][4:6]}-{q['ft'][6:8]}", "start": f"{q['ft'][8:10]}:{q['ft'][10:12]}", "url": radiko.timefree_url(sid, q["ft"])})
            if airs or extra:
                sts.append({"sid": sid, "name": e["name"], "airings": airs[:5], "extra": extra[:5]})
        if not sts:
            continue
        ref = dt.date.fromisoformat(first) if first else today
        cands = []
        for c in (rec.get(prog) or {}).get("cands") or []:
            wd = "月火水木金土日".find(c["wd"])
            cands.append({**c, "name": rk.name(c["sid"]), "delay": (wd - ref.weekday()) % 7 if wd >= 0 else 0})
        items.append({"program": prog, "key": program_key("RADIO", prog), "stations": sts, "cands": cands, "scanned": (rec.get(prog) or {}).get("scanned") or ""})
    return {"updated": now.isoformat(), "programs": items, "withdraw": [{"fix": c["fix"], "reason": c["reason"]} for c in withdraw]}


def hello_related(x, pm, roster):
    """ハロプロ関係の人（名簿 roster）が出る予定か。出演の人（グループ・メンバー）のうち、1人でも名簿にいれば True。誰も付いていない予定は、False"""
    ids = list(x.get("artistsSearch") or []) + list(x.get("membersSearch") or [])
    return any(selectable.compact_name((pm.get(str(i)) or (None, ""))[1]) in roster for i in ids)


def build_site(site, cfg, out, state_dir, feed_base, now, rk):
    base = cfg["base"]
    stamp = now.replace(minute=0, second=0)  # 記事の時刻（こちらが見つけた時刻）。分・秒は0にそろえる
    version, years = hpwatch.fetch_version(base)
    schedules, artists = hpwatch.fetch_data(base, version, years)
    profiles = artists.get("profilesById") or {}

    raw = fetch_news(base, version, [str(now.year - 1), str(now.year)])
    if not raw:
        raise RuntimeError(f"{site}: お知らせが1件も取れなかった")
    if not schedules:
        raise RuntimeError(f"{site}: スケジュールが1件も取れなかった")
    pm = selectable.people_map(profiles)
    news, news_state, news_found = stamp_news([news_item(site, base, x, pm) for x in raw],
                                  os.path.join(state_dir, f"rss_news_{site}.json"), stamp)

    # アップフロントは、ハロプロ以外の人（歌手・俳優など）も所属しているので、今日の予定・いま見られる・聴けるもの は、ハロプロ関係の人（名簿 hp_people.txt）が出る予定だけにする
    roster = selectable.load_roster(os.path.join(os.path.dirname(os.path.abspath(__file__)), "hp_people.txt")) if site == "upfront" else None
    view = [x for x in schedules if hello_related(x, pm, roster)] if roster else schedules
    programs = load_programs()
    sources = load_sources()
    state_path = os.path.join(state_dir, f"rss_media_{site}.json")
    media, state, media_found = update_media(site, base, schedules, profiles, state_path, stamp, rk, programs, sources)
    manual = load_manual(now)   # 回ごとのリンク（TVer・手で入れた分）は、今日の予定のページだけに出す。フィードは、最初に出したあとは、編集しない
    collect_programs(schedules, now)
    collect_radio_scan(view, now, rk)
    ctx = {"manual": manual, "programs": programs, "sources": sources, "regulars": _regulars(profiles)}

    feeds = emit_feeds(site, cfg, "news", news, profiles, out, feed_base, f"{base}/news/")
    feeds += emit_feeds(site, cfg, "media", media, profiles, out, feed_base, base + cfg.get("schedule_path", "/schedule/"))

    path = f"{site}/today.xml"
    url = f"{feed_base}/{path}"
    name = "全体" if cfg["by_group"] else "全員"
    write(os.path.join(out, path), rss_xml(
        f"{cfg['label']} 今日の予定", f"{base} のスケジュールから、その日の予定を毎朝1本にまとめたもの・非公式",
        base + cfg.get("schedule_path", "/schedule/"), url, newest(today_items(site, base, view, now, rk, ctx, os.path.join(state_dir, f"rss_today_{site}.json")))))
    feeds.append({"site": site, "kind": "today", "name": name, "url": url})
    TODAY_PAGES[site] = today_days(site, base, view, now, rk, ctx)
    collect_now(site, view, profiles, now, rk, manual, programs)

    # 選択式フィードの元データ（人・グループは、プロフィールの順。種別: group・unit はグループ、member・solo は人）
    who_info = list(pm.values())
    # アップフロントは、ハロプロ以外の人（歌手・俳優など）も所属しているので、「人」の選択肢は、ハロプロ関係の人の名簿（hp_people.txt）の人に絞る。
    # 記事のデータは絞らない（名簿に無い人の記事も、全部・言葉の検索には出る）
    keep = (lambda n: selectable.compact_name(n) in roster) if roster else None
    sources = [
        selectable.make_source(out, site, cfg["official"], "news", "お知らせ", news, who_info,
                               [(k, CAT_LABELS[k]) for k in ("NEWS", "EVENT")], who_keep=keep),
        selectable.make_source(out, site, cfg["official"], "schedule", "スケジュール（新しく載った出演）", media, who_info,
                               [(k, CAT_LABELS[k]) for k in MEDIA_CATS], who_all=True, who_keep=keep),
    ]

    if site == "hp":
        sources.append(ameblo_source(profiles, pm))

    try:   # 人・グループ・カテゴリが変わったかの通知（失敗しても、公開は止めない）
        roster_lines = roster_mod.check(site, cfg["official"], base, pm, schedules, raw, state_dir, now.date(), roster)
        roster_mod.notice(site, cfg["official"], roster_lines, os.environ.get("DISCORD_WEBHOOK_URL"))
    except Exception as e:
        print(f"warn: {site}: 人・カテゴリの見張り: {e}", file=sys.stderr)

    # フィードを書けてから状態を保存する
    save_state(state_path, state)
    save_state(os.path.join(state_dir, f"rss_news_{site}.json"), news_state)
    return feeds, {"site": site, "version": version, "news": news_found, "media": media_found}, sources



def _now_groups(site, x, pm):
    """予定に出るグループのキー（公式のタグの、グループ・ユニット）。グループごとの絞り込みに使う。名前は NOW_GROUPS に残す"""
    out = []
    for i in x.get("artistsSearch") or []:
        k, name, typ = pm.get(str(i)) or (None, None, None)
        if k and typ in ("group", "unit") and name.strip():
            NOW_GROUPS.setdefault(site, {})[k] = name
            out.append(k)
    return out


def collect_now(site, schedules, profiles, now, rk, manual, programs):
    """今、見られる・聴けるもの（/now/ のページの元）を、NOW_TV・NOW_RADIO に足す。今日から NOW_DAYS 日前までの、テレビ・ラジオの予定が対象。
    テレビは、自動で入った TVer の回ごとのリンク（manual）。ラジオは、局ごとのタイムフリー（番組表で確かめたもの）と、番組のページ"""
    today = now.date()
    regulars = _regulars(profiles)
    pm = selectable.people_map(profiles)
    for x in schedules:
        cat, d = x.get("category"), x.get("date")
        if cat not in ("TV", "RADIO") or not d:
            continue
        air = dt.date.fromisoformat(d)
        if not (today - dt.timedelta(days=NOW_DAYS) <= air <= today):
            continue
        title = hpwatch.text_of(x.get("title")).strip()
        station, prog = split_station(cat, title)
        if not prog:
            continue
        base = {"site": site, "key": program_key(cat, prog), "name": prog, "weekly": _is_weekly(x, regulars), "air": d, "who": perf_of(x), "groups": _now_groups(site, x, pm)}
        if cat == "TV":
            e = (manual or {}).get(f"{site}-media-{media_keys(x)[0]}") or {}
            for l in e.get("links") or []:
                u = str(l.get("url") or "")
                if u.startswith("https://tver.jp/"):
                    NOW_TV.append({**base, "url": u, "label": str(l.get("label") or "TVer"), "ep": l.get("ep") or {}})
            continue
        start = (x.get("schedule") or {}).get("start") or ""
        if not start or x.get("status"):
            continue
        ft = radiko.ft_of(d, start)
        override = ((programs or {}).get(base["key"]) or {}).get("radiko") if has_radiko_page("RADIO", prog, programs) else ""
        lo_ft = (today - dt.timedelta(days=NOW_DAYS)).strftime("%Y%m%d") + "000000"
        hi_ft = now.strftime("%Y%m%d%H%M%S")

        def add(sid, p, start_text, fix=""):
            air_d = f"{p['ft'][0:4]}-{p['ft'][4:6]}-{p['ft'][6:8]}" if p["ft"] != ft else d   # 番組表の放送日（公式の読み替え・時刻のずれのとき、公式の日付とは違う）
            until = dt.datetime.strptime(p["ft"], "%Y%m%d%H%M%S") + dt.timedelta(days=NOW_DAYS)
            if until < now.replace(tzinfo=None):
                return   # タイムフリーの期限が切れた
            NOW_RADIO.append({**base, "air": air_d, "sid": sid, "station": rk.name(sid), "area": rk.free_area(sid), "start": start_text,
                              "url": radiko.timefree_url(sid, p["ft"]), "from": radiko.ready_at(p, p["ft"]),
                              "until": until.strftime("%Y-%m-%dT%H:%M:%S+09:00"), "page": override or rk.season_url(sid, p) or "", "fix": fix})

        for tsid, delay in _extras(rk, prog):   # 手で足した局（公式の予定に無い、遅れ局など）。公式の放送から delay 日あとの回で、今日までに放送されたもの
            if tsid in rk.station_ids(title):
                continue
            q = rk.near_airing(tsid, prog, ft, delay)
            if q and lo_ft <= q["ft"] <= hi_ft and not any(r["site"] == site and r["sid"] == tsid and r["url"] == radiko.timefree_url(tsid, q["ft"]) for r in NOW_RADIO):
                add(tsid, q, f"{q['ft'][8:10]}:{q['ft'][10:12]}", fix="追加")
        for sid in rk.station_ids(title):
            if _skipped(rk, sid, prog, d) is not None:   # 手で訂正した、お休み
                continue
            to = _fixed(rk, sid, prog)
            if to is not None:   # 公式の読み替え: 公式の局の放送は出さない。正しい局の放送を、その局の番組表から探す
                for tsid in to:
                    for q in rk.airings(tsid, prog, lo_ft, hi_ft):
                        add(tsid, q, f"{q['ft'][8:10]}:{q['ft'][10:12]}")
                continue
            p = rk.lookup(sid, ft, prog)
            if not p or p.get("ts_ng"):
                continue
            add(sid, p, start if p["ft"] == ft else f"{p['ft'][8:10]}:{p['ft'][10:12]}")   # 公式の時刻が番組表とずれていたら、番組表の開始の時刻を出す


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="public")
    ap.add_argument("--state-dir", default="state")
    ap.add_argument("--feed-base", default="https://hello-rss.karin-archive.com")
    args = ap.parse_args()
    feed_base = args.feed_base.rstrip("/")
    sitemeta.SITE_URL = feed_base
    now = dt.datetime.now(JST).replace(microsecond=0)
    common.HEALTH = health.Health(os.path.join(args.state_dir, "source_health.json"))
    rk = radiko.Radiko(os.path.join(args.state_dir, "radiko_seasons.json"), load_radio_fixes())

    feeds, failed, sources = [], [], []
    for site, cfg in SITES.items():
        try:
            f, _rec, src = build_site(site, cfg, args.out, args.state_dir, feed_base, now, rk)
            feeds += f
            sources += src
        except Exception as e:  # 片方のサイトが落ちても、もう片方は出す
            print(f"error: {site}: {e}", file=sys.stderr)
            failed.append(site)
    for fsite in FC_SITES:
        try:
            f, src = build_fc(args.out, args.state_dir, feed_base, now.replace(minute=0, second=0), fsite)
            feeds += f
            sources += src
        except Exception as e:
            print(f"error: {fsite}: {e}", file=sys.stderr)
            failed.append(fsite)
    try:   # ハロショ WebStore（公式にRSSが無い。お知らせの一覧のページから作る）
        f, src = build_webstore(args.out, args.state_dir, feed_base, now.replace(minute=0, second=0))
        feeds += f
        sources += src
    except Exception as e:
        print(f"error: webstore: {e}", file=sys.stderr)
        failed.append("webstore")
    try:   # e-LineUP!（公式の Atom から作る）
        f, src = build_eline(args.out, args.state_dir, feed_base)
        feeds += f
        sources += src
    except Exception as e:
        print(f"error: e-lineup: {e}", file=sys.stderr)
        failed.append("e-lineup")
    for name, build in (("helloshop", lambda: build_shop(args.out, args.state_dir, now)),
                        ("youtube", lambda: [x for x in [youtube_source(args.state_dir)] if x])):
        try:
            sources += build()
        except Exception as e:
            print(f"error: {name}: {e}", file=sys.stderr)
            failed.append(name)
    if not feeds:
        sys.exit(1)

    # ファビコン・共有したときの画像（static/）を、サイトの一番上へ
    shutil.copytree(os.path.join(os.path.dirname(os.path.abspath(__file__)), "static"), args.out, dirs_exist_ok=True)
    write(os.path.join(args.out, "index.html"), index_html(feeds, now, sources))
    write(os.path.join(args.out, "about/index.html"), about_page(now))
    for site in SITES:   # 今日の予定のページ（ハロプロは /today/、ほかは /today/{サイト}/）
        if site in TODAY_PAGES:
            write(os.path.join(args.out, "today/index.html" if site == "hp" else f"today/{site}/index.html"), today_page(site, now))
    for site in SITES:   # いま見られる・聴けるもの（ハロプロは /now/、ほかは /now/{サイト}/）
        if site in TODAY_PAGES:
            write(os.path.join(args.out, "now/index.html" if site == "hp" else f"now/{site}/index.html"), now_page(site, now))
            for g in sorted(NOW_GROUPS.get(site, {})) if SITES[site]["by_group"] else []:   # グループごと（出演のあるグループだけ）
                if any(g in r["groups"] for r in NOW_TV + NOW_RADIO if r["site"] == site):
                    write(os.path.join(args.out, f"now/group/{g}/index.html"), now_page(site, now, g))
    write(os.path.join(args.out, "all.opml"), opml(feeds))
    selectable.write_options(args.out, sources)
    # 番組のリンクを入れる番組の一覧（テレビ・ラジオ）。手で入れるページが読む（今入っている TVer・radiko の番組のページも載せる）
    progs_now = load_programs()
    write(os.path.join(args.out, "data/programs.json"), json.dumps(
        {"updated": now.isoformat(), "programs": sorted(
            [{**p, "tver": str((progs_now.get(p["key"]) or {}).get("tver") or ""), "radiko": str((progs_now.get(p["key"]) or {}).get("radiko") or ""),
              "no_tver": bool((progs_now.get(p["key"]) or {}).get("no_tver"))} for p in PROGRAM_LIST.values()],
            key=lambda p: (p["cat"], p["name"]))},
        ensure_ascii=False, separators=(",", ":")))
    # 公式のJSONの ETag（今回の作り直しで使ったもの）。Worker が、公式の今の ETag と比べて、変わったときだけ rss.yml を呼ぶ
    write(os.path.join(args.out, "data/watch.json"), json.dumps(hpwatch.ETAGS, ensure_ascii=False, separators=(",", ":"), sort_keys=True))
    write(os.path.join(args.out, "_headers"), headers_file())
    rk.save_seasons()   # radiko の番組のページの記憶（新しく引いた番組があれば）
    # 公開したデータの、作った時刻（Worker が、止まっていないかを見る）と、今回の取得の失敗
    write(os.path.join(args.out, "data/health.json"), json.dumps(
        {"built": now.isoformat(), "failed": sorted(common.HEALTH.failed)}, ensure_ascii=False, separators=(",", ":")))
    try:   # 番組表と合わない番組の通知（失敗しても、公開は止めない）
        radio_mismatch_notice(rk, args.state_dir, now.date(), os.environ.get("DISCORD_WEBHOOK_URL"))
    except Exception as e:
        print(f"warn: radiko の通知: {e}", file=sys.stderr)
    try:   # 公式に載っていない局（遅れ局など）の探し直し（失敗しても、公開は止めない）
        radio_extra_scan(rk, RADIO_SCAN, args.state_dir, now.date(), os.environ.get("DISCORD_WEBHOOK_URL"))
    except Exception as e:
        print(f"warn: radiko の遅れ局の探し直し: {e}", file=sys.stderr)
    withdraw = []
    try:   # 公式が直して、取り下げてよくなった訂正（取得に失敗したサイトがあるときは、公式の予定が欠けているので、見ない）
        if not failed:
            official = {prog: {sid: set(e["airings"]) for sid, e in by.items() if sid} for prog, by in RADIO_CHECK.items()}
            withdraw = withdraw_candidates(load_radio_fixes(), official, now.date())
            radio_withdraw_notice(withdraw, args.state_dir, now.date(), os.environ.get("DISCORD_WEBHOOK_URL"))
    except Exception as e:
        print(f"warn: 訂正の取り下げの確認: {e}", file=sys.stderr)
    try:   # ダッシュボードの「ラジオの訂正」が読む、確認用データ。探し直しの記録を使うので、そのあとに書く
        write(os.path.join(args.out, "data/radio_check.json"), json.dumps(radio_check_data(rk, args.state_dir, now, withdraw), ensure_ascii=False, separators=(",", ":")))
    except Exception as e:
        print(f"warn: radiko の確認用データ: {e}", file=sys.stderr)
    try:   # 取得の失敗の通知（同じ日に3回続けたら。直ったら）。失敗しても、公開は止めない
        hook = os.environ.get("DISCORD_WEBHOOK_URL")
        health.finish(common.HEALTH, now.date(), hook, (lambda h, e: hpwatch.send_embeds(h, e, "監視", suffix="")))
    except Exception as e:
        print(f"warn: 失敗の通知: {e}", file=sys.stderr)
    print(f"feeds: {len(feeds)}" + (f" (失敗: {', '.join(failed)})" if failed else ""))
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
