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

公式の更新の記録（state/observe.jsonl）
  公式が更新される（版が変わる）たびに1行。版の時刻（日本時間）と、そのとき見つけた新着の件数。

フィード（out 配下）:
  hp/news/{グループslug}.xml, hp/news/all.xml     … ハロプロのお知らせ（グループ別）
  hp/media/{グループslug}.xml, hp/media/all.xml   … ハロプロの MEDIA（グループ別）
  fc/{all,news,event,concert,goods,stream,other}.xml, fc/group/{グループ}.xml … ファンクラブニュース
  hp/today.xml                                    … ハロプロの今日の予定（全体で1本、1日1記事）
  jproom/news/all.xml, jproom/media/all.xml, jproom/today.xml … JPROOM（所属が個人なので全員まとめて1本）
  upfront/news/all.xml, upfront/media/all.xml, upfront/today.xml … アップフロント（同じ作り）
  mline/…                                         … M-line club のファンクラブ
  index.html, about/index.html, all.opml          … 一覧ページ・このサイトについて・まとめて登録するファイル
  favicon.ico, icon-*.png, apple-touch-icon.png, og.png … ファビコンと、共有したときの画像（static/ からコピー。sitemeta.py が <head> に入れる）

選んで作る RSS の元データ（out 配下）:
  data/{site}-{kind}.json, data/options.json, custom/index.html … Worker（watcher/src/custom.js）が読む（selectable.py）
  data/watch.json                                  … 作り直しで使った公式のJSONの ETag。Worker が、変わったときだけ rss.yml を呼ぶのに使う

自動で入った分（manual/auto.json）は、期限（放送日から3日）の内の記事の後ろに足す（load_manual・apply_manual）。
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
import unicodedata
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from email.utils import format_datetime, parsedate_to_datetime
from html import unescape
from urllib.parse import urljoin
from xml.sax.saxutils import escape, quoteattr

import hpwatch
import radiko
import health
import selectable
import sitemeta

JST = dt.timezone(dt.timedelta(hours=9))
LIMIT = 50  # 1フィードに出す記事数
CAT_LABELS = {"NEWS": "お知らせ", "EVENT": "イベント", "TV": "テレビ", "RADIO": "ラジオ", "MAGAZINE": "雑誌", "WEB": "WEB"}

SITES = {
    "hp": {"label": "ハロプロ", "base": "https://helloproject.com", "by_group": True, "official": "ハロー！プロジェクト",
           "urls": {"news": "https://helloproject.com/news/", "media": "https://helloproject.com/schedule/", "today": "https://helloproject.com/schedule/"}},
    "jproom": {"label": "JPROOM", "base": "https://www.jp-r.co.jp", "by_group": False, "official": "J.P ROOM", "urls": {"*": "https://www.jp-r.co.jp/"}},
    "upfront": {"label": "アップフロント", "base": "https://up-front-create.com", "by_group": False, "official": "アップフロントクリエイト", "urls": {"*": "https://up-front-create.com/"}},
}
KINDS = {"news": "お知らせ", "media": "MEDIA", "today": "今日の予定"}

MEDIA_CATS = ("TV", "RADIO", "MAGAZINE", "WEB")
MEDIA_KEEP = 300  # 状態ファイルに残す配信済みの記事数
SERIES_RUN = 3     # 同じ局の同じ番組が、連続する週に、この日数（別の日）以上あれば、毎週の番組とみなす（MEDIA の新着に入れない）
SERIES_GAP = 8     # 前の放送との間が、この日数以内なら、続いているとみなす
SEEN_DAYS = 60    # 「見た予定」は放送日からこの日数で忘れる
LATE_DAYS = 30    # 放送日を過ぎて載った WEB・雑誌を「掲載済」で出す範囲
SEED_DAYS = 7     # 初回に入れる先の日数
NEWS_LATE_DAYS = 7  # お知らせ: 公式の日付がこれより前の記事は、初めて見ても公式の日付のまま（取得に失敗した年が戻ってきたとき等）
TODAY_DAYS = 7    # 「今日の予定」に残す日数
TODAY_HOUR = 5    # 「今日の予定」の記事の時刻（radiko の1日の始まりに合わせる）
WEEK = "月火水木金土日"


def write(path, text):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def save_state(path, state):
    """中身が同じなら書かない（コミットが増えないように）"""
    text = json.dumps(state, ensure_ascii=False, indent=0, sort_keys=True)
    old = open(path, encoding="utf-8").read() if os.path.exists(path) else None
    if text != old:
        write(path, text)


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


def md(date):
    d = dt.date.fromisoformat(date)
    return f"{d.month}/{d.day}({WEEK[d.weekday()]})"


def _fixed(rk, sid, prog):
    """公式の読み替え（manual/radio_fixes.json）。公式の局が間違っている番組は、その局の放送に、リンクを付けない。正しい局のリスト、または None"""
    f = getattr(rk, "fixed", None)
    return f(sid, prog) if f else None


def radiko_links(x, title, start, rk, skip_page=False):
    """ラジオの radiko のリンク [(文字, URL)] と、注意書き。番組のページ（最新回・過去の放送回の一覧。引けた番組だけ）と、その局のその回のタイムフリーの両方。
    地方局の遅れ放送は、番組のページの「最新」と回が違うことがあるので、その局のその回に直接行けるタイムフリーも付ける"""
    pages, frees, notes = [], [], []
    ft = radiko.ft_of(x["date"], start)
    prog = split_station("RADIO", title)[1]
    for sid in rk.station_ids(title):
        name, area = rk.name(sid), rk.free_area(sid)
        if _fixed(rk, sid, prog) is not None:
            continue   # 公式の局が間違っている番組（公式の読み替え）。正しい局は、いま見られる・聴けるもののページに出る
        p = rk.lookup(sid, ft, prog)
        if p is None or p.get("ts_ng"):
            notes.append(f"{name}: radiko のタイムフリーの対象外です")
            continue
        season = rk.season_url(sid, p)
        if season and not skip_page and season not in [u for _, u in pages]:
            pages.append(("radiko 番組ページ", season))
        text = f"radiko タイムフリー（{name}{'・無料で聴けるのは' + area if area else ''}）"
        if p.get("corner"):
            text += f" ※番組の途中、{start}ごろから"
        url = radiko.timefree_url(sid, p["ft"])
        if url not in [u for _, u in frees]:
            frees.append((text, url))
    links = pages + frees
    if links:
        notes.append("radiko で聴けるのは放送後1週間です（地域の外はエリアフリー（有料）が必要）")
    return links, notes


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
    known_series = dict((state or {}).get("series") or {})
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

def split_station(cat, title):
    """「ラジオ日本「番組名」」→ ("ラジオ日本", "番組名")。テレビ・ラジオ・WEB 以外や「」が無いものは局なし"""
    if cat in ("TV", "RADIO", "WEB") and "「" in title and title.endswith("」"):
        head, prog = title.split("「", 1)
        return head.strip(), prog[:-1]
    return "", title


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


# ---------- 毎週の番組の、最初から入れておくリンク（manual/programs.json） ----------
PROGRAMS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "manual", "programs.json")


def norm_name(s):
    """番組名をそろえる（全角・半角・大文字・小文字・空白・記号）"""
    return re.sub(r"[\s\W_]+", "", unicodedata.normalize("NFKC", s or "").casefold())


def program_key(cat, prog):
    return f"{cat}|{norm_name(prog)}"


def has_radiko_page(cat, prog, programs):
    """手で入れた radiko の番組のページがある番組か（あれば、自動で引いた番組のページは出さない）"""
    return cat == "RADIO" and str(((programs or {}).get(program_key(cat, prog)) or {}).get("radiko") or "").startswith("https://")


RADIO_FIXES_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "manual", "radio_fixes.json")


def load_radio_fixes():
    """公式の読み替え（手で書く。manual/radio_fixes.json）。公式の予定の局が間違っている番組を、正しい局に読み替える。
    [{"program": 番組名, "from": 公式の局のID, "to": [正しい局のID], "note": 理由}]。無ければ空"""
    if not os.path.exists(RADIO_FIXES_PATH):
        return []
    with open(RADIO_FIXES_PATH, encoding="utf-8") as f:
        return [x for x in (json.load(f) or {}).get("fixes") or [] if x.get("program") and x.get("from") and x.get("to")]


HEALTH = health.Health("")   # 取得の失敗の見張り（main が、state/source_health.json のものに差し替える）


RADIO_NOTICE_DAYS = 7   # 番組表と合わない番組を、同じものについて、もう一度知らせるまでの日数


def radio_mismatch_notice(rk, state_dir, today, hook=None):
    """番組表と合わなかった番組（公式の局が間違っているかもしれない）を、新しいものだけ、Discord（hook）か標準出力に知らせる。
    ほかの局に同じ番組が見つかれば、候補として出す（自動では使わない。manual/radio_fixes.json に、手で足す）。
    同じ番組は、RADIO_NOTICE_DAYS 日あとに、もう一度。記録は state/radiko_notified.json。戻り値: 知らせた件数"""
    path = os.path.join(state_dir, "radiko_notified.json")
    done = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            done = json.load(f) or {}
    fresh = {k: v for k, v in rk.mismatches.items()
             if str(done.get(f"{k[1]}|{k[0]}") or "") < (today - dt.timedelta(days=RADIO_NOTICE_DAYS)).isoformat()}
    if not fresh:
        return 0
    embeds = []
    for (prog, sid), m in sorted(fresh.items()):
        cand = rk.candidates(prog, {sid})
        lines = [f"公式: {rk.name(sid)} {m['official'][4:6]}/{m['official'][6:8]} {m['official'][8:10]}:{m['official'][10:12]}「{prog}」",
                 f"その時刻の番組表: {m['radiko']}"]
        if cand:
            lines.append("ほかの局で見つかった:")
            lines += [f"・{rk.name(c[0])}（{c[0]}） 毎週{c[1]}曜 {c[2]}〜（{c[3]}件）「{c[4]}」" for c in cand[:6]]
            lines.append(f'直すなら、manual/radio_fixes.json の fixes に足す: {{"program": "{prog}", "from": "{sid}", "to": ["{cand[0][0]}"]}}')
        else:
            lines.append("ほかの局には、見つかりませんでした（放送が終わったのかもしれません）。リンクは付けていません。")
        embeds.append({"title": "radiko: 公式の局と番組表が合いません", "description": "\n".join(lines)[:3500], "color": 0xE0A000})
    if hook:
        hpwatch.send_embeds(hook, embeds, "radiko", suffix="")
    else:
        print("\n\n".join(e["description"] for e in embeds))
    for (prog, sid) in fresh:
        done[f"{sid}|{prog}"] = today.isoformat()
    save_state(path, done)
    return len(fresh)


def load_programs():
    """番組ごとの、決まった行き先。{番組のキー: {"name", "tver"（番組のページ）, "podcast"（RSS）, "spotify"（番組のページ）, "youtube"（チャンネルのページ）}}。
    tver は tver.py が、見つけたら足す。ほかは手で書く"""
    if not os.path.exists(PROGRAMS_PATH):
        return {}
    with open(PROGRAMS_PATH, encoding="utf-8") as f:
        return (json.load(f) or {}).get("programs") or {}


SOURCES_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "manual", "sources.json")


def load_sources():
    """番組ごとの、手で書いた行き先。[{"name", "match"（番組名に含まれる言葉）, "podcast"（RSS）, "spotify"（番組のページ）, "youtube"（チャンネルのページ）, "youtube_channel"（チャンネルのID）}]。
    Spotify は、ポッドキャスト（RSS から取ったエピソード）とは別に持つ（Spotify に公開のRSSが無い番組があるため）"""
    if not os.path.exists(SOURCES_PATH):
        return []
    with open(SOURCES_PATH, encoding="utf-8") as f:
        return (json.load(f) or {}).get("programs") or []


def source_for(prog, sources):
    """番組名に、match の言葉が含まれる行き先（最初の1つ）"""
    n = norm_name(prog)
    for src in sources:
        if any(norm_name(m) and norm_name(m) in n for m in src.get("match") or []):
            return src
    return None


def standing_links(cat, prog, items, rk, programs, sources=()):
    """毎週の番組に、放送の前から入れておくリンク [(名前, URL)]。テレビは TVer の番組のページ（TVer にある番組だけ）、
    決まった行き先があれば、Spotify の番組・YouTube のチャンネルも。生放送（テレビ・ラジオ）のリンクは付けない。
    放送のあとの分（タイムフリー・エピソード）は、別に足す"""
    out = []
    cfg = programs.get(program_key(cat, prog)) or {}
    src = source_for(prog, sources) or {}
    for field, label in (("tver", "TVer（番組）"), ("radiko", "radiko（番組ページ）"), ("spotify", "Spotify（全エピソード）"), ("radiko_podcast", "radikoポッドキャスト（全エピソード）"),
                         ("youtube", "YouTube（チャンネル）")):
        u = str(cfg.get(field) or src.get(field) or "")
        if field == "radiko" and cat != "RADIO":
            continue
        if u.startswith("https://"):
            out.append((label, u))
    return list(dict.fromkeys(out))


def radiko_link_list(items, rk, timefree=True, ready=None, skip_page=False):
    """ラジオの予定の radiko のリンク [(名前, URL)]。タイムフリーに出来るものだけ。
    「radiko（番組ページ）」（最新回・過去の放送回の一覧。引けた番組だけ。同じ番組は1つにまとめる。ページが2つ以上あるときだけ局名を付ける）と、
    「radiko（局名）」（その局のその回のタイムフリー。地方局の遅れ放送でも、その局の放送そのものに行ける）。
    timefree=False（まだ放送していない日）は、番組のページだけ。
    ready（dict）を渡すと、タイムフリーの URL → 確実に聴けるようになる時刻（ISO・日本時間）を入れる"""
    x = items[0]
    ft = radiko.ft_of(x["date"], (x.get("schedule") or {}).get("start") or "")
    pages, frees = {}, {}
    for it in items:
        it_title = hpwatch.text_of(it.get("title")).strip()
        it_prog = split_station("RADIO", it_title)[1]
        for sid in rk.station_ids(it_title):
            if _fixed(rk, sid, it_prog) is not None:
                continue
            p = rk.lookup(sid, ft, it_prog)
            if p and not p.get("ts_ng"):
                season = rk.season_url(sid, p)
                if season and not skip_page:
                    pages.setdefault(season, sid)
                frees.setdefault(radiko.timefree_url(sid, p["ft"]), sid)
                if ready is not None:
                    ready[radiko.timefree_url(sid, p["ft"])] = radiko.ready_at(p, p["ft"])
    out = [("radiko（番組ページ）" if len(pages) == 1 else f"radiko（番組ページ・{rk.name(sid)}）", url) for url, sid in pages.items()]
    if timefree:
        out += [(f"radiko（{rk.name(sid)}）", url) for url, sid in frees.items()]
    return out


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


TODAY_PAGES = {}   # サイト → 今日の予定のページの、日ごとの中身（build_site が足す）
NOW_TV = []        # 今、見られる TVer の回（/now/ のページ。build_site が足す）
NOW_RADIO = []     # 今、聴ける radiko のタイムフリー（同上）
NOW_DAYS = 7       # radiko のタイムフリーは、放送から1週間
NOW_GROUPS = {}    # サイト → {グループのキー: 名前}（いま見られる・聴けるもの を、グループごとに分ける。出演のあるグループだけ）
PAGE_BACK = 7      # 今日の予定のページ: 何日前から（フィードの記事と同じ7日）
PAGE_AHEAD = 3     # 今日の予定のページ: 何日先まで


def now_group_url(group):
    """いま見られる・聴けるもの を、グループで絞ったページ（ハロプロだけ）の URL"""
    return sitemeta.SITE_URL.rstrip("/") + f"/now/group/{group}/"


def now_page_url(site):
    """いま見られる・聴けるもの（ハロプロは /now/、ほかは /now/{サイト}/）の URL"""
    return sitemeta.SITE_URL.rstrip("/") + ("/now/" if site == "hp" else f"/now/{site}/")


def today_page_url(site, day=None):
    """今日の予定のページ（ハロプロは /today/、ほかは /today/{サイト}/）の URL。day があれば、その日の位置へ"""
    path = "/today/" if site == "hp" else f"/today/{site}/"
    return sitemeta.SITE_URL.rstrip("/") + path + (f"#d-{day}" if day else "")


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

def as_dt(v):
    return v if isinstance(v, dt.datetime) else dt.datetime.fromisoformat(v)


def newest(items):
    return sorted(items, key=lambda i: (as_dt(i["date"]), str(i["sort"])), reverse=True)[:LIMIT]


def rss_xml(title, desc, site_link, self_url, items):
    out = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">',
        "<channel>",
        f"<title>{escape(title)}</title>",
        f"<link>{escape(site_link)}</link>",
        f"<description>{escape(desc)}</description>",
        "<language>ja</language>",
        f'<atom:link href={quoteattr(self_url)} rel="self" type="application/rss+xml"/>',
    ]
    if items:
        out.append(f"<lastBuildDate>{format_datetime(as_dt(items[0]['date']))}</lastBuildDate>")
    for i in items:
        out += [
            "<item>",
            f"<title>{escape(i['title'])}</title>",
            f"<link>{escape(i['link'])}</link>",
            f'<guid isPermaLink="false">{escape(i["guid"])}</guid>',
            f"<pubDate>{format_datetime(as_dt(i['date']))}</pubDate>",
            *[f"<category>{escape(c)}</category>" for c in dict.fromkeys(i["categories"])],
            f"<description>{escape(i['html'])}</description>",
            "</item>",
        ]
    out += ["</channel>", "</rss>", ""]
    return "\n".join(out)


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


# ---------- 自動で入った分（manual/auto.json。tver.py が入れる。放送日から3日を過ぎたら出さない） ----------
AUTO_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "manual", "auto.json")  # tver.py が自動で入れた分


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

    # フィードを書けてから状態を保存する
    save_state(state_path, state)
    save_state(os.path.join(state_dir, f"rss_news_{site}.json"), news_state)
    return feeds, {"site": site, "version": version, "news": news_found, "media": media_found}, sources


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
        HEALTH.ok(f"ファンクラブニュース（{cfg['official']}）")
    except Exception as e:
        if state is None:
            raise
        HEALTH.fail(f"ファンクラブニュース（{cfg['official']}）", e)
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
SHOP_CATS = [("news", "お知らせ"), ("event", "イベント"), ("goods", "グッズ情報"), ("photo", "生写真情報"),
             ("shop", "ショップ情報"), ("shops", "店舗"), ("extra", "臨時店")]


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


def shop_parse(xml_text):
    who_of = {label: key for key, label in SHOP_WHO}
    cat_of = {label: key for key, label in SHOP_CATS}
    rows = []
    for it in ET.fromstring(xml_text).find("channel").findall("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        guid = (it.findtext("guid") or link).strip()
        pub = it.findtext("pubDate")
        if not (title and pub):
            continue
        labels = [c.text.strip() for c in it.findall("category") if c.text]
        who = [who_of[x] for x in labels if x in who_of]
        pid = re.search(r"[?&]p=(\d+)", guid)
        rows.append({
            "guid": "shop-" + (pid.group(1) if pid else hashlib.sha1(guid.encode()).hexdigest()[:12]),
            "sort": parsedate_to_datetime(pub).astimezone(JST).isoformat(),
            "title": title, "name": title, "link": link, "html": "",
            "date": parsedate_to_datetime(pub).astimezone(JST).isoformat(),
            "categories": labels,  # 公式のカテゴリ・タグの名前をそのまま
            "who": who, "cats": [cat_of[x] for x in labels if x in cat_of],
            "general": not who or set(who) <= {"other"},  # グループのタグが無い（店舗・お知らせなど）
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
        HEALTH.ok("ハロー！プロジェクト オフィシャルショップ")
    except Exception as e:
        if state is None:
            raise
        HEALTH.fail("ハロー！プロジェクト オフィシャルショップ", e)
        print(f"warn: helloshop: {e}（前回の状態で書く）", file=sys.stderr)
        items, new_state, found = state["items"], None, 0
    source = selectable.make_source(
        out, "helloshop", "ハロー！プロジェクト オフィシャルショップ", "news", "新着情報（タイトルだけ）", items,
        [(k, n, "group") for k, n in SHOP_WHO], SHOP_CATS, who_all=True,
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


# ---------- 公式の更新の記録 ----------

def version_time(version):
    """版の名前 2611191300-xxxx は日本時間の年月日時分（サイトを作り直した時刻）"""
    try:
        return dt.datetime.strptime(version[:10], "%y%m%d%H%M").replace(tzinfo=JST).isoformat()
    except ValueError:
        return None


def log_versions(path, records, now):
    """公式が更新されるたびに1行。いつ更新されて、そのとき何件の新着があったか（取りに行く時間帯を決めるための記録）。
    版が前回の記録と同じなら書かない（更新の無い回で行が増えないように）"""
    last = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                    last[r["site"]] = r["version"]
                except (ValueError, KeyError):
                    pass
    lines = []
    for r in records:
        if last.get(r["site"]) == r["version"]:
            continue
        lines.append(json.dumps({"site": r["site"], "version": r["version"], "versionTime": version_time(r["version"]),
                                 "runAt": now.isoformat(), "news": r["news"], "media": r["media"]}, ensure_ascii=False))
    if lines:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")


# ---------- 一覧ページ・OPML ----------

def feed_title(f):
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


# 更新履歴（新しい順。更新したら、先頭に1行足す）
CHANGELOG = [
    ("2026/12/02", "公式の局が間違っているラジオ（アンジュルムステーション1422 は RKK ではなく KRY山口放送）を、手で書く読み替え表で直せるようにしました"),
    ("2026/12/02", "radiko: 公式の時刻が1時間ずれていても、違う番組にリンクしないようにしました。「いま見られる・聴けるもの」を、ハロプロのグループごとのページにも分けました"),
    ("2026/12/02", "TVer: 遅れて放送する局には、放送の前から、見られる回を付けるようにしました。これから放送される番組の、番組のページも、前もって探します"),
    ("2026/12/02", "今日の予定と、いま見られる・聴けるものを、サイトごとに行き来できるようにしました。トップページから、どちらにも行けます"),
    ("2026/12/02", "トップページと選んで作る RSS の名前を、公式の名前（ハロー！プロジェクト・J.P ROOM・アップフロントクリエイトなど）にしました。トップページには、公式の URL をのせました。選んで作る RSS の、できたURLの確認は、10件にしました"),
    ("2026/12/02", "アップフロントの今日の予定・いま見られる・聴けるものは、ハロプロ関係の人が出る予定だけにしました。選んで作る RSS の、サイトと種類の並びを直しました"),
    ("2026/12/02", "「いま見られる・聴けるもの」を、ハロプロ・JPROOM・アップフロントに分けて、番組名の後ろに出演者を付けました"),
    ("2026/12/02", "「いま見られる・聴けるもの」のページ（/now/）を作りました。TVer で見られる回と、radiko のタイムフリーで聴ける局を、番組ごとにまとめています"),
    ("2026/12/01", "番組のリンク（TVer・radiko の番組のページ）を、手で入れられるようにしました"),
    ("2026/12/01", "TVer は、同じ放送日の回だけ付けるようにしました（近い日の回・先週分・前の回はやめました。遅れて放送する局にも、同じ回を付けます）"),
    ("2026/12/01", "ポッドキャスト・YouTube は、回ごとのリンクをやめて、番組のリンクだけにしました"),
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

        def add(sid, p, start_text):
            air_d = f"{p['ft'][0:4]}-{p['ft'][4:6]}-{p['ft'][6:8]}" if p["ft"] != ft else d   # 番組表の放送日（公式の読み替え・時刻のずれのとき、公式の日付とは違う）
            until = dt.datetime.strptime(p["ft"], "%Y%m%d%H%M%S") + dt.timedelta(days=NOW_DAYS)
            if until < now.replace(tzinfo=None):
                return   # タイムフリーの期限が切れた
            NOW_RADIO.append({**base, "air": air_d, "sid": sid, "station": rk.name(sid), "area": rk.free_area(sid), "start": start_text,
                              "url": radiko.timefree_url(sid, p["ft"]), "from": radiko.ready_at(p, p["ft"]),
                              "until": until.strftime("%Y-%m-%dT%H:%M:%S+09:00"), "page": override or rk.season_url(sid, p) or ""})

        for sid in rk.station_ids(title):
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
        if weekly:   # 局ごとに、いちばん新しい放送だけ
            best = {}
            for r in occ:
                if r["sid"] not in best or (r["air"], r["start"]) > (best[r["sid"]]["air"], best[r["sid"]]["start"]):
                    best[r["sid"]] = r
            occ = list(best.values())
        occ.sort(key=lambda r: (r["air"], r["start"], r["station"]), reverse=True)
        lines = []
        for page in dict.fromkeys(r["page"] for r in occ if r["page"]):   # 番組のページ（ふつうは1つ。局が違っても、同じ番組は同じページ）
            lines.append(f'<div class="occ"><a href={quoteattr(page)}>radiko（番組ページ）</a></div>')
        for r in occ:
            area = f"（無料で聴けるのは{escape(r['area'])}）" if r["area"] else ""
            lines.append(f'<div class="occ"><a href={quoteattr(r["url"])} data-from={quoteattr(r["from"])} data-until={quoteattr(r["until"])}>'
                         f'{escape(r["station"])} {escape(md(r["air"]))} {escape(r["start"])}〜</a>{area}</div>')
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
    fetch(new URL(url, location.href).pathname, { cache: "no-store" }).then(function (r) {
      if (!r.ok) throw new Error(r.status);
      return r.text();
    }).then(function (t) {
      var doc = new DOMParser().parseFromString(t, "application/xml");
      var items = doc.querySelectorAll("item");
      list.textContent = "";
      Array.prototype.slice.call(items, 0, 5).forEach(function (it) {
        var row = document.createElement("li"), d = document.createElement("span"), link = txt(it, "link"), title = txt(it, "title") || "（題名なし）";
        d.className = "d";
        var p = new Date(txt(it, "pubDate"));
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
                out.append(f'<li><a href={quoteattr(u)}>{escape(g["label"])}（{escape(b)}）</a><code>{escape(u)}</code></li>')
        out.append("</ul></details>")
    yt = next((s for s in sources if s["site"] == "youtube"), None)
    if yt:
        out.append('<details class="sec"><summary>YouTube（公式のRSSがあります）</summary>'
                   "<p>チャンネルごとに公式のRSSがあります（動画とShortsが混ざります）。動画とShortsを分けたいとき、複数のチャンネルをまとめたいとき、"
                   "動画を埋め込みたいときは、"
                   '<a href="custom/">選んで作る RSS</a> の「YouTube（ハロプロ公式）」が使えます。</p><ul>')
        for w in yt["who"]:
            u = f"https://www.youtube.com/feeds/videos.xml?channel_id={w['channels'][0]}"
            out.append(f'<li><a href={quoteattr(u)}>{escape(w["label"])}</a><code>{escape(u)}</code></li>')
        out.append("</ul></details>")
    out.append('<details class="sec"><summary>ハロー！プロジェクト オフィシャルショップ（公式のRSSがあります）</summary>'
               "<p>ハロー！プロジェクト オフィシャルショップ（<a href=\"https://www.helloshop.info/\">https://www.helloshop.info/</a>）は、公式がRSSを出しています（本文・画像つき）。"
               "タイトルだけにしたいときや、グループ・カテゴリ・人名で絞りたいときは、"
               '<a href="custom/">選んで作る RSS</a> の「ハロー！プロジェクト オフィシャルショップ」が使えます。</p><ul>'
               '<li><a href="https://www.helloshop.info/feed">新着情報（全部）</a><code>https://www.helloshop.info/feed</code></li>'
               '<li><a href="https://www.helloshop.info/category/goods/feed">グッズ情報</a><code>https://www.helloshop.info/category/goods/feed</code></li>'
               '<li><a href="https://www.helloshop.info/category/photo/feed">生写真情報</a><code>https://www.helloshop.info/category/photo/feed</code></li>'
               '<li><a href="https://www.helloshop.info/category/news/feed">お知らせ</a><code>https://www.helloshop.info/category/news/feed</code></li></ul></details>')
    out.append(sitemeta.footer_html())
    out.append(f'<p class="mute">更新: {now:%Y-%m-%d %H:%M} JST</p></main><script>{FEED_JS}</script></body></html>\n')
    return "\n".join(out)


# Cloudflare（Workers の静的配信）に渡すヘッダー。フィードの種類を正しく伝える
def headers_file():
    rss = "  Content-Type: application/rss+xml; charset=utf-8"
    rules = [f"/{k}/*\n{rss}" for k in (*SITES, *FC_SITES)]
    rules += ["/all.opml\n  Content-Type: text/x-opml; charset=utf-8", "/data/*\n  Cache-Control: public, max-age=300"]
    return "\n".join(rules) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="public")
    ap.add_argument("--state-dir", default="state")
    ap.add_argument("--feed-base", default="https://hello-rss.karin-archive.com")
    args = ap.parse_args()
    feed_base = args.feed_base.rstrip("/")
    sitemeta.SITE_URL = feed_base
    now = dt.datetime.now(JST).replace(microsecond=0)
    global HEALTH
    HEALTH = health.Health(os.path.join(args.state_dir, "source_health.json"))
    rk = radiko.Radiko(os.path.join(args.state_dir, "radiko_seasons.json"), load_radio_fixes())

    feeds, failed, records, sources = [], [], [], []
    for site, cfg in SITES.items():
        try:
            f, rec, src = build_site(site, cfg, args.out, args.state_dir, feed_base, now, rk)
            feeds += f
            records.append(rec)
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
        {"built": now.isoformat(), "failed": sorted(HEALTH.failed)}, ensure_ascii=False, separators=(",", ":")))
    try:   # 番組表と合わない番組の通知（失敗しても、公開は止めない）
        radio_mismatch_notice(rk, args.state_dir, now.date(), os.environ.get("DISCORD_WEBHOOK_URL"))
    except Exception as e:
        print(f"warn: radiko の通知: {e}", file=sys.stderr)
    log_versions(os.path.join(args.state_dir, "observe.jsonl"), records, now)
    try:   # 取得の失敗の通知（同じ日に3回続けたら。直ったら）。失敗しても、公開は止めない
        hook = os.environ.get("DISCORD_WEBHOOK_URL")
        health.finish(HEALTH, now.date(), hook, (lambda h, e: hpwatch.send_embeds(h, e, "監視", suffix="")))
    except Exception as e:
        print(f"warn: 失敗の通知: {e}", file=sys.stderr)
    print(f"feeds: {len(feeds)}" + (f" (失敗: {', '.join(failed)})" if failed else ""))
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
