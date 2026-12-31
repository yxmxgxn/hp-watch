"""番組のリンク（TVer・radiko・Spotify・YouTube）と、公式の読み替え（rss.py から分けたもの）"""
import datetime as dt
import json
import os
import re
import unicodedata

import hpwatch
import radiko
from common import save_state


FIX_MARK = "【訂正】"   # 公式とは違う情報（手で訂正したもの）の目印。今日の予定・いま見られる・聴けるものに付ける


def _skipped(rk, sid, prog, date):
    f = getattr(rk, "skipped", None)
    return f(sid, prog, date) if f else None


def _extras(rk, prog):
    f = getattr(rk, "extras", None)
    return f(prog) if f else []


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
        if _skipped(rk, sid, prog, x["date"]) is not None:
            notes.append(f"{FIX_MARK}{name}: この回はお休みです")
            continue   # 手で訂正した、お休み（公式の予定にはあるが、放送しない）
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
    for sid, delay in _extras(rk, prog):   # 手で足した局（公式の予定に無い、遅れ局など）。公式の放送から delay 日あとの回
        if sid in rk.station_ids(title):
            continue
        p = rk.near_airing(sid, prog, ft, delay)
        if p:
            season = rk.season_url(sid, p)
            if season and not skip_page and season not in [u for _, u in pages]:
                pages.append(("radiko 番組ページ", season))
            frees.append((f"radiko タイムフリー（{rk.name(sid)}）{FIX_MARK}公式に無い局", radiko.timefree_url(sid, p["ft"])))
    links = pages + frees
    if links:
        notes.append("radiko で聴けるのは放送後1週間です（地域の外はエリアフリー（有料）が必要）")
    return links, notes


def split_station(cat, title):
    """「ラジオ日本「番組名」」→ ("ラジオ日本", "番組名")。テレビ・ラジオ・WEB 以外や「」が無いものは局なし"""
    if cat in ("TV", "RADIO", "WEB") and "「" in title and title.endswith("」"):
        head, prog = title.split("「", 1)
        return head.strip(), prog[:-1]
    return "", title


# ---------- 毎週の番組の、最初から入れておくリンク（manual/programs.json） ----------
PROGRAMS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "manual", "programs.json")


GENERATION = re.compile(r"(モーニング娘)\d{2}(?!\d|周年|年)")   # 公式は、毎年の初めに、番組名の「モーニング娘。'26」を「'27」に変える。同じ番組なので、年は外してそろえる


def strip_generation(norm):
    """そろえたあとの名前から、モーニング娘。の年（'26・'27）を外す。例: モーニング娘26井上春華のはるさんち → モーニング娘井上春華のはるさんち"""
    return GENERATION.sub(r"\1", norm)


def norm_name(s):
    """番組名をそろえる（全角・半角・大文字・小文字・空白・記号。モーニング娘。の年も外す）"""
    return strip_generation(re.sub(r"[\s\W_]+", "", unicodedata.normalize("NFKC", s or "").casefold()))


def program_key(cat, prog):
    return f"{cat}|{norm_name(prog)}"


def has_radiko_page(cat, prog, programs):
    """手で入れた radiko の番組のページがある番組か（あれば、自動で引いた番組のページは出さない）"""
    return cat == "RADIO" and str(((programs or {}).get(program_key(cat, prog)) or {}).get("radiko") or "").startswith("https://")


RADIO_FIXES_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "manual", "radio_fixes.json")


def load_radio_fixes():
    """公式の読み替え（手で書く。manual/radio_fixes.json）。公式の予定の局が間違っている番組を、正しい局に読み替える。
    [{"kind": "replace"（既定）, "program": 番組名, "from": 公式の局のID, "to": [正しい局のID], "note": 理由}]（局の読み替え。毎週）
    ・{"kind": "skip", "program", "from": 公式の局のID, "date": 公式の日付（無ければ、毎週。放送していない局を外す）, "note"}（その日だけ、お休み。リンクを付けず、目印を出す）
    ・{"kind": "add", "program", "to": [局のID], "delay_days": 公式の放送から何日遅れか（既定0）, "note"}（公式の予定に無い局を、毎週、足す。遅れ局など。公式の放送の回は、delay_days 日あとに、その局の番組表で、番組名が合う放送）。無ければ空"""
    if not os.path.exists(RADIO_FIXES_PATH):
        return []
    with open(RADIO_FIXES_PATH, encoding="utf-8") as f:
        need = {"replace": ("from", "to"), "skip": ("from",), "add": ("to",)}   # 訂正の種類ごとに、要る項目。kind が無ければ replace
        return [x for x in (json.load(f) or {}).get("fixes") or []
                if x.get("program") and x.get("kind", "replace") in need and all(x.get(k) for k in need[x.get("kind", "replace")])]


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
            lines.append(f'毎週ずっと違うなら、ダッシュボード（/import）の「ラジオの訂正」で読み替える（直接書くなら、radio_fixes.json の fixes に: {{"program": "{prog}", "from": "{sid}", "to": ["{cand[0][0]}"]}}）')
        else:
            lines.append("ほかの局には、見つかりませんでした（放送が終わったのかもしれません）。リンクは付けていません。")
        lines.append("今回だけ（お休み・特番など）なら、ダッシュボードの「今回だけお休み」を押す。")
        embeds.append({"title": "radiko: 公式の局と番組表が合いません", "description": "\n".join(lines)[:3500], "color": 0xE0A000})
    if hook:
        hpwatch.send_embeds(hook, embeds, "radiko", suffix="")
    else:
        print("\n\n".join(e["description"] for e in embeds))
    for (prog, sid) in fresh:
        done[f"{sid}|{prog}"] = today.isoformat()
    save_state(path, done)
    return len(fresh)


RADIO_SCAN_DAYS = 28    # 同じ番組を、ほかの局で探し直すまでの日数（新しく載った番組は、すぐ探す）
RADIO_SCAN_MAX = 40     # 1回の作り直しで探す番組の数（初回は多いので、残りは次の回に回す）


def radio_extra_scan(rk, scan, state_dir, today, hook=None):
    """公式が載せていない局（遅れ局など）の見つけ方。公式の予定が合っていても、ほかの局に同じ番組があるかもしれない。
    scan: {番組名: 公式が、その番組の局としている局のID（公式の読み替えの正しい局も含む）の集まり}。
    新しく載った番組（記録に無い番組）と、RADIO_SCAN_DAYS 日たった番組を、radiko の全局の番組表で探して、
    記録（state/radiko_extra.json）に無い局が見つかったときだけ、Discord（hook）か標準出力に知らせる（自動では使わない）。
    初回は、いまある番組を全部探す（1回 RADIO_SCAN_MAX 番組まで）。戻り値: 知らせた番組の数"""
    path = os.path.join(state_dir, "radiko_extra.json")
    rec = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            rec = json.load(f) or {}
    limit = (today - dt.timedelta(days=RADIO_SCAN_DAYS)).isoformat()
    due = sorted(p for p in scan if str((rec.get(p) or {}).get("scanned") or "") <= limit or p not in rec or "cands" not in rec[p])[:RADIO_SCAN_MAX]
    if not due:
        return 0
    embeds, hits = [], 0
    for prog in due:
        if "内コーナー" in prog:   # 番組の中のコーナーは、ほかの局の番組表には、番組全体としてしか載らない
            rec[prog] = {"scanned": today.isoformat(), "found": [], "cands": []}
            continue
        known = set(scan[prog])
        cand = [c for c in rk.candidates(prog, known, exact=True) if c[0] not in known]
        old = set((rec.get(prog) or {}).get("found") or [])
        new = [c for c in cand if c[0] not in old]
        if new:
            hits += 1
            lines = [f"公式の予定の局: {'・'.join(rk.name(s) for s in sorted(known)) or '（局なし）'}",
                     "公式の予定に載っていないが、radiko の番組表に同じ番組がある局:"]
            lines += [f"・{rk.name(c[0])}（{c[0]}） 毎週{c[1]}曜 {c[2]}〜（{c[3]}件）「{c[4]}」" for c in new[:30]]
            lines.append("遅れ放送の局かもしれません。載せるかは、手で決めます（自動では載せていません）。")
            embeds.append({"title": f"radiko: ほかの局でも放送されているかも「{prog}」", "description": "\n".join(lines)[:3500], "color": 0x2E8B57})
        rec[prog] = {"scanned": today.isoformat(), "found": sorted(old | {c[0] for c in cand}),
                     "cands": [{"sid": c[0], "wd": c[1], "time": c[2], "count": c[3], "title": c[4]} for c in cand]}   # ダッシュボードが出す、見つかった局
    if len(due) >= 5:   # 初回など、まとめて探したとき
        embeds.append({"title": "radiko: ほかの局の探し直し", "description": f"{len(due)}番組を、radiko の全局の番組表で探しました。見つかったのは {hits} 番組です。", "color": 0x2E8B57})
    if embeds:
        if hook:
            hpwatch.send_embeds(hook, embeds, "radiko", suffix="")
        else:
            print("\n\n".join(e["title"] + "\n" + e["description"] for e in embeds))
    save_state(path, rec)
    return hits


WITHDRAW_AHEAD = 2   # 日付つきのお休みは、その日が、今日からこの日数先までのとき、公式が外したかを見る（公式は、だいたい1週間前に載せるので、それより先は、まだ載っていないだけかもしれない）
WITHDRAW_BACK = 14   # 日付つきのお休みを見る、過去の日数（確認用の窓と同じ）


def fix_key(f):
    """同じ訂正かを見分ける印（ダッシュボードの fixKey と同じ）"""
    kind = f.get("kind", "replace")
    if kind == "skip":
        return "|".join(["skip", f["program"], f["from"], f.get("date") or ""])
    if kind == "add":
        return "|".join(["add", f["program"], ",".join(sorted(f.get("to") or []))])
    return "|".join(["replace", f["program"], f["from"]])


def withdraw_candidates(fixes, official, today):
    """手で訂正したことが、公式の予定の側で、もう直っているか（取り下げてよい訂正）。official: {番組名: {局のID: 公式の日付の集まり}}（今日の前後の予定）。
    ・skip（日付つき）: 公式が、その日のその局の放送を外した ／ skip（毎週）: 公式の予定に、その局が無くなった
    ・add: 公式の予定にも、足した局が載った ／ replace: 公式の予定から、間違っていた局が無くなった（または、正しい局が載った）
    戻り値: [{"fix": 訂正, "reason": 理由}]"""
    out = []
    for f in fixes:
        kind, prog = f.get("kind", "replace"), f.get("program") or ""
        st = {}
        for name, by_sid in official.items():
            if radiko.title_match(prog, name) is True:
                for sid, dates in by_sid.items():
                    st.setdefault(sid, set()).update(dates)
        reason = ""
        if kind == "skip":
            d = f.get("date")
            if d:
                lo, hi = today - dt.timedelta(days=WITHDRAW_BACK), today + dt.timedelta(days=WITHDRAW_AHEAD)
                if lo.isoformat() <= d <= hi.isoformat() and d not in st.get(f["from"], ()):
                    reason = f"公式の予定から、{d[5:7]}/{d[8:10]} の {f['from']} の放送が無くなりました"
            elif f["from"] not in st:
                reason = f"公式の予定から、{f['from']} が無くなりました"
        elif kind == "add":
            if f.get("to") and all(s in st for s in f["to"]):
                reason = f"公式の予定にも、{'・'.join(f['to'])} が載りました"
        else:
            if st and f["from"] not in st:
                reason = f"公式の予定から、{f['from']} が無くなりました"
            elif f.get("to") and all(s in st for s in f["to"]):
                reason = f"公式の予定に、正しい局（{'・'.join(f['to'])}）が載りました"
        if reason:
            out.append({"fix": f, "reason": reason})
    return out


def radio_withdraw_notice(cands, state_dir, today, hook=None):
    """取り下げてよい訂正を、新しいものだけ、Discord（hook）か標準出力に知らせる。同じものは、RADIO_NOTICE_DAYS 日あとに、もう一度。
    記録は state/radiko_withdraw_notified.json（もう候補でなくなったものは、消す）。戻り値: 知らせた件数"""
    path = os.path.join(state_dir, "radiko_withdraw_notified.json")
    done = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fp:
            done = json.load(fp) or {}
    keys = {fix_key(c["fix"]): c for c in cands}
    limit = (today - dt.timedelta(days=RADIO_NOTICE_DAYS)).isoformat()
    fresh = [c for k, c in keys.items() if str(done.get(k) or "") < limit]
    new_done = {k: v for k, v in done.items() if k in keys}
    if fresh:
        embeds = []
        for c in fresh:
            f = c["fix"]
            lines = [f"訂正: {f.get('kind', 'replace')} {f.get('from', '')} {f.get('date') or ''} {'・'.join(f.get('to') or [])}".replace("  ", " ").strip(), c["reason"],
                     "公式が直したようです。ダッシュボード（/import）の「ラジオの訂正」で、取り下げてください。"]
            embeds.append({"title": f"radiko: 訂正を取り下げられるかも「{f['program']}」", "description": "\n".join(lines)[:3500], "color": 0x4A90D9})
        if hook:
            hpwatch.send_embeds(hook, embeds, "radiko", suffix="")
        else:
            print("\n\n".join(e["title"] + "\n" + e["description"] for e in embeds))
        for c in fresh:
            new_done[fix_key(c["fix"])] = today.isoformat()
    if new_done != done:
        save_state(path, new_done)
    return len(fresh)


def load_programs():
    """番組ごとの、決まった行き先。{番組のキー: {"name", "tver"（番組のページ）, "spotify"（番組のページ）, "youtube"（チャンネルのページ）}}。
    tver は tver.py が、見つけたら足す。ほかは手で書く"""
    if not os.path.exists(PROGRAMS_PATH):
        return {}
    with open(PROGRAMS_PATH, encoding="utf-8") as f:
        return (json.load(f) or {}).get("programs") or {}


SOURCES_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "manual", "sources.json")


def load_sources():
    """番組ごとの、手で書いた行き先。[{"name", "match"（番組名に含まれる言葉）, "spotify"（番組のページ）, "radiko_podcast", "youtube"（チャンネルのページ）}]"""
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
            if _fixed(rk, sid, it_prog) is not None or _skipped(rk, sid, it_prog, it["date"]) is not None:
                continue
            p = rk.lookup(sid, ft, it_prog)
            if p and not p.get("ts_ng"):
                season = rk.season_url(sid, p)
                if season and not skip_page:
                    pages.setdefault(season, sid)
                frees.setdefault(radiko.timefree_url(sid, p["ft"]), sid)
                if ready is not None:
                    ready[radiko.timefree_url(sid, p["ft"])] = radiko.ready_at(p, p["ft"])
    extra = {}
    for sid, delay in _extras(rk, x_prog := split_station("RADIO", hpwatch.text_of(x.get("title")).strip())[1]):   # 手で足した局（公式の予定に無い、遅れ局など）。公式の放送から delay 日あとの回
        if any(sid in rk.station_ids(hpwatch.text_of(it.get("title")).strip()) for it in items):
            continue
        p = rk.near_airing(sid, x_prog, ft, delay)
        if p and not p.get("ts_ng"):
            season = rk.season_url(sid, p)
            if season and not skip_page:
                pages.setdefault(season, sid)
            extra[radiko.timefree_url(sid, p["ft"])] = sid
            if ready is not None:
                ready[radiko.timefree_url(sid, p["ft"])] = radiko.ready_at(p, p["ft"])
    out = [("radiko（番組ページ）" if len(pages) == 1 else f"radiko（番組ページ・{rk.name(sid)}）", url) for url, sid in pages.items()]
    if timefree:
        out += [(f"radiko（{rk.name(sid)}）", url) for url, sid in frees.items()]
        out += [(f"radiko（{rk.name(sid)}）{FIX_MARK}公式に無い局", url) for url, sid in extra.items()]
    return out


def skip_marks(items, rk):
    """今日の予定の行に出す、お休みの訂正の目印 [文字]。手で訂正した、公式の予定にはあるが放送しない局"""
    out = []
    for it in items:
        title = hpwatch.text_of(it.get("title")).strip()
        prog = split_station("RADIO", title)[1]
        for sid in (rk.station_ids(title) if it.get("category") == "RADIO" and getattr(rk, "skipped", None) else []):
            f = rk.skipped(sid, prog, it.get("date"))
            if f is not None:
                out.append(f"{FIX_MARK}{rk.name(sid)}: " + ("この回はお休み" if f.get("date") else "放送していません"))
    return list(dict.fromkeys(out))
