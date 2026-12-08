"""radiko の局と番組表（RSS の MEDIA で、ラジオにタイムフリーのリンクを付けるため）

- 局: 公式スケジュールのタイトル「ラジオ日本/ラジオ関西「番組名」」の局名から radiko の局IDを引く
- 番組表: 局ごとの週間番組表（前後1週間ほど）で、その時刻の番組の開始時刻とタイムフリー可否を見る
- 地域: 都道府県ごとの局一覧（47本）から、その局を無料で聴ける範囲を出す
  番組表の範囲外（1週間より先）は、公式の時刻でそのままリンクを作る（公式の時刻は番組の開始と一致していた）
"""
import datetime as dt
import json
import os
import re
import sys
import time
import unicodedata
import urllib.request
import xml.etree.ElementTree as ET

UA = "Mozilla/5.0 (hp-watch; personal schedule rss)"
# 番組のページ（/r_seasons/…）の URL は、スマホ向けのエピソードのページ（/mobile/events/番組表のID）の中にある。PC 向けの UA だと入っていない
MOBILE_UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 16_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.0 Mobile/15E148 Safari/604.1"
TIMEFREE_MARGIN = dt.timedelta(minutes=30)   # 番組の終了から、この時間がたてば、確実にタイムフリーで聴ける、とみなす（今日の予定のページが、それまで、タイムフリーを隠す）
SEASON_RETRY_DAYS = 7     # 番組のページが無かった番組を、探し直すまでの日数
SEASON_MAX_FETCH = 200    # 1回の作り直しで、エピソードのページを取りに行く数の上限（新しい番組のぶんだけ取るので、ふだんは数件）
PART = re.compile(r"\s*[(（]\d+[)）]\s*$")   # 長時間の番組の「題名 (1)」「題名 (2)」

PREFS = ("北海道 青森 岩手 宮城 秋田 山形 福島 茨城 栃木 群馬 埼玉 千葉 東京 神奈川 新潟 富山 石川 福井 山梨 長野 岐阜 "
         "静岡 愛知 三重 滋賀 京都 大阪 兵庫 奈良 和歌山 鳥取 島根 岡山 広島 山口 徳島 香川 愛媛 高知 福岡 佐賀 長崎 "
         "熊本 大分 宮崎 鹿児島 沖縄").split()

# 無料で聴ける範囲をまとめて書くときの名前（都道府県の集合がちょうど一致したときだけ使う）
REGIONS = {
    "関東": {"茨城", "栃木", "群馬", "埼玉", "千葉", "東京", "神奈川"},
    "関西": {"滋賀", "京都", "大阪", "兵庫", "奈良", "和歌山"},
    "東海": {"岐阜", "愛知", "三重"},
}

# 公式の局名と radiko の局名が違うもの（文字の幅・空白をそろえても合わないものだけ）
ALIAS = {
    "ぎふチャン": "GBS",
    "九州朝日放送": "KBC",
    "東海ラジオ": "TOKAIRADIO",
    "熊本放送": "RKK",
    "RCC中国放送": "RCC",
    "ABC朝日放送": "ABC",
    "RABラジオ": "RAB",
    "YBCラジオ": "YBC",
    "FM岩手": "FMI",
    "エフエム石川": "HELLOFIVE",
    "ラジオNIKKEI": "RN1",  # 第1と第2がある。ふつうは第1
    "BSS山陰放送": "BSS",
    "FM山形": "RFM",
    # 公式は「○○放送」、radiko は「MROラジオ」「IBCラジオ」のように、局の略称で出している局
    "北陸放送": "MRO",
    "南日本放送": "MBC",
    "岩手放送": "IBC",
    "静岡放送": "SBS",
    "山陰放送": "BSS",
    "新潟放送": "BSN",
    "BSN新潟放送": "BSN",
    "岐阜放送": "GBS",
    "HBC北海道放送": "HBC",
    "NHK-FM": "JOAK-FM",  # NHK は地域ごとに別の局。FM は全国同じ番組なので、東京
    # 公式の局名の書き方が、同じ局でも、いくつかある（「FM石川」と「エフエム石川」など）・radiko の名前と違う局。2026年11月の公式の予定から
    "FM石川": "HELLOFIVE",
    "FM大分": "FM_OITA",
    "FM香川": "FMKAGAWA",
    "FM新潟": "FMNIIGATA",
    "FM-NIIGATA": "FMNIIGATA",
    "FM佐賀": "FMS",
    "FM山陰": "FM-SANIN",
    "FM山口": "FMY",
    "FM青森": "AFB",
    "FM宮崎": "JOYFM",
    "FM熊本": "FMK",
    "FM福岡": "FMFUKUOKA",
    "エフエム福岡": "FMFUKUOKA",
    "エフエム岐阜": "FMGIFU",
    "ラブエフエム": "LOVEFM",
    "AIR-G’": "AIR-G",
    "IBC岩手放送": "IBC",
    "秋田放送": "ABS",
    "信越放送": "SBC",
    "大分放送": "OBS",
    "北日本放送": "KNB",
    "MRTラジオ": "MRT",
    "長崎放送": "NBC",
    "RKK 熊本放送": "RKK",
    "琉球放送": "RBC",
    "RBC琉球放送": "RBC",
    "山陽放送": "RSK",
    "KBS京都放送": "KBS",
    "福井放送": "FBC",
    "tbc東北放送": "TBC",
    "NHK広島": "JOFK",  # NHK AM(広島)
}


def _get(url, ua=UA):
    req = urllib.request.Request(url, headers={"User-Agent": ua})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


ZERO_WIDTH = re.compile("[\u200b\u200c\u200d\u2060\ufeff]")  # 公式の局名に混ざる、見えない文字（空白としては扱われない）


def norm(s):
    return re.sub(r"\s", "", ZERO_WIDTH.sub("", unicodedata.normalize("NFKC", s or ""))).upper()


def ft_of(date, start):
    """公式の日付と "25:10" のような時刻から radiko の 20261121011000 を作る"""
    h, m = map(int, start.split(":"))
    t = dt.datetime.fromisoformat(date) + dt.timedelta(hours=h, minutes=m)
    return t.strftime("%Y%m%d%H%M%S")


class Radiko:
    def __init__(self, season_cache=None, fixes=None):
        self.official = {}                  # 公式の番組名 → その番組を放送するとされている局（lookup で確かめた局）。通知の候補から、除く
        self.mismatches = {}                # 番組表と合わなかった（公式の番組, 局）→ {"official": 公式の時刻, "radiko": 番組表の番組名}。通知に使う
        self._fixes = list(fixes or [])    # 公式の読み替え（manual/radio_fixes.json）。公式の局が間違っているとき、正しい局に読み替える
        self._season_path = season_cache   # 番組のページの記憶（state/radiko_seasons.json）。無ければ、記憶しない
        self._seasons = {}                 # 「局|番組名」→ {"id": 番組のページの番号（無ければ ""）, "at": 調べた日}
        self._seasons_dirty = False
        self._season_fetches = 0
        if season_cache and os.path.exists(season_cache):
            try:
                with open(season_cache, encoding="utf-8") as f:
                    self._seasons = json.load(f)
            except Exception as e:
                print(f"warn: radiko の番組のページの記憶が読めない: {e}", file=sys.stderr)
        self._stations = None  # id -> {"name"}
        self._by_name = None
        self._weekly = {}
        self._free = None  # id -> [無料で聴ける都道府県]

    def _load_stations(self):
        if self._stations is not None:
            return
        self._stations, self._by_name = {}, {}
        try:
            root = ET.fromstring(_get("https://radiko.jp/v3/station/region/full.xml"))
        except Exception as e:
            print(f"warn: radiko の局一覧: {e}", file=sys.stderr)
            return
        for s in root.iter("station"):
            sid = s.findtext("id")
            # 表示用。ＨＢＣラジオ → HBCラジオ、全角の空白 → 半角
            self._stations[sid] = {"name": unicodedata.normalize("NFKC", s.findtext("name") or sid)}
            for n in (s.findtext("name"), s.findtext("ascii_name")):
                if n:
                    self._by_name[norm(n)] = sid

    def station_ids(self, title):
        """「ラジオ日本/ラジオ関西「番組名」」→ ["JORF", "CRK"]。わからない局は飛ばす"""
        self._load_stations()
        head = title.split("「", 1)[0] if "「" in title else ""
        ids = []
        for part in re.split(r"[/／]", head):
            part = ZERO_WIDTH.sub("", part).strip()
            if not part:
                continue
            sid = ALIAS.get(part) or self._by_name.get(norm(part))
            if not sid:  # 「エフエム石川」と「HELLO FIVE エフエム石川」のような包含
                hits = {v for k, v in self._by_name.items() if norm(part) in k or k in norm(part)}
                sid = hits.pop() if len(hits) == 1 else None
            if sid:
                ids.append(sid)
        return ids

    def fixed(self, sid, prog):
        """公式の読み替え。公式が、この番組をこの局（sid）の放送としているが、間違っているとき、正しい局のリスト（[to, ...]）。読み替えが無ければ None。
        公式の局の放送には、リンクを付けない。正しい局の放送は、その局の番組表から探す（airings）"""
        for f in self._fixes:
            if f.get("kind", "replace") == "replace" and f.get("from") == sid and title_match(f.get("program"), prog) is True:
                return list(f.get("to") or [])
        return None

    def skipped(self, sid, prog, date):
        """その日（公式の日付）の、その局の放送が、お休み（date が無ければ、毎週。放送していない局）だと、手で訂正されているか（kind が skip で、局・番組・日付が合う）。あれば、その訂正（dict）、無ければ None"""
        for f in self._fixes:
            if f.get("kind") == "skip" and f.get("from") == sid and (not f.get("date") or f.get("date") == date) and title_match(f.get("program"), prog) is True:
                return f
        return None

    def extras(self, prog):
        """公式の予定に無いが、同じ番組を放送している局が、手で足されているか（kind が add）。[(局のID, 公式の放送から何日遅れか)]"""
        out = []
        for f in self._fixes:
            if f.get("kind") == "add" and title_match(f.get("program"), prog) is True:
                out += [(s, int(f.get("delay_days") or 0)) for s in f.get("to") or [] if s not in [o[0] for o in out]]
        return out

    def near_airing(self, sid, prog, ft, delay_days=0):
        """追加された局（遅れ局）の、公式の放送（ft）の回の放送。公式の放送から delay_days 日あと（前後 DELAY_SLACK_HOURS 時間。局によって時刻が違う）に、
        その局の番組表で、番組名が合う放送（タイムフリー可）のうち、いちばん近いもの。無ければ None"""
        t0 = dt.datetime.strptime(ft, "%Y%m%d%H%M%S") + dt.timedelta(days=delay_days)
        fmt = lambda t: t.strftime("%Y%m%d%H%M%S")
        w = dt.timedelta(hours=DELAY_SLACK_HOURS)
        c = self.airings(sid, prog, fmt(t0 - w), fmt(t0 + w))
        return min(c, key=lambda q: abs((dt.datetime.strptime(q["ft"], "%Y%m%d%H%M%S") - t0).total_seconds())) if c else None

    def airings(self, sid, prog, lo_ft, hi_ft):
        """その局の番組表で、番組名が合う放送（開始が lo_ft 以上 hi_ft 以下。タイムフリー可のもの）。公式の読み替えで、正しい局の放送を探すのに使う"""
        return [p for p in self._progs(sid)
                if lo_ft <= p["ft"] <= hi_ft and not p["ts_ng"] and title_match(prog, p["title"]) is True]

    def candidates(self, prog, exclude=(), exact=False):
        """公式の局では合わなかった番組を、ほかの全局の番組表から探す（通知に出す候補。自動では使わない）。
        exact=True: 番組名が、ほぼそのまま同じ番組だけ（same_program）。公式の局が合っているときの、遅れ局の探し直しに使う（誤りを減らす）。
        戻り値: [(局ID, 曜日（月〜日）, 開始 HH:MM, 件数, 番組表の番組名)]"""
        self._load_stations()
        out = []
        for sid in sorted(self._stations or {}):
            if sid in exclude or sid in self.official.get(prog, ()):   # 公式が、すでにその番組の局としているところは、出さない
                continue
            hits = [q for q in self._progs(sid) if not q["ts_ng"] and (same_program(prog, q["title"]) if exact else title_match(prog, q["title"], strict=True) is True)]
            if hits:
                t = dt.datetime.strptime(hits[0]["ft"], "%Y%m%d%H%M%S")
                out.append((sid, "月火水木金土日"[t.weekday()], t.strftime("%H:%M"), len(hits), hits[0]["title"]))
        return out

    def free_area(self, sid):
        """無料で聴ける範囲。radiko の都道府県ごとの局一覧（47本）から作る。取れなければ空"""
        if self._free is None:
            self._free = {}
            try:
                for i, pref in enumerate(PREFS, 1):
                    root = ET.fromstring(_get(f"https://radiko.jp/v3/station/list/JP{i}.xml"))
                    for s in root.iter("station"):
                        self._free.setdefault(s.findtext("id"), []).append(pref)
            except Exception as e:
                print(f"warn: radiko の地域ごとの局一覧: {e}", file=sys.stderr)
                self._free = {}
        prefs = self._free.get(sid) or []
        if not prefs:
            return ""
        if len(prefs) == len(PREFS):
            return "全国"
        for name, members in REGIONS.items():
            if set(prefs) == members:
                return name
        return "・".join(prefs)

    def name(self, sid):
        self._load_stations()
        return (self._stations.get(sid) or {}).get("name", sid)

    def _progs(self, sid):
        if sid not in self._weekly:
            try:
                root = ET.fromstring(_get(f"https://api.radiko.jp/program/v3/weekly/{sid}.xml"))
                self._weekly[sid] = [{
                    "ft": p.get("ft"), "to": p.get("to"), "title": p.findtext("title") or "", "id": p.get("id"),
                    "ts_ng": p.findtext("ts_in_ng") == "1",
                } for p in root.iter("prog")]
                self._weekly[sid].sort(key=lambda p: p["ft"])
            except Exception as e:
                print(f"warn: radiko の番組表 {sid}: {e}", file=sys.stderr)
                self._weekly[sid] = []
        return self._weekly[sid]

    def season_url(self, sid, p, today=None):
        """番組のページ（最新回を再生・過去の放送回の一覧。スマホでも PC でも、そのまま開く）の URL。無ければ None。
        p は lookup の結果。番組表の放送ごとの ID から、スマホ向けのエピソードのページを開き、中の /r_seasons/番号 を読む。
        「局＋番組名（(1)(2) の番号を除く）」ごとに記憶して、新しい番組のぶんだけ取りに行く。無かった番組は、SEASON_RETRY_DAYS 日あとに探し直す。
        取れなかった（通信の失敗）ときは、記憶せず、None（次の作り直しで、またやる）"""
        pid, title = (p or {}).get("id"), (p or {}).get("title")
        if not pid or not title:
            return None
        key = f"{sid}|{norm(PART.sub('', title))}"
        today = today or dt.date.today()
        e = self._seasons.get(key)
        if e:
            if e.get("id"):
                return season_page(e["id"])
            try:
                if (today - dt.date.fromisoformat(e.get("at") or "")).days < SEASON_RETRY_DAYS:
                    return None
            except ValueError:
                pass
        if self._season_fetches >= SEASON_MAX_FETCH:
            return None
        self._season_fetches += 1
        try:
            html = _get(f"https://radiko.jp/mobile/events/{pid}", MOBILE_UA).decode("utf-8", "replace")
        except Exception as ex:
            print(f"warn: radiko のエピソードのページ {pid}: {ex}", file=sys.stderr)
            return None
        time.sleep(0.1)
        m = re.search(r"/r_seasons/(\d+)", html)
        self._seasons[key] = {"id": m.group(1) if m else "", "at": today.isoformat()}
        self._seasons_dirty = True
        return season_page(m.group(1)) if m else None

    def save_seasons(self):
        """番組のページの記憶を書く（変わったときだけ）"""
        if not self._season_path or not self._seasons_dirty:
            return False
        os.makedirs(os.path.dirname(self._season_path) or ".", exist_ok=True)
        with open(self._season_path, "w", encoding="utf-8") as f:
            f.write(json.dumps(self._seasons, ensure_ascii=False, indent=1, sort_keys=True) + "\n")
        self._seasons_dirty = False
        return True

    def lookup(self, sid, ft, prog=None):
        """その時刻の番組を番組表で探す。prog（公式の番組名）があれば、番組表の番組名と合うかを確かめる:
        合う番組でなければ（公式の時刻が、1時間ずれているなど）、前後 SHIFT_HOURS 時間の中で、番組名が合う番組を探して、それを使う。
        見つからなければ、違う番組にリンクを付けないよう、None（リンクなし）にする。ただし、番組名の書き方が違うだけに見えるとき
        （片方が英字だけ、など。確かめられないとき）は、そのまま使う。
        戻り値: {"ft", "title", "ts_ng", "corner"}（corner: 公式の時刻が番組の途中）
               None（番組表の範囲内なのに番組が無い・番組名が合わない＝リンクを付けない）
               {"ft": ft, "unchecked": True}（番組表の範囲外・取れない＝公式の時刻のまま）"""
        p = self._lookup(sid, ft)
        if prog:
            self.official.setdefault(prog, set()).add(sid)
        if not prog or not p or p.get("unchecked"):
            return p
        m = title_match(prog, p["title"])
        if m is True:
            return p
        t0 = dt.datetime.strptime(ft, "%Y%m%d%H%M%S")
        best = None
        for q in self._progs(sid):
            d = abs((dt.datetime.strptime(q["ft"], "%Y%m%d%H%M%S") - t0).total_seconds())
            if d <= SHIFT_HOURS * 3600 and title_match(prog, q["title"]) is True and (best is None or d < best[0]):
                best = (d, q)
        if best:
            q = best[1]
            return {"ft": q["ft"], "to": q["to"], "title": q["title"], "id": q["id"], "ts_ng": q["ts_ng"], "corner": False}
        if m is None:
            return p   # 書き方が違うだけかもしれない（片方が英字だけ）。近くに合う番組も無いので、そのまま使う
        self.mismatches.setdefault((prog, sid), {"official": ft, "radiko": p["title"]})
        print(f"warn: radiko の番組表と合わない: {sid} {ft[4:8]} {ft[8:12]} 公式「{prog}」／radiko「{p['title']}」（リンクなし）", file=sys.stderr)
        return None

    def _lookup(self, sid, ft):
        """（番組名を確かめない lookup）その時刻の番組を番組表で探す。
        戻り値: {"ft", "title", "ts_ng", "corner"}（corner: 公式の時刻が番組の途中）
               None（番組表の範囲内なのに番組が無い＝リンクを付けない）
               {"ft": ft, "unchecked": True}（番組表の範囲外・取れない＝公式の時刻のまま）"""
        progs = self._progs(sid)
        if not progs or not (progs[0]["ft"] <= ft < progs[-1]["to"]):
            return {"ft": ft, "unchecked": True}
        for p in progs:
            if p["ft"] <= ft < p["to"]:
                return {"ft": p["ft"], "to": p["to"], "title": p["title"], "id": p["id"], "ts_ng": p["ts_ng"], "corner": p["ft"] != ft}
        return None


DELAY_SLACK_HOURS = 12   # 追加した局（遅れ局）の放送が、公式の時刻から、遅れの日数のあと、何時間までずれていてよいか
SHIFT_HOURS = 2   # 公式の時刻が、番組表とずれているとき（1時間間違っている、など）に、番組を探す前後の時間


def _fold(s):
    """番組名をそろえる（全角半角・大文字小文字・ひらがな／カタカナ・異体字・記号と空白を除く）"""
    s = unicodedata.normalize("NFKC", s or "").lower().replace("﨑", "崎").replace("髙", "高").replace("櫻", "桜")
    s = "".join(chr(ord(c) + 96) if "ぁ" <= c <= "ゖ" else c for c in s)   # ひらがな → カタカナ
    return re.sub(r"[^0-9a-zァ-ヺー一-龥]", "", s)


def title_match(official, radiko_title, strict=False):
    """公式の番組名と、radiko の番組名が、同じ番組か。True（合う）／False（違う番組）／None（確かめられない。片方が英字だけで、書き方が違うだけかもしれない）。
    合う: 片方がもう片方を含む・共通の部分が4文字以上かつ短いほうの半分以上（短い名前は、6割以上）"""
    a, b = _fold(PART.sub("", radiko_title or "")), _fold(official)
    if not a or not b:
        return None
    if (a in b or b in a) and (not strict or min(len(a), len(b)) >= 4):   # strict（他の局の候補）: 短い名前（「ラジ＋」→「ラジ」など）が、長い名前の一部に入っているだけでは、同じ番組にしない
        return True
    from difflib import SequenceMatcher
    n = SequenceMatcher(None, a, b).find_longest_match(0, len(a), 0, len(b)).size
    m = min(len(a), len(b))
    if strict:   # 他の局を探す候補用: 短い共通部分だけ（「ラジオ」など）の、違う番組を出さない。ほぼ全体が合うときだけ
        return True if n >= max(4, m * 0.8) else (None if (a.isascii() != b.isascii()) else False)
    if n >= max(4, m * 0.5) or (m <= 5 and n >= m * 0.6):
        return True
    ascii_ = lambda x: re.fullmatch(r"[0-9a-z]*", x) is not None
    return None if ascii_(a) != ascii_(b) else False


def same_program(official, radiko_title):
    """公式の番組名と、radiko の番組名が、ほぼそのまま同じ番組か（そろえたあとで、同じ・または、公式の名前の前後に、2文字までの飾りが付くだけ）。
    title_match より、ずっと厳しい（短い名前が、別の番組の名前の一部に入っているだけのものを、同じにしない）。4文字より短い名前は、同じ名前だけ"""
    a, b = _fold(PART.sub("", radiko_title or "")), _fold(official)
    if not a or not b:
        return False
    return a == b or (len(b) >= 4 and b in a and len(a) - len(b) <= 2)


def ready_at(p, ft):
    """タイムフリーで確実に聴けるようになる時刻（日本時間の ISO）。番組の終了 ＋ TIMEFREE_MARGIN。
    番組表の外で終了が分からないときは、開始の1時間後を終了とみなす"""
    end = (p or {}).get("to")
    t = dt.datetime.strptime(end or ft, "%Y%m%d%H%M%S") + (dt.timedelta() if end else dt.timedelta(hours=1)) + TIMEFREE_MARGIN
    return t.strftime("%Y-%m-%dT%H:%M:%S+09:00")


def season_page(season_id):
    return f"https://radiko.jp/r_seasons/{season_id}"


def timefree_url(sid, ft):
    """タイムフリーのリンク。radiko の「シェア」用の URL（PC のブラウザでは再生ページ、スマホでは、その番組のページが開く）。
    昔の形（#!/ts/局/日時）は、スマホだと、スマホ版のトップに飛ばされた"""
    return f"https://radiko.jp/share/?sid={sid}&t={ft}"


