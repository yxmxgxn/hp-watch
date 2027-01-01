"""毎週の番組の取り出しと、最初から入れておくリンクの確かめ（ネットワークなし）。  python3 tests/test_weekly.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # リポジトリの直下（rss.py など）を読めるように
import json
import os
import re
import tempfile

import links
import pages
import rss

ok = 0


def check(cond, msg):
    global ok
    if not cond:
        raise SystemExit(f"NG: {msg}")
    ok += 1
    print("ok:", msg)


def item(title, cat, date, label="", start="24:00"):
    return {"category": cat, "date": date, "title": {"content": title}, "schedule": {"start": start, "label": label}, "link": {"link": ""}}


tv_weekly = item("テレビ東京系「Hello! Music Lab。」", "TV", "2026-11-23", "毎週月曜日", "25:00")
tv_single = item("日本テレビ「ベストアーティスト2026」", "TV", "2026-11-28", "", "16:00")
mag_monthly = item("東京ニュース通信社「B.L.T.」連載「ハロラボ!!」", "MAGAZINE", "2026-11-28", "毎月28日", "")
other = item("イベント", "EVENT", "2026-11-23", "毎週月曜日")
xs = [tv_weekly, tv_single, mag_monthly, other]
check([x["title"]["content"] for x in rss.weekly_candidates(xs, {})] == [tv_weekly["title"]["content"], mag_monthly["title"]["content"]], "毎週・毎月の番組を取り出す（単発・MEDIA 以外は入らない）")
check([x["title"]["content"] for x in rss.media_candidates(xs, {})] == [tv_single["title"]["content"]], "MEDIA には、単発だけ（毎週は入らない）")

# 同じ予定は、MEDIA と同じ形の guid になる（手で入れた分・自動の分と同じ仕組みで結べる）
check(rss.media_keys(tv_weekly)[0].startswith("h") and len(rss.media_keys(tv_weekly)[0]) == 17, "予定のキーは h + 16文字")


class FakeRk:
    def station_ids(self, title):
        return ["TBS"] if "TBSラジオ" in title else []

    def name(self, sid):
        return "TBSラジオ"


radio = item("TBSラジオ「Music Palette♪」", "RADIO", "2026-11-22", "毎週日曜日", "04:00")
progs = {rss.program_key("TV", "Hello! Music Lab。"): {"name": "Hello! Music Lab。", "tver": "https://tver.jp/search/x"},
         rss.program_key("RADIO", "Music Palette♪"): {"name": "Music Palette♪", "spotify": "https://open.spotify.com/show/abc"}}
sl = rss.standing_links("RADIO", "Music Palette♪", [radio], FakeRk(), progs)
check(not any("生放送" in n or "#!/live" in u for n, u in sl), "生放送（テレビ・ラジオ）のリンクは、付けない")
import radiko as _radiko
check(_radiko.timefree_url("IBC", "20261126163000") == "https://radiko.jp/share/?sid=IBC&t=20261126163000", "radiko のタイムフリーは、シェア用の URL（スマホでも、その番組のページに着く）")
check(("Spotify（全エピソード）", "https://open.spotify.com/show/abc") in sl, "Spotify の番組は、ポッドキャストとは別の欄で、最初から入れる")
check(rss.standing_links("TV", "Hello! Music Lab。", [tv_weekly], FakeRk(), progs) == [("TVer（番組）", "https://tver.jp/search/x")], "テレビは、TVer にある番組だけ、番組のページを入れる")
check(rss.standing_links("TV", "NHKの番組", [tv_weekly], FakeRk(), progs) == [], "TVer に無い番組には、何も入れない")
check(rss.standing_links("MAGAZINE", "B.L.T.", [mag_monthly], FakeRk(), progs) == [], "雑誌には、何も入れない")

# 手で入れた radiko の番組のページ（programs.json の radiko）: ラジオにだけ付く。あれば、自動で引いた番組のページは出さない
progs_rk = {rss.program_key("RADIO", "Music Palette♪"): {"name": "Music Palette♪", "radiko": "https://radiko.jp/r_seasons/4321"},
            rss.program_key("TV", "Hello! Music Lab。"): {"name": "Hello! Music Lab。", "radiko": "https://radiko.jp/r_seasons/9"}}
check(("radiko（番組ページ）", "https://radiko.jp/r_seasons/4321") in rss.standing_links("RADIO", "Music Palette♪", [radio], FakeRk(), progs_rk), "ラジオの番組に、手で入れた radiko の番組のページが付く")
check(rss.standing_links("TV", "Hello! Music Lab。", [tv_weekly], FakeRk(), progs_rk) == [], "テレビには、radiko の番組のページは付かない")
check(rss.has_radiko_page("RADIO", "Music Palette♪", progs_rk) and not rss.has_radiko_page("RADIO", "別の番組", progs_rk) and not rss.has_radiko_page("TV", "Hello! Music Lab。", progs_rk) and not rss.has_radiko_page("RADIO", "x", None), "手で入れた radiko の番組のページがあるか（あれば、自動の分は出さない）")

# 番組のリンクを入れる番組の一覧（テレビ・ラジオ。今日の前後。毎週も単発も）
import datetime as _dt
rss.PROGRAM_LIST.clear()
rss.collect_programs([tv_weekly, tv_single, radio, mag_monthly, other, item("TBSラジオ「遠い番組」", "RADIO", "2026-09-01")], _dt.datetime(2026, 11, 25, 12, 0))
check(sorted(p["name"] for p in rss.PROGRAM_LIST.values()) == ["Hello! Music Lab。", "Music Palette♪", "ベストアーティスト2026"], "番組の一覧: テレビ・ラジオの、今日の前後の番組（雑誌・イベント・遠い日付は入らない）")
check(rss.program_key("TV", "Hello! Music Lab。") in rss.PROGRAM_LIST and rss.PROGRAM_LIST[rss.program_key("TV", "Hello! Music Lab。")]["cat"] == "TV", "番組の一覧: キーは、programs.json と同じ")


# いま見られる・聴けるもの（/now/）
class NowRk:
    def station_ids(self, title):
        return ["TBS", "IBC"] if "ラジオ" in title else []
    def name(self, sid):
        return {"TBS": "TBSラジオ", "IBC": "IBCラジオ"}[sid]
    def free_area(self, sid):
        return {"TBS": "関東", "IBC": "岩手"}[sid]
    def lookup(self, sid, ft, prog=None):
        return {"ft": ft, "to": ft, "title": "t", "id": "1", "ts_ng": False, "corner": False}
    def season_url(self, sid, p):
        return "https://radiko.jp/r_seasons/777"
_now = _dt.datetime(2026, 12, 2, 12, 0)
rss.NOW_TV.clear(); rss.NOW_RADIO.clear()
nr_new = item("TBSラジオ「毎週ラジオ」", "RADIO", "2026-12-01", "毎週火曜日", "21:00")
nr_new["tags"] = ["つばきファクトリー：浅倉樹々", "BEYOOOOONDS"]
nr_old = item("TBSラジオ「毎週ラジオ」", "RADIO", "2026-11-26", "毎週木曜日", "21:00")
nr_exp = item("TBSラジオ「期限切れ」", "RADIO", "2026-11-20", "", "21:00")
nr_single = item("TBSラジオ「単発ラジオ」", "RADIO", "2026-11-30", "", "10:00")
ntv = item("テレビ東京系「Hello! Music Lab。」", "TV", "2026-12-01", "毎週月曜日", "25:00")
ntv_none = item("日本テレビ「リンク無し」", "TV", "2026-12-01", "", "16:00")
guid_tv = f"hp-media-{rss.media_keys(ntv)[0]}"
mnl = {guid_tv: {"links": [{"label": "TVer", "url": "https://tver.jp/episodes/abc", "ep": {"date": "2026-11-30", "title": "回の題名"}}]}}
rss.collect_now("hp", [nr_new, nr_old, nr_exp, nr_single, ntv, ntv_none], {}, _now, NowRk(), mnl, {})
check(len(rss.NOW_TV) == 1 and rss.NOW_TV[0]["url"].endswith("abc"), "いま見られる: TVer は、自動で入った回ごとのリンクがある予定だけ")
check({r["air"] for r in rss.NOW_RADIO} == {"2026-12-01", "2026-11-26", "2026-11-30"}, "いま見られる: ラジオは、放送から7日以内のタイムフリーだけ（期限切れは入らない）")
rss.collect_now("jproom", [nr_single], {}, _now, NowRk(), {}, {})   # ほかのサイトの分は、混ざらない
html_now = rss.now_page("hp", _now)
html_jp = rss.now_page("jproom", _now)
check("毎週ラジオ（つばきファクトリー：浅倉樹々・BEYOOOOONDS）" in html_now, "いま見られる: 番組名の後ろに、出演者（A・B）が付く")
check(html_now.count("単発ラジオ") == 1 and html_jp.count("単発ラジオ") == 1 and "毎週ラジオ" not in html_jp, "いま見られる: サイトごとに分ける（同じ番組が両方にあれば、それぞれに出る。ほかのサイトの分は混ざらない）")
check("Hello! Music Lab。" in html_now and "TVer 11/30(月)放送分" in html_now and "回の題名" in html_now, "いま見られる: TVer の回（放送日・題名）が出る")
weekly_block = html_now.split("毎週ラジオ")[1].split("</li>")[0]
check(html_now.count("毎週ラジオ") == 1 and "12/1(火)" in weekly_block and "11/26(木)" not in weekly_block, "いま見られる: 毎週のラジオは、局ごとに、いちばん新しい放送だけ")
# 毎週のラジオ: 最新の回がまだ聴けない（放送の前・終わって30分たたない）あいだは、聴けるいちばん新しい回も残す（リンクは、聴けるまでブラウザが隠す）
rss.NOW_TV.clear(); rss.NOW_RADIO.clear()
nw_old = item("TBSラジオ「夜の毎週」", "RADIO", "2026-11-25", "毎週水曜日", "21:00")
nw_mid = item("TBSラジオ「夜の毎週」", "RADIO", "2026-11-18", "毎週水曜日", "21:00")
nw_new = item("TBSラジオ「夜の毎週」", "RADIO", "2026-12-02", "毎週水曜日", "24:00")   # 12/3 0:00 の放送。_now（12/2 12:00）では、まだ聴けない
rss.collect_now("hp", [nw_old, nw_mid, nw_new], {}, _now, NowRk(), {}, {})
_wb = rss.now_page("hp", _now).split("夜の毎週")[1].split("</li>")[0]
check("12/2(水)" in _wb and "11/25(水)" in _wb and "11/18(水)" not in _wb, "いま見られる: 毎週のラジオは、最新の回がまだ聴けないあいだ、聴ける最新の回も残す（その前の回は出さない）")
_later = _dt.datetime(2026, 12, 3, 2, 0)
rss.NOW_RADIO.clear(); rss.collect_now("hp", [nw_old, nw_mid, nw_new], {}, _later, NowRk(), {}, {})
_wb2 = rss.now_page("hp", _later).split("夜の毎週")[1].split("</li>")[0]
check("12/2(水)" in _wb2 and "11/25(水)" not in _wb2, "いま見られる: 最新の回が聴けるようになったら、その回だけ")
rss.NOW_TV.clear(); rss.NOW_RADIO.clear()
rss.collect_now("hp", [nr_new, nr_old, nr_exp, nr_single, ntv, ntv_none], {}, _now, NowRk(), mnl, {})   # 元の状態に戻す
check(html_now.count("data-from=") == 4 and "data-until=" in html_now, "いま見られる: タイムフリーに、聴ける時刻・期限をつける（ブラウザが隠す）")
check("radiko（番組ページ）" in html_now and "r_seasons/777" in html_now and "無料で聴けるのは関東" in html_now, "いま見られる: 番組のページと、無料で聴けるエリアが出る")
check("リンク無し" not in html_now, "いま見られる: TVer のリンクが無い番組は出さない")
rss.NOW_TV.clear(); rss.NOW_RADIO.clear()


# アップフロント: ハロプロ関係の人（名簿）が出る予定だけ
import selectable as _sel
_pm = {"1": ("ai_takahashi", "高橋愛", "person"), "2": ("hasegawa_moemi", "長谷川萌美", "person"), "3": ("jyoujyougundan", "上々軍団", "group")}
_ro = {_sel.compact_name("高橋愛")}
check(rss.hello_related({"membersSearch": [1]}, _pm, _ro) and rss.hello_related({"artistsSearch": [3], "membersSearch": [2, 1]}, _pm, _ro), "ハロプロ関係: 名簿の人が1人でも出れば、入れる")
check(not rss.hello_related({"membersSearch": [2]}, _pm, _ro) and not rss.hello_related({"artistsSearch": [3]}, _pm, _ro) and not rss.hello_related({}, _pm, _ro), "ハロプロ関係: 名簿に無い人だけ・誰も付いていない予定は、入れない")


# 選んで作る RSS: サイトと種類の並び順（ハロプロ → JPROOM → アップフロント → ハロプロFC → M-line → ハロショ → アメブロ → YouTube。お知らせ → スケジュール）
_ord = _sel.ordered_sources([{"site": s, "kind": k} for s, k in [("youtube", "video"), ("ameblo", "blog"), ("helloproject", "schedule"), ("up-front-create", "news"), ("helloproject", "news"), ("helloshop", "news"), ("upfc-m-line", "news"), ("upfc-helloproject", "news"), ("jp-r", "news")]])
check([(s["site"], s["kind"]) for s in _ord] == [("helloproject", "news"), ("helloproject", "schedule"), ("jp-r", "news"), ("up-front-create", "news"), ("upfc-helloproject", "news"), ("upfc-m-line", "news"), ("helloshop", "news"), ("ameblo", "blog"), ("youtube", "video")], "選ぶ画面の並び順")

# トップページ・選んで作る RSS: 公式の厳密な名前と、公式の URL
import selectable as _sel
_feeds = [{"site": s, "kind": k, "name": "x", "url": f"https://e.example/{s}/{k}.xml"} for s in ("hp", "jproom", "upfront") for k in ("news", "media", "today")]
_feeds += [{"site": s, "kind": "news", "name": "x", "url": f"https://e.example/{s}.xml", "part": "category"} for s in rss.FC_SITES]
_idx = rss.index_html(_feeds, _dt.datetime(2026, 12, 2, 12, 0), [])
for _name in ("ハロー！プロジェクト お知らせ", "ハロー！プロジェクト MEDIA", "J.P ROOM お知らせ", "アップフロントクリエイト お知らせ", "Hello! Projectオフィシャルファンクラブ ファンクラブニュース", "M-line clubオフィシャルファンクラブ ファンクラブニュース", "ハロー！プロジェクト オフィシャルショップ"):
    check(f"<summary>{_name}" in _idx, f"トップページ: 『{_name}』の見出し")
for _u in ("https://helloproject.com/news/", "https://helloproject.com/schedule/", "https://www.jp-r.co.jp/", "https://up-front-create.com/", "https://www.upfc.jp/helloproject/news_list.php", "https://www.upfc.jp/m-line/news_list.php", "https://www.helloshop.info/"):
    check(f'<a href="{_u}">' in _idx, f"トップページ: 公式の URL {_u}")
check("<summary>ハロプロ お知らせ" not in _idx and "<summary>JPROOM" not in _idx, "トップページ: 略称は使わない")
check(rss.SITES["hp"]["official"] == "ハロー！プロジェクト" and rss.FC_SITES["mline"]["official"] == "M-line clubオフィシャルファンクラブ", "選んで作る RSS: 厳密な名前")
check("it.slice(0,10)" in _sel.PAGE and "it.slice(0,5)" not in _sel.PAGE, "選んで作る RSS: できたURLの確認は、10件")


# 今日の予定 ⇄ いま見られる・聴けるもの: サイトごとに、相互にリンクする。トップページは、どちらにもリンクする
for _s in ("hp", "jproom"):
    rss.TODAY_PAGES[_s] = [{"date": "2026-12-02", "offset": 0, "title": "t", "html": "<ul></ul>"}]
check('href="/now/jproom/"' in rss.today_page("jproom", _now) and 'href="/now/"' in rss.today_page("hp", _now), "今日の予定: 同じサイトの『いま見られる・聴けるもの』へのリンク")
check('href="/today/jproom/"' in rss.now_page("jproom", _now) and 'href="/today/"' in rss.now_page("hp", _now), "いま見られる・聴けるもの: 同じサイトの『今日の予定』へのリンク")
check('href="today/"' in _idx and 'href="now/"' in _idx, "トップページ: 今日の予定と、いま見られる・聴けるものへのリンク")


# radiko の番組名の確認（公式の時刻が1時間ずれていて、違う番組に結ばれるのを防ぐ）
import radiko as _rk
_tm = _rk.title_match
check(_tm("PASSAGE", "Happy Our Party!") is False and _tm("アンジュルムステーション1422", "ＦＲＵＩＴＳ　ＺＩＰＰＥＲ　月足天音  「あまねきのねえ、聞いて？」（仮）") is False, "radiko の番組名: 違う番組は、違うと分かる")
check(_tm("杉作J太郎のファニーナイト」内「ハロー！プロジェクト つばきファクトリーの『Our Days for You』", "杉作Ｊ太郎のファニーナイト①") is True and _tm("推しマシ", "チュウモリ『推シマシ』") is True and _tm("あさcafé", "あさCafe") is True, "radiko の番組名: 全角半角・ひらがな／カタカナ・番号・飾りの違いは、同じ番組")
check(_tm("モーニング娘。'26のモーニング女学院～放課後ミーティング～", "モーニング娘。’26のモーニング女学院～放課後ミーティング～ 小田さくら 卒業スペシャル") is True and _tm("ボンソワ モンシュエル〜山﨑愛生のメイボンソワ〜", "モーニング娘。’２６　山崎愛生のメイボンソワ") is True, "radiko の番組名: 副題・異体字の違いは、同じ番組")
check(_tm("MUSIC GARDEN", "オールナイトニッポン MUSIC 10") is not True and _tm("アーティストフラッシュ", "ARTIST FLASH") is None and _tm("HELLO FIVE BOX", "ハローファイブBOX") is None, "radiko の番組名: 英字だけ・書き方が違うだけのものは、確かめられない（None）。MUSIC だけが同じでは、同じ番組にしない")
class _P:
    def __init__(s, rows): s.rows = rows
class _Rk(_rk.Radiko):
    def __init__(self, rows): super().__init__(None); self._weekly = {"X": rows}
_rows = [{"ft": "20261126150000", "to": "20261126160000", "title": "PASSAGE", "id": "1", "ts_ng": False},
         {"ft": "20261126160000", "to": "20261126170000", "title": "Happy Our Party!", "id": "2", "ts_ng": False},
         {"ft": "20261126170000", "to": "20261126180000", "title": "ニュース", "id": "3", "ts_ng": False}]
_r = _Rk(_rows)
_got = _r.lookup("X", "20261126160000", "PASSAGE")
check(_got and _got["title"] == "PASSAGE" and _got["ft"] == "20261126150000", "radiko の番組表: 公式の時刻が1時間ずれていたら、番組名が合う番組（15:00）を使う")
check(_r.lookup("X", "20261126170000", "アンジュルムステーション1422") is None, "radiko の番組表: 近くに合う番組が無く、違う番組だと分かれば、リンクなし")
check(_r.lookup("X", "20261126160000")["title"] == "Happy Our Party!", "radiko の番組表: 番組名を渡さなければ、これまでどおり（その時刻の番組）")


# いま見られる・聴けるもの: グループごとの静的なページ（ハロプロだけ）
rss.NOW_TV.clear(); rss.NOW_RADIO.clear(); rss.NOW_GROUPS.clear()
_profs = {"1": {"nameJa": "アンジュルム", "slug": "angerme", "type": "group"}, "2": {"nameJa": "つばきファクトリー", "slug": "tsubaki", "type": "group"}, "3": {"nameJa": "伊勢鈴蘭", "slug": "ise", "type": "member"}}
_ga = item("TBSラジオ「アンジュルムのラジオ」", "RADIO", "2026-12-01", "毎週火曜日", "21:00"); _ga["artistsSearch"] = [1]; _ga["membersSearch"] = [3]
_gb = item("TBSラジオ「つばきのラジオ」", "RADIO", "2026-12-01", "毎週火曜日", "22:00"); _gb["artistsSearch"] = [2]
rss.collect_now("hp", [_ga, _gb], _profs, _now, NowRk(), {}, {})
_all, _ang = rss.now_page("hp", _now), rss.now_page("hp", _now, "angerme")
check("アンジュルムのラジオ" in _all and "つばきのラジオ" in _all and 'href="/now/group/angerme/"' in _all and 'href="/now/group/tsubaki/"' in _all, "いま見られる: ハロプロは、グループごとのページへのリンクが付く（出演のあるグループだけ）")
check("アンジュルムのラジオ" in _ang and "つばきのラジオ" not in _ang and "いま見られる・聴けるもの（ハロプロ・アンジュルム）" in _ang, "いま見られる: グループのページは、そのグループの番組だけ")
check('href="/now/group/' not in rss.now_page("jproom", _now), "いま見られる: ハロプロ以外は、グループごとには分けない")
check("伊勢鈴蘭" not in rss.NOW_GROUPS["hp"].values() and set(rss.NOW_GROUPS["hp"]) == {"angerme", "tsubaki"}, "いま見られる: グループだけ（メンバーは入れない）")
rss.NOW_TV.clear(); rss.NOW_RADIO.clear(); rss.NOW_GROUPS.clear()


class ShiftRk(NowRk):
    def lookup(self, sid, ft, prog=None):
        return {"ft": "20261201200000", "to": "20261201210000", "title": "x", "id": "1", "ts_ng": False, "corner": False}   # 公式は21:00、番組表は20:00
rss.NOW_TV.clear(); rss.NOW_RADIO.clear(); rss.NOW_GROUPS.clear()
rss.collect_now("hp", [item("TBSラジオ「ずれたラジオ」", "RADIO", "2026-12-01", "毎週火曜日", "21:00")], {}, _now, ShiftRk(), {}, {})
check(rss.NOW_RADIO and all(r["start"] == "20:00" and r["url"].endswith("t=20261201200000") for r in rss.NOW_RADIO), "いま見られる: 公式の時刻が番組表とずれていたら、番組表の開始の時刻（リンクも、その時刻）")
rss.NOW_TV.clear(); rss.NOW_RADIO.clear(); rss.NOW_GROUPS.clear()


# 公式の読み替え（公式の局が間違っている番組）
class FixRk(NowRk):
    def station_ids(self, title):
        return ["RKK"] if "ステーション" in title else ["TBS"]
    def name(self, sid):
        return {"RKK": "RKKラジオ", "KRY": "KRY山口放送", "TBS": "TBSラジオ"}[sid]
    def free_area(self, sid):
        return {"RKK": "熊本", "KRY": "山口", "TBS": "関東"}[sid]
    def lookup(self, sid, ft, prog=None):
        return None if sid == "RKK" else super().lookup(sid, ft, prog)   # 公式の局（RKK）の番組表には、無い
    def fixed(self, sid, prog):
        return ["KRY"] if sid == "RKK" and "ステーション" in prog else None
    def airings(self, sid, prog, lo, hi):
        return [{"ft": "20261127210000", "to": "20261127213000", "title": "ステーション", "id": "9", "ts_ng": False},
                {"ft": "20261204210000", "to": "20261204213000", "title": "ステーション", "id": "10", "ts_ng": False}]
rss.NOW_TV.clear(); rss.NOW_RADIO.clear(); rss.NOW_GROUPS.clear()
_fx = item("RKKラジオ「ステーション」", "RADIO", "2026-11-30", "毎週月曜日", "23:30")
rss.collect_now("hp", [_fx], {}, _now, FixRk(), {}, {})
check({(r["station"], r["start"]) for r in rss.NOW_RADIO} == {("KRY山口放送", "21:00")} and {r["air"] for r in rss.NOW_RADIO} == {"2026-11-27", "2026-12-04"}, "公式の読み替え: 公式の局（RKK）の放送は出さず、正しい局（KRY）の放送を、その局の番組表から出す（今日までの分）")
check(rss.radiko_link_list([_fx], FixRk()) == [] and rss.radiko_links(_fx, "RKKラジオ「ステーション」", "23:30", FixRk())[0] == [], "公式の読み替え: 公式の局の放送には、リンクを付けない（違う番組に結ばない）")
_rkf = _rk.Radiko(None, [{"program": "アンジュルムステーション1422", "from": "RKK", "to": ["KRY"]}])
check(_rkf.fixed("RKK", "アンジュルムステーション1422") == ["KRY"] and _rkf.fixed("KRY", "アンジュルムステーション1422") is None and _rkf.fixed("RKK", "別の番組") is None, "公式の読み替え: 番組名と公式の局が合うときだけ")
rss.NOW_TV.clear(); rss.NOW_RADIO.clear(); rss.NOW_GROUPS.clear()


# 手で訂正（お休み・局の追加）: 公式は KBS 12/11 22:30。今週だけ KBS はお休み、RNC（木曜 23:30）は、毎週の遅れ局として足す
class CorRk(_rk.Radiko):
    def __init__(self, fixes):
        super().__init__(None, fixes)
        self._stations = {"KBS": {"name": "KBS京都ラジオ"}, "RNC": {"name": "RNC西日本放送"}}
    def station_ids(self, title): return ["KBS"] if "KBS" in title else []
    def free_area(self, sid): return ""
    def _progs(self, sid):
        if sid == "KBS":
            return [{"ft": "20261211223000", "to": "20261211230000", "title": "モーニング娘。'26のモーニング女学院", "id": "1", "ts_ng": False},
                    {"ft": "20261218223000", "to": "20261218230000", "title": "モーニング娘。'26のモーニング女学院", "id": "2", "ts_ng": False}]
        return [{"ft": "20261210233000", "to": "20261211000000", "title": "モーニング娘。’２６のモーニング女学院", "id": "3", "ts_ng": False},
                {"ft": "20261217233000", "to": "20261218000000", "title": "モーニング娘。’２６のモーニング女学院", "id": "4", "ts_ng": False}]
    def season_url(self, sid, p, today=None): return None
_prog = "モーニング娘。'26のモーニング女学院"
_cf = [{"kind": "skip", "program": _prog, "from": "KBS", "date": "2026-12-11", "note": "今週だけお休み"},
       {"kind": "add", "program": _prog, "to": ["RNC"], "delay_days": 6, "note": "遅れ局（公式の放送の6日あと）"}]
_crk = CorRk(_cf)
_c1 = item(f"KBS京都ラジオ「{_prog}」", "RADIO", "2026-12-11", "毎週金曜日", "22:30")
_c2 = item(f"KBS京都ラジオ「{_prog}」", "RADIO", "2026-12-18", "毎週金曜日", "22:30")
_l1, _l2 = rss.radiko_link_list([_c1], _crk), rss.radiko_link_list([_c2], _crk)
check(all("KBS" not in n for n, _ in _l1) and any("RNC" in n and "【訂正】" in n and "t=20261217233000" in u for n, u in _l1), "訂正: お休みの回は KBS のリンクを付けず、足した局（RNC）は、公式の放送の6日あとの回（次の木曜。前の木曜は別の回）のリンクを、目印つきで付ける")
check(any("KBS" in n and "【訂正】" not in n for n, _ in _l2) and all("RNC" not in n for n, _ in _l2), "訂正: お休みでない週は KBS のリンクが付く。足した局は、遅れの日数のあとの回が番組表に出るまで、付かない")
_h1 = rss.today_row_html(rss.today_rows([_c1])[0], "https://helloproject.com", _crk, "hp", None, timefree=True, gate=True)
_h2 = rss.today_row_html(rss.today_rows([_c2])[0], "https://helloproject.com", _crk, "hp", None, timefree=True, gate=True)
check("【訂正】KBS京都ラジオ: この回はお休み" in _h1 and "【訂正】KBS京都ラジオ" not in _h2, "訂正: 今日の予定の行に、お休みの目印（その回だけ）")
_fl, _fn = rss.radiko_links(_c1, f"KBS京都ラジオ「{_prog}」", "22:30", _crk)
check(all("KBS" not in n for n, _ in _fl) and any("お休み" in n for n in _fn), "訂正: フィードの記事も、お休みの回には KBS のリンクを付けない")
rss.NOW_TV.clear(); rss.NOW_RADIO.clear(); rss.NOW_GROUPS.clear()
rss.collect_now("hp", [_c1], {}, _dt.datetime(2026, 12, 18, 12, 0), _crk, {}, {})
check({(r["sid"], r["fix"]) for r in rss.NOW_RADIO} == {("RNC", "追加")}, "訂正: いま見られる・聴けるものに、お休みの局は出ず、足した局が目印つきで出る")
rss.NOW_TV.clear(); rss.NOW_RADIO.clear(); rss.NOW_GROUPS.clear()
check(_rk.Radiko(None, _cf).fixed("KBS", _prog) is None and _crk.extras(_prog) == [("RNC", 6)] and _crk.skipped("KBS", _prog, "2026-12-12") is None, "訂正: お休み・足す局は、局の読み替え（fixed）には入らない。別の日は、お休みでない")

# ダッシュボード用の確認用データ（data/radio_check.json）
rss.RADIO_CHECK.clear(); rss.RADIO_SCAN.clear()
_jf = item("JFN「ネット番組」", "RADIO", "2026-12-12", "毎週金曜日", "13:30")
_kb = item(f"KBS京都ラジオ「{_prog}」", "RADIO", "2026-12-11", "毎週金曜日", "22:30")
_crk2 = CorRk([])
_nowd = _dt.datetime(2026, 12, 9, 12, 0, tzinfo=rss.JST)
rss.collect_radio_scan([_jf, _kb], _nowd, _crk2)
with tempfile.TemporaryDirectory() as _d:
    open(os.path.join(_d, "radiko_extra.json"), "w").write(json.dumps({_prog: {"scanned": "2026-12-08", "found": ["RNC"], "cands": [{"sid": "RNC", "wd": "木", "time": "23:30", "count": 2, "title": "モーニング娘。’２６のモーニング女学院"}]}}))
    _cd = rss.radio_check_data(_crk2, _d, _nowd)
_by = {p["program"]: p for p in _cd["programs"]}
_ka = _by[_prog]["stations"][0]["airings"][0]
check(_by["ネット番組"]["stations"][0]["sid"] == "" and _by["ネット番組"]["stations"][0]["airings"][0]["status"] == "no_station", "確認用データ: 局が引けない（JFN など）番組は、局なしで出る")
check(_ka["status"] == "ok" and _ka["radiko"].startswith("モーニング娘。'26") and "t=20261211223000" in _ka["url"], "確認用データ: 公式の局の放送と、いまの番組表の状態・radiko のリンク")
check(_by[_prog]["cands"][0]["sid"] == "RNC" and _by[_prog]["cands"][0]["delay"] == 6 and _by[_prog]["cands"][0]["name"] == "RNC西日本放送", "確認用データ: ほかの局の候補に、遅れの日数の案（金曜の放送に、木曜の局は6日あと）")
rss.RADIO_CHECK.clear(); rss.RADIO_SCAN.clear()
_sk = CorRk([{"kind": "skip", "program": _prog, "from": "KBS"}])
check(_sk.skipped("KBS", _prog, "2026-12-11") is not None and _sk.skipped("KBS", _prog, "2027-01-01") is not None and rss.skip_marks([_kb], _sk) == ["【訂正】KBS京都ラジオ: 放送していません"], "訂正: 日付の無いお休みは、毎週（放送していない局を外す）")

# 訂正の取り下げ: 公式が直したら、通知する（取り下げは、ダッシュボードで）
import io, contextlib
_today = _dt.date(2026, 12, 9)
_fixes = [{"kind": "skip", "program": _prog, "from": "KBS", "date": "2026-12-11"},
          {"kind": "skip", "program": _prog, "from": "KBS", "date": "2026-12-18"},
          {"kind": "skip", "program": _prog, "from": "RKK"},
          {"kind": "add", "program": _prog, "to": ["RNC"], "delay_days": 6},
          {"kind": "add", "program": _prog, "to": ["XYZ"], "delay_days": 0},
          {"kind": "replace", "program": _prog, "from": "OLD", "to": ["NEW"]}]
_off0 = {_prog: {"KBS": {"2026-12-11", "2026-12-18"}, "RKK": {"2026-12-10"}}}
check(rss.withdraw_candidates(_fixes[:3], _off0, _today) == [], "取り下げ: 公式が、まだ同じ予定なら、候補にしない（先すぎる日付のお休みも、まだ見ない）")
_off1 = {_prog: {"KBS": {"2026-12-18"}, "RNC": {"2026-12-10"}}}
_w = rss.withdraw_candidates(_fixes, _off1, _today)
_wk = {rss.fix_key(c["fix"]) for c in _w}
check(f"skip|{_prog}|KBS|2026-12-11" in _wk and f"skip|{_prog}|RKK|" in _wk and f"add|{_prog}|RNC" in _wk, "取り下げ: 公式が、その回を外した・毎週外した局が無くなった・足した局が公式にも載った、を見つける")
check(f"skip|{_prog}|KBS|2026-12-18" not in _wk and f"add|{_prog}|XYZ" not in _wk and f"replace|{_prog}|OLD" in _wk, "取り下げ: まだ公式にあるお休み（2日先より先）・まだ載らない局は、候補にしない。間違っていた局が無くなった読み替えは、候補")
with tempfile.TemporaryDirectory() as _d:
    _buf = io.StringIO()
    with contextlib.redirect_stdout(_buf):
        _n1 = rss.radio_withdraw_notice(_w, _d, _today)
        _n2 = rss.radio_withdraw_notice(_w, _d, _today + _dt.timedelta(days=1))
        _n3 = rss.radio_withdraw_notice(_w, _d, _today + _dt.timedelta(days=8))
        _n4 = rss.radio_withdraw_notice([], _d, _today + _dt.timedelta(days=9))
        _n5 = rss.radio_withdraw_notice(_w, _d, _today + _dt.timedelta(days=10))
    check((_n1, _n2, _n3, _n4, _n5) == (len(_w), 0, len(_w), 0, len(_w)), "取り下げの通知: 新しいものだけ。同じものは7日あとに、もう一度。直ったあとに、また出たら、すぐ知らせる")
    check("訂正を取り下げられるかも" in _buf.getvalue() and "ダッシュボード" in _buf.getvalue(), "取り下げの通知: 文面")
# 確認用データ: 公式に無い放送（番組表にはある）
rss.RADIO_CHECK.clear()
_kb2 = item(f"KBS京都ラジオ「{_prog}」", "RADIO", "2026-12-18", "毎週金曜日", "22:30")
rss.collect_radio_scan([_kb2, item(f"KBS京都ラジオ「{_prog}」", "RADIO", "2026-12-04", "毎週金曜日", "22:30")], _nowd, _crk2)
_crk2._weekly = {"KBS": _crk2._progs("KBS")}
with tempfile.TemporaryDirectory() as _d:
    _cd2 = rss.radio_check_data(_crk2, _d, _nowd)
_ex = [(x["date"], x["start"]) for st in _cd2["programs"][0]["stations"] for x in st["extra"]]
check(_ex == [("2026-12-11", "22:30")], "確認用データ: 公式に無い放送（公式は毎週金曜 22:30 で、12/4 と 12/18。番組表には 12/11 もある。12/18 は2日先より先なので見ない）")
rss.RADIO_CHECK.clear(); rss.RADIO_SCAN.clear()

# 番組表と合わない番組の通知（自動では使わず、手で読み替え表に足す）
import io, contextlib
class MmRk:
    mismatches = {("アンジュルムステーション1422", "RKK"): {"official": "20261130233000", "radiko": "FRUITS ZIPPER"}}
    def name(self, sid): return {"RKK": "RKKラジオ", "KRY": "KRY山口放送"}[sid]
    def candidates(self, prog, exclude=()): return [("KRY", "金", "21:00", 2, "アンジュルムステーション１４２２")]
with tempfile.TemporaryDirectory() as _d:
    _buf = io.StringIO()
    with contextlib.redirect_stdout(_buf):
        _n1 = rss.radio_mismatch_notice(MmRk(), _d, _dt.date(2026, 12, 2))
        _n2 = rss.radio_mismatch_notice(MmRk(), _d, _dt.date(2026, 12, 3))
        _n3 = rss.radio_mismatch_notice(MmRk(), _d, _dt.date(2026, 12, 10))
    _out = _buf.getvalue()
    check(_n1 == 1 and _n2 == 0 and _n3 == 1, "番組表と合わない番組の通知: 新しいものだけ。同じ番組は、7日あとに、もう一度")
    check("KRY山口放送（KRY） 毎週金曜 21:00〜" in _out and '"from": "RKK", "to": ["KRY"]' in _out and "RKKラジオ 11/30 23:30" in _out, "番組表と合わない番組の通知: 公式の局・時刻・ほかの局の候補・読み替え表に足す1行")
check(_rk.same_program("AFTERNOON COLORS", "Colors") is False and _rk.same_program("HELLO FIVE BOX", "Five S") is False and _rk.same_program("T-Joint", "JOINT TIME") is False
      and _rk.same_program("MUSIC GARDEN", "喫茶アキノワール 〜Music Garden〜") is False and _rk.same_program("Music Palette♪", "Ｍｕｓｉｃ　Ｐａｌｅｔｔｅ♪") is True
      and _rk.same_program("アンジュルムステーション1422", "アンジュルムステーション１４２２ (1)") is True, "遅れ局の探し直し: 名前がほぼそのまま同じ番組だけ（短い名前が、別の番組の一部に入っているだけのものは、同じにしない）")
# 公式に載っていない局（遅れ局など）の探し直し: 新しい番組と、日がたった番組だけ。新しく見つかった局だけ知らせる
class ExRk:
    def name(self, sid): return {"TBS": "TBSラジオ", "KRY": "KRY山口放送"}[sid]
    def candidates(self, prog, exclude=(), exact=False): return [("KRY", "金", "21:00", 2, "ステーション")] if "ステーション" in prog else []
with tempfile.TemporaryDirectory() as _d:
    _buf = io.StringIO()
    _scan = {"ステーション": {"TBS"}, "別の番組": {"TBS"}}
    with contextlib.redirect_stdout(_buf):
        _e1 = rss.radio_extra_scan(ExRk(), _scan, _d, _dt.date(2026, 12, 8))
        _e2 = rss.radio_extra_scan(ExRk(), _scan, _d, _dt.date(2026, 12, 9))
        _e3 = rss.radio_extra_scan(ExRk(), {**_scan, "新番組ステーション": {"TBS"}}, _d, _dt.date(2026, 12, 10))
        _e4 = rss.radio_extra_scan(ExRk(), _scan, _d, _dt.date(2027, 1, 20))
    _o = _buf.getvalue()
    check(_e1 == 1 and _e2 == 0 and _e3 == 1 and _e4 == 0, "遅れ局の探し直し: 新しく載った番組はすぐ探し、同じ局は2度知らせない（日がたって探し直しても、新しい局が無ければ知らせない）")
    check("KRY山口放送（KRY） 毎週金曜 21:00〜" in _o and "公式の予定の局: TBSラジオ" in _o and "別の番組" not in _o, "遅れ局の探し直し: 公式の局・見つかった局・曜日と時刻（見つからない番組は出さない）")

check(_rk.title_match("アンジュルムステーション1422", "ステーションらんでぶ～", strict=True) is False and _rk.title_match("アンジュルムステーション1422", "アンジュルムステーション１４２２", strict=True) is True, "ほかの局の候補: 短い共通部分だけの、違う番組は出さない")

check(_rk.title_match("宮本佳林の雑談ラジオ", "ラジ＋", strict=True) is not True and _rk.title_match("宮本佳林の雑談ラジオ", "ラジオの扉", strict=True) is not True and _rk.title_match("宮本佳林の雑談ラジオ", "きく！ラジオ", strict=True) is not True and _rk.title_match("宮本佳林の雑談ラジオ", "宮本佳林の雑談ラジオ", strict=True) is True and _rk.title_match("アンジュルムステーション1422", "アンジュルムステーション１４２２", strict=True) is True, "ほかの局の候補: 『ラジオ』だけが同じ、違う番組は出さない（同じ番組は出す）")

# 番組の記録が無ければ、空
links.PROGRAMS_PATH = os.path.join(tempfile.mkdtemp(), "none.json")
check(rss.load_programs() == {}, "manual/programs.json が無ければ、空")

# このサイトについて（about/index.html）
import datetime as dt
t0 = dt.datetime(2026, 11, 24, 12, 0, tzinfo=rss.JST)
about = rss.about_page(t0)
top = rss.index_html([], t0)
check('<a href="about/"><b>このサイトについて</b></a>' in top and "<summary>このサイトについて</summary>" not in top, "トップページ: このサイトについて、への目立つリンク（折りたたみの中ではない）")
check(all(h in about for h in ("どのサイトを読んでいるか", "どういう仕組みか", "どういうフィードか", "選んで作る RSS の、絞り込み", "放送のあとに付くリンク")), "このサイトについて: 読んでいるサイト・仕組み・フィード・絞り込み・放送のあとのリンク")
check("題名にその人の名前があるか" in about and "テーマ（カテゴリ）" in about and "グループ・人のタグ" in about, "このサイトについて: アメブロは名前で絞る（テーマは使わない）・人のタグで分ける")
import re
about_text = re.sub(r"<script>.*?</script>", "", about, flags=re.S)  # 見える文面だけ（フォームのスクリプトは除く）
check("json" not in about_text.lower() and "radio/" not in about_text and "Discord" not in about, "このサイトについて: 内部のファイルの名前・通知の仕組みは出さない")
# ご連絡・更新履歴・フッター
check("<strong>個人が作った非公式のサイト</strong>" in about and "Instagram" not in about and "Meta" not in about and "投稿" not in about_text, "ご連絡: インスタの文面を、このサイト用に直した（インスタ・Meta・投稿の語を出さない）")
check('<form id="td"' in about and 'name="target" required' in about and 'class="hp"' in about and 'fetch("/report"' in about, "ご連絡: フォーム（対象は必須・見えない欄・/report へ送る）")
check('<h3 id="changes">更新履歴</h3>' in about and '<time datetime="2026-11-24">2026/11/24</time>　ひな形完成' in about, "更新履歴: 2026/11/24 ひな形完成")
_log = about[about.index('<h3 id="changes">'):]
_log = _log[:_log.index("</ul>")]
check(_log.count("<li>") <= 8 and "WebStore のお知らせ" in _log and "リニューアルに対応" in _log, "更新履歴: 短く（8行まで）。ハロショのリニューアル対応と WebStore が入っている")
check(not any(w in _log for w in ("ダッシュボード", "読み替え", "/import", "手で入れ", "JSON", "Worker")), "更新履歴: 内部のページ・仕組みのことは書かない")
import selectable
sel_out = tempfile.mkdtemp(); selectable.write_options(sel_out, [])
custom_html = open(os.path.join(sel_out, "custom/index.html"), encoding="utf-8").read()
check(all(('<footer class="site-foot">' in h and 'href="/about/#contact"' in h and "検索に戻る" not in h and "tech" not in h.split("<footer")[1] and "更新履歴" not in h.split("<footer")[1]) for h in (about, rss.index_html([], t0), custom_html)), "フッター: 一覧・このサイトについて・選んで作る RSS のどのページも同じ（インスタ用の『仕組み』『検索に戻る』『更新履歴』のリンクは無い）")
foots = [h.split("<footer")[1] for h in (about, rss.index_html([], t0), custom_html)]
check(all("https://x.com/intent/post?text=" in f and "%E3%83%8F%E3%83%AD%E3%83%97%E3%83%AD" in f and "url=https%3A%2F%2Fhello-rss.karin-archive.com%2F" in f for f in foots), "フッター: X で紹介（題名と、サイトのURLだけ。宣伝の文は入れない）")
check(all("https://social-plugins.line.me/lineit/share?url=https%3A%2F%2Fhello-rss.karin-archive.com%2F" in f and 'data-url="https://hello-rss.karin-archive.com/"' in f and "URLをコピー" in f and 'rel="noopener noreferrer"' in f for f in foots), "フッター: LINE で紹介・URLをコピー（外のページは noopener）")

# トップページ: フィードごとの、コピーと確かめる（最新5件）のボタン
import datetime as dt
fx = [{"site": "hp", "kind": "media", "name": "全体", "url": "https://example.test/hp/media/all.xml"},
      {"site": "hp", "kind": "today", "name": "全体", "url": "https://example.test/hp/today.xml"}]
page = rss.index_html(fx, dt.datetime(2026, 11, 24, 12, 0, tzinfo=rss.JST))
check(page.count('<li class="feed">') == 20 and page.count('class="cp"') == 20 and page.count('class="ck"') == 20, "トップページ: フィードごとに、コピーと確かめるのボタン（自分の2本＋ハロショの18本）")
check('data-url="https://example.test/hp/today.xml"' in page and "<ol class=\"chk\" hidden>" in page, "トップページ: ボタンは、そのフィードのURLを持つ。5件の一覧は、押すまで隠れている")
check("slice.call(items, 0, 5)" in page and "textContent" in page and "innerHTML" not in page, "トップページ: 最新5件を、textContent で並べる（フィードの中身を HTML として入れない）")

# radiko の局名の対応（公式の局名に、見えない文字が混ざる・略称で出ている局）
import radiko
rk0 = radiko.Radiko()
rk0._stations = {"CRT": {"name": "CRT栃木放送"}, "MRO": {"name": "MROラジオ"}, "JOAK-FM": {"name": "NHK FM(東京)"}, "CRK": {"name": "ラジオ関西"}}
rk0._by_name = {radiko.norm(v["name"]): k for k, v in rk0._stations.items()}
# radiko の番組のページ（/r_seasons/番号）。番組表の放送の ID から、スマホ向けのエピソードのページを開いて読む
import tempfile as _tf
_calls = []
_pages = {"/mobile/events/111": '<a href="/r_seasons/10000236">番組</a>', "/mobile/events/222": "<html>番組のページが無い</html>"}
def _fake_get(url, ua=radiko.UA):
    _calls.append((url, ua))
    path = url.replace("https://radiko.jp", "")
    if path not in _pages:
        raise OSError("通信に失敗")
    return _pages[path].encode()
_orig_get, radiko._get = radiko._get, _fake_get
_orig_sleep, radiko.time.sleep = radiko.time.sleep, lambda s: None
_cache = os.path.join(_tf.mkdtemp(), "radiko_seasons.json")
rks = radiko.Radiko(_cache)
D0 = dt.date(2026, 11, 27)
pa = {"id": "111", "title": "Memories＆Discoveries (1)", "ft": "20261127050000", "ts_ng": False}
check(rks.season_url("HELLOFIVE", pa, D0) == "https://radiko.jp/r_seasons/10000236" and _calls[0][1] == radiko.MOBILE_UA, "radiko の番組のページ: エピソードのページ（スマホ向け）から、/r_seasons/番号 を読む")
n0 = len(_calls)
check(rks.season_url("HELLOFIVE", dict(pa, id="999", title="Memories＆Discoveries (2)"), D0) == "https://radiko.jp/r_seasons/10000236" and len(_calls) == n0, "同じ局・同じ番組は、(1)(2) の番号が違っても、記憶から返す（取りに行かない）")
pb = {"id": "222", "title": "歌声は風にのって (1)", "ft": "x", "ts_ng": False}
check(rks.season_url("CRK", pb, D0) is None and rks._seasons["CRK|歌声は風にのって"]["id"] == "", "番組のページが無い番組は、None（無かったことを記憶する）")
n1 = len(_calls)
check(rks.season_url("CRK", pb, D0 + dt.timedelta(days=3)) is None and len(_calls) == n1, "無かった番組は、7日たつまで、探し直さない")
check(rks.season_url("CRK", pb, D0 + dt.timedelta(days=8)) is None and len(_calls) == n1 + 1, "無かった番組は、7日あとに、探し直す")
pc = {"id": "333", "title": "通信が失敗する番組", "ft": "x", "ts_ng": False}
check(rks.season_url("TBS", pc, D0) is None and "TBS|通信が失敗する番組" not in rks._seasons, "通信の失敗は、記憶しない（次の作り直しで、またやる）")
check(rks.season_url("TBS", {"id": "", "title": "x"}, D0) is None and rks.season_url("TBS", None, D0) is None, "番組表に無い（ID が無い）ときは、None")
check(rks.save_seasons() is True and rks.save_seasons() is False and json.load(open(_cache, encoding="utf-8"))["HELLOFIVE|MEMORIES&DISCOVERIES"]["id"] == "10000236", "記憶をファイルに書く（変わったときだけ）")
rks2 = radiko.Radiko(_cache); n2 = len(_calls)
check(rks2.season_url("HELLOFIVE", pa, D0) == "https://radiko.jp/r_seasons/10000236" and len(_calls) == n2, "次の作り直しでは、記憶から返す")
radiko.SEASON_MAX_FETCH, _mf = 1, radiko.SEASON_MAX_FETCH
rks3 = radiko.Radiko(); _pages["/mobile/events/444"] = '/r_seasons/5'; _pages["/mobile/events/555"] = '/r_seasons/6'
r1 = rks3.season_url("A", {"id": "444", "title": "a"}, D0); r2 = rks3.season_url("B", {"id": "555", "title": "b"}, D0)
check(r1 and r2 is None, "1回の作り直しで取りに行く数には、上限がある")
radiko.SEASON_MAX_FETCH = _mf
radiko._get, radiko.time.sleep = _orig_get, _orig_sleep

# ラジオの行・記事のリンク: 番組のページ。引けない番組は、その回のタイムフリー
class SeasonRk(FakeRk):
    def lookup(self, sid, ft, prog=None):
        return {"ft": ft, "title": "番組", "id": "1", "ts_ng": False, "corner": False}
    def season_url(self, sid, p):
        return {"TBS": "https://radiko.jp/r_seasons/1", "CRK": None, "FMT": "https://radiko.jp/r_seasons/1"}.get(sid)
    def station_ids(self, title):
        return [s for s, k in (("TBS", "TBS"), ("CRK", "関西"), ("FMT", "FM東京")) if k in title]
    def name(self, sid):
        return {"TBS": "TBSラジオ", "CRK": "ラジオ関西", "FMT": "TOKYO FM"}[sid]
    def free_area(self, sid):
        return "関東"
rk_s = SeasonRk()
TF = lambda sid: f"https://radiko.jp/share/?sid={sid}&t=20261127133000"
x_tbs = {"date": "2026-11-27", "schedule": {"start": "13:30"}, "title": "TBSラジオ「番組」"}
check(rss.radiko_link_list([x_tbs], rk_s) == [("radiko（番組ページ）", "https://radiko.jp/r_seasons/1"), ("radiko（TBSラジオ）", TF("TBS"))], "ラジオの行: 番組のページ（局名なし）と、その局のその回のタイムフリーの両方")
check(rss.radiko_link_list([x_tbs], rk_s, timefree=False) == [("radiko（番組ページ）", "https://radiko.jp/r_seasons/1")], "ラジオの行: まだ放送していない日は、番組のページだけ")
x_crk = {"date": "2026-11-27", "schedule": {"start": "13:30"}, "title": "ラジオ関西「番組」"}
check(rss.radiko_link_list([x_crk], rk_s) == [("radiko（ラジオ関西）", TF("CRK"))] and rss.radiko_link_list([x_crk], rk_s, timefree=False) == [], "ラジオの行: 番組のページが引けない番組は、タイムフリーだけ（放送前は、何も出さない）")
x_two = {"date": "2026-11-27", "schedule": {"start": "13:30"}, "title": "TBSラジオ/FM東京「番組」"}
check(rss.radiko_link_list([x_two], rk_s) == [("radiko（番組ページ）", "https://radiko.jp/r_seasons/1"), ("radiko（TBSラジオ）", TF("TBS")), ("radiko（TOKYO FM）", TF("FMT"))], "ラジオの行: 別の局でも、同じ番組のページは1つにまとめる。タイムフリーは局ごと")
x_mix = {"date": "2026-11-27", "schedule": {"start": "13:30"}, "title": "TBSラジオ/ラジオ関西「番組」"}
check(len(rss.radiko_link_list([x_mix], rk_s)) == 3, "ラジオの行: 番組のページが引ける局と、引けない局が混ざるときは、番組のページ1つ ＋ タイムフリー2つ")
lk, nt = rss.radiko_links(x_tbs, "TBSラジオ「番組」", "13:30", rk_s)
check([l[0] for l in lk] == ["radiko 番組ページ", "radiko タイムフリー（TBSラジオ・無料で聴けるのは関東）"] and lk[0][1] == "https://radiko.jp/r_seasons/1" and lk[1][1] == TF("TBS") and any("放送後1週間" in n for n in nt), "記事: 番組のページと、タイムフリー（局名・無料で聴ける範囲つき）の両方")
lk2, _ = rss.radiko_links(x_crk, "ラジオ関西「番組」", "13:30", rk_s)
check(len(lk2) == 1 and lk2[0][0].startswith("radiko タイムフリー（ラジオ関西") and "share/?sid=CRK" in lk2[0][1], "記事: 番組のページが引けなければ、タイムフリーだけ")

# 今日の予定のページ: タイムフリーは、確実に聴けるようになる時刻（番組の終了の30分後）まで、ブラウザが隠す。フィードは、隠さない
class GateRk(SeasonRk):
    def lookup(self, sid, ft, prog=None):
        return {"ft": ft, "to": "20261127140000", "title": "番組", "id": "1", "ts_ng": False, "corner": False}
check(radiko.ready_at({"to": "20261127140000"}, "20261127133000") == "2026-11-27T14:30:00+09:00", "タイムフリーが確実に聴ける時刻: 番組の終了の30分後")
check(radiko.ready_at({"ft": "x"}, "20261127133000") == "2026-11-27T15:00:00+09:00", "番組表の外で終了が分からないときは、開始の1時間後を終了とみなす")
rg = {"items": [x_tbs], "start": "13:30", "prog": "番組", "cat": "RADIO", "stations": ["TBSラジオ"], "who": "", "fc": False, "status": None}
html_gate = rss.today_row_html(rg, "https://helloproject.com", GateRk(), gate=True)
html_feed = rss.today_row_html(rg, "https://helloproject.com", GateRk())
check('<span class="rk">' in html_gate and 'data-from="2026-11-27T14:30:00+09:00"' in html_gate and html_gate.count("data-from") == 1, "今日の予定のページ: タイムフリーのリンクにだけ、聴ける時刻（data-from）を付ける（番組ページには付けない）")
check("data-from" not in html_feed and 'class="rk"' not in html_feed, "フィード: 隠さない（時刻の印も付けない）")
page_js = pages.TODAY_JS
check("data-from" in page_js and "hidden" in page_js and "[hidden]{display:none!important}" in pages.TODAY_CSS, "今日の予定のページ: 時刻まで隠す JS と CSS")

# フィードは、最初に出したあと、編集しない。番組のリンクは、すべての番組に付ける（回ごとのリンクは、ページだけ）
import datetime as _dt
_JST = _dt.timezone(_dt.timedelta(hours=9))
_progs2 = {rss.program_key("TV", "ベストアーティスト2026"): {"name": "ベストアーティスト2026", "tver": "https://tver.jp/series/srabc123"}}
_srcs2 = [{"name": "x", "match": ["ベストアーティスト"], "youtube": "https://www.youtube.com/@best"}]
mi = rss.media_item("hp", "https://helloproject.com", tv_single, SeasonRk(), _dt.datetime(2026, 11, 27, 12, 0, tzinfo=_JST), False, {}, _progs2, _srcs2)
check("https://tver.jp/series/srabc123" in mi["html"] and "https://www.youtube.com/@best" in mi["html"], "記事: TVer の番組ページ・YouTube のチャンネルなど、番組のリンクを、単発の番組にも付ける")
mi0 = rss.media_item("hp", "https://helloproject.com", tv_single, SeasonRk(), _dt.datetime(2026, 11, 27, 12, 0, tzinfo=_JST), False, {})
check("tver.jp" not in mi0["html"], "記事: 番組のリンクが分からない番組には、何も付けない")
_ctx2 = {"manual": {f"hp-media-{rss.media_keys(tv_single)[0]}": {"links": [{"label": "TVer", "url": "https://tver.jp/episodes/epx"}]}}, "programs": _progs2, "sources": _srcs2, "regulars": set()}
tv_today = item("日本テレビ「ベストアーティスト2026」", "TV", "2026-11-27", "", "16:00")
st_path = os.path.join(tempfile.mkdtemp(), "rss_today_hp.json")
n5 = _dt.datetime(2026, 11, 27, 5, 30, tzinfo=_JST)
it1 = rss.today_items("hp", "https://helloproject.com", [tv_today], n5, SeasonRk(), _ctx2, st_path)
check(len(it1) == 1 and "tver.jp/series/srabc123" in it1[0]["html"] and "epx" not in it1[0]["html"], "今日の予定のフィード: 番組のリンクは入る。回ごとのリンク（TVer のエピソード）は入らない")
tv_today2 = item("日本テレビ「ベストアーティスト2026」", "TV", "2026-11-27", "", "16:00"); tv_add = item("日本テレビ「ZIP!」", "TV", "2026-11-27", "", "06:00")
it2 = rss.today_items("hp", "https://helloproject.com", [tv_today2, tv_add], n5 + _dt.timedelta(hours=3), SeasonRk(), _ctx2, st_path)
check(it2[0]["html"] == it1[0]["html"] and it2[0]["title"] == it1[0]["title"], "今日の予定のフィード: 最初に作ったあとは、予定が増えても、編集しない")
it3 = rss.today_items("hp", "https://helloproject.com", [tv_today], _dt.datetime(2026, 11, 28, 4, 0, tzinfo=_JST), SeasonRk(), _ctx2, st_path)
check([i["guid"] for i in it3] == ["hp-today-2026-11-27"], "今日の予定のフィード: その日の5:00になるまで、その日の記事は作らない（前の日までの分は、そのまま）")
check(json.load(open(st_path, encoding="utf-8"))["items"]["hp-today-2026-11-27"]["html"] == it1[0]["html"], "今日の予定のフィード: 作った記事を、状態に保存する")

# 公式の局名の書き方が違う局（「FM石川」と「エフエム石川」。2026年11月に、FM石川に radiko のリンクが付かなかった）
for official, sid in (("FM石川", "HELLOFIVE"), ("エフエム石川", "HELLOFIVE"), ("FM山陰", "FM-SANIN"), ("秋田放送", "ABS"), ("信越放送", "SBC"), ("IBC岩手放送", "IBC"), ("AIR-G’", "AIR-G"), ("tbc東北放送", "TBC")):
    check(rk0.station_ids(f"{official}「番組」") == [sid], f"radiko の局: 公式の「{official}」→ {sid}")
check(rk0.station_ids("JFN「番組」") == [] and rk0.station_ids("ラジオななお/ラジオかなざわ「番組」") == [], "radiko に無い局（JFN のネット・コミュニティ FM）は、リンクを付けない")
ids = lambda head: rk0.station_ids(head + "「番組」")
check(ids("\u200b栃木放送") == ["CRT"], "局名に、見えない文字（ゼロ幅スペース）が混ざっていても合う")
check(ids("北陸放送") == ["MRO"] and ids("NHK-FM") == ["JOAK-FM"], "略称で出ている局（北陸放送→MRO）・NHK-FM")
check(ids("ラジオ関西") == ["CRK"] and ids("知らない局") == [], "いままで合っていた局は、そのまま。わからない局は飛ばす")

# ファビコン・OGP: どのページも同じ画像・同じ色。画像は static/ にある
import selectable, sitemeta, struct
tp = dt.datetime(2026, 11, 24, 12, 0, tzinfo=rss.JST)
d_out = tempfile.mkdtemp()
selectable.write_options(d_out, [])
pages = {"index": rss.index_html([], tp), "about": rss.about_page(tp), "custom": open(os.path.join(d_out, "custom/index.html"), encoding="utf-8").read()}
check(all('<meta property="og:image" content="https://hello-rss.karin-archive.com/og.png">' in h and '<meta name="twitter:card" content="summary_large_image">' in h for h in pages.values()), "OGP: どのページも、同じ画像（og.png）と large のカード")
check(all('href="/favicon.ico"' in h and 'href="/apple-touch-icon.png"' in h and 'theme-color' not in h for h in pages.values()), "ファビコン・ホーム画面のアイコン: どのページも同じ。ブラウザの色（theme-color）は指定しない")
check(pages["index"].split("<title>")[1].split("</title>")[0] == "ハロプロ RSS アンオフィシャル" and "<h1>ハロプロ RSS アンオフィシャル</h1>" in pages["index"], "トップ: タイトルは『ハロプロ RSS アンオフィシャル』")
check("<p>ハロー！プロジェクト関連のお知らせをRSSで読む</p>" in pages["index"] and "<p>公式サイトの情報を RSS にしたものです。リーダーにURLを登録して使います。</p>" in pages["index"], "トップ: 説明の文")
check("リーダーにURLを登録して使います" in pages["about"] and "ハロー！プロジェクト関連のお知らせをRSSで読む" in pages["about"], "このサイトについて: 同じ説明が入っている")
st = os.path.join(os.path.dirname(os.path.abspath(rss.__file__)), "static")
with open(os.path.join(st, "og.png"), "rb") as f:
    hdr = f.read(24)
check(hdr[:8] == b"\x89PNG\r\n\x1a\n" and struct.unpack(">II", hdr[16:24]) == (1200, 630), "static/og.png: 1200x630 の PNG")
check(all(os.path.getsize(os.path.join(st, n)) > 100 for n in ("favicon.ico", "icon-192.png", "icon-512.png", "apple-touch-icon.png")), "static/: ファビコンのファイルがある")

# 今日の予定のページ（/today/）: 今日・これから3日先まで・これまで7日前まで
def mk(date, title, station="TBS", cat="TV", start="24:58", who="出演者"):
    return {"date": date, "category": cat, "title": {"content": f"{station}「{title}」"}, "schedule": {"start": start}, "artists": [], "status": "", "link": ""}
now_t = dt.datetime(2026, 11, 26, 12, 0, tzinfo=rss.JST)
sched_t = [mk("2026-11-18", "八日前"), mk("2026-11-19", "七日前"), mk("2026-11-25", "昨日の番組"), mk("2026-11-26", "今日の番組"), mk("2026-11-27", "明日の番組"), mk("2026-11-29", "三日後"), mk("2026-11-30", "四日後")]
days_t = rss.today_days("hp", "https://example.test", sched_t, now_t, None)
check([d["date"] for d in days_t] == ["2026-11-19", "2026-11-25", "2026-11-26", "2026-11-27", "2026-11-29"], "今日の予定のページ: 7日前から3日後まで（8日前・4日後は載せない）")
rss.TODAY_PAGES["hp"] = days_t
page_t = rss.today_page("hp", now_t)
check('<details class="day" id="d-2026-11-26" open>' in page_t and 'id="d-2026-11-29">' in page_t and 'id="d-2026-11-19">' in page_t and "八日前" not in page_t and "四日後" not in page_t, "今日の予定のページ: 今日は開いている。これから・これまでは折りたたみ。範囲の外は載せない")
check(page_t.index("今日 11/26") < page_t.index("これから（明日〜3日後）") < page_t.index("これまで（昨日〜7日前）"), "今日の予定のページ: 今日 → これから → これまで の順")
check('href="/today/jproom/"' in page_t and 'class="on">ハロプロ' in page_t and 'href="/today/upfront/"' in page_t, "今日の予定のページ: サイトの切り替え（ハロプロ・JPROOM・アップフロント）")
check('<link rel="canonical" href="https://hello-rss.karin-archive.com/today/">' in page_t and "og:image" in page_t and 'class="site-foot"' in page_t, "今日の予定のページ: 共有の画像・フッターも、ほかのページと同じ")
check(rss.today_page_url("hp", "2026-11-25").endswith("/today/#d-2026-11-25") and rss.today_page_url("jproom").endswith("/today/jproom/"), "今日の予定のページの URL")
rss.TODAY_PAGES.clear()
check('href="today/"' in rss.index_html([], now_t) and 'href="/today/"' in rss.footer_html() if hasattr(rss, "footer_html") else 'href="/today/"' in sitemeta.footer_html(), "トップ・フッターから、今日の予定のページへ")

# 連続する週の番組（公式が「毎週」の印を付けず、1回ごとの単発で登録しているもの）は、MEDIA の新着に入れない。局は区別する
import hpwatch as _hw
check(bool(re.search(_hw.RECURRING, "第2木曜日他")) and bool(re.search(_hw.RECURRING, "第2金曜日他")) and not re.search(_hw.RECURRING, "12月10日"), "ラベルの判定: 「第2木曜日他」のような、月ごとの曜日の指定も、定期")
def _ep(title, date, cat="TV"):
    return {"category": cat, "date": date, "title": {"content": title}, "schedule": {"start": "24:00", "label": None}, "link": {"link": ""}}
weekly_a = [_ep("テレビ埼玉「V-Clips」", d) for d in ("2026-12-04", "2026-12-11", "2026-12-18")]
check(len(rss.series_ids(weekly_a)) == 3, "連続する週: 同じ局の同じ番組が、3つの別の日に、1週間おきにあれば、毎週の番組")
check(len(rss.series_ids(weekly_a[:2])) == 0, "連続する週: 2回だけなら、毎週の番組とは見なさない")
check(len(rss.series_ids([_ep("テレビ埼玉「V-Clips」", d) for d in ("2026-12-04", "2026-12-04", "2026-12-04")])) == 0, "連続する週: 同じ日に3回（再放送）は、1日として数える")
check(len(rss.series_ids([_ep("テレビ埼玉「V-Clips」", d) for d in ("2026-12-04", "2026-12-20", "2027-01-05")])) == 0, "連続する週: 間が8日より空くなら、続いていない（月に1回のゲスト出演）")
mixed = [_ep("チューリップテレビ「うたなびMAX!!」", "2026-12-07"), _ep("山形テレビ「うたなびMAX!!」", "2026-12-14"), _ep("RAB青森放送「うたなびMAX!!」", "2026-12-21")]
check(len(rss.series_ids(mixed)) == 0, "連続する週: **局は区別する**。局が違えば、同じ番組でも、連続とは数えない")
check(len(rss.series_ids([_ep("CanCam.jp", d, "WEB") for d in ("2026-12-04", "2026-12-05", "2026-12-06")])) == 0 and len(rss.series_ids([_ep("誌「連載」", d, "MAGAZINE") for d in ("2026-12-04", "2026-12-11", "2026-12-18")])) == 0, "連続する週: WEB・雑誌は、対象にしない（1件ずつが別の記事）")
# update_media: 連続する週の番組は、新着に出さず、「見た」ことにする（あとで判定が変わっても、急に新着に出ない）
_st = os.path.join(tempfile.mkdtemp(), "rss_media_hp.json")
_now = _dt.datetime(2026, 12, 3, 12, 0, tzinfo=_JST)
_sched = weekly_a + [_ep("日本テレビ「ベストアーティスト2026」", "2026-12-05")]
_items, _state, _n = rss.update_media("hp", "https://helloproject.com", _sched, {}, _st, _now, SeasonRk())
check(len(_items) == 1 and "ベストアーティスト2026" in _items[0]["name"], "新着: 連続する週の番組は入らない。単発だけ入る（初回）")
rss.save_state(_st, _state)
_items2, _state2, _n2 = rss.update_media("hp", "https://helloproject.com", _sched + [_ep("日本テレビ「ZIP!」", "2026-12-06")], {}, _st, _now, SeasonRk())
check(_n2 == 1 and len(_items2) == 2 and sum("V-Clips" in i["name"] for i in _items2) == 0, "新着: 2回目以降も、連続する週の番組は入らない（新しい単発だけ入る）")

# 毎週の番組が、初めて載ったときは、いちばん早い1件を「開始」として出す。もう始まっている番組・最初の回の掲載では出さない
rss.save_state(_st, _state2)
check(rss.series_key("TV", "テレビ埼玉「V-Clips」") in (json.load(open(_st, encoding="utf-8")).get("series") or {}), "状態: 毎週の番組のキーを覚える（最初の回は、いま見えている番組を、すべて「始まっている」ことにする）")
_new_series = [_ep("日本テレビ「新番組X」", d) for d in ("2026-12-08", "2026-12-15", "2026-12-22")]
_items3, _state3, _n3 = rss.update_media("hp", "https://helloproject.com", _sched + [_ep("日本テレビ「ZIP!」", "2026-12-06")] + _new_series, {}, _st, _now, SeasonRk())
_starts = [i for i in _items3 if "新番組X" in i["name"]]
check(len(_starts) == 1 and "毎週の番組" in _starts[0]["categories"] and _starts[0]["title"].startswith("[TV] 12/8") and "新しく載りました" in _starts[0]["html"], "開始: 連続する週の番組が、初めて載ったとき、いちばん早い1件だけを、「毎週の番組」として出す")
rss.save_state(_st, _state3)
_items4, _state4, _n4 = rss.update_media("hp", "https://helloproject.com", _sched + [_ep("日本テレビ「ZIP!」", "2026-12-06")] + _new_series, {}, _st, _now, SeasonRk())
check(_n4 == 0 and len([i for i in _items4 if "新番組X" in i["name"]]) == 1, "開始: 次の作り直しで、同じ開始を、また出さない")
_old = [_ep("日本テレビ「もう始まっている番組」", d) for d in ("2026-12-01", "2026-12-08", "2026-12-15")]
_items5, _, _n5 = rss.update_media("hp", "https://helloproject.com", _sched + _new_series + _old, {}, _st, _now, SeasonRk())
check(not any("もう始まっている番組" in i["name"] for i in _items5), "開始: 見えている最初の放送が、今日より前なら（もう始まっている番組）、出さない")
_lab = dict(_ep("日本テレビ「ラベルの番組」", "2026-12-09"), schedule={"start": "24:00", "label": "毎週水曜日"})
_items6, _, _ = rss.update_media("hp", "https://helloproject.com", _sched + _new_series + [_lab], {}, _st, _now, SeasonRk())
check(len([i for i in _items6 if "ラベルの番組" in i["name"]]) == 1, "開始: 公式の「毎週」の印のある番組も、初めて載ったときは、開始を出す")
# すでに出した記事のうち、連続する週の番組の2件目以降は、外す（開始の1件だけ残す）
_pre = [rss.media_item("hp", "https://helloproject.com", x, SeasonRk(), _now, False, {}) for x in weekly_a]
for _i in _pre:
    _i.setdefault("who", []); _i.setdefault("cats", ["TV"]); _i.setdefault("general", False)
_st2 = os.path.join(tempfile.mkdtemp(), "rss_media_hp.json")
rss.save_state(_st2, {"seen": {}, "items": _pre, "series": {}})
_items7, _, _ = rss.update_media("hp", "https://helloproject.com", weekly_a, {}, _st2, _now, SeasonRk())
check(len(_items7) == 1 and _items7[0]["sort"].startswith("2026-12-04"), "整理: すでに出した、連続する週の番組の記事は、いちばん早い1件（開始）だけ残す")

# 年またぎで、公式が番組名の「モーニング娘。'26」を「'27」に変える。同じ番組なので、「毎週の番組が始まった」とは出さない
import links as _lk
check(_lk.norm_name("CBCラジオ「モーニング娘。'26井上春華のはるさんち」") == _lk.norm_name("CBCラジオ「モーニング娘。\u201927井上春華のはるさんち」"), "番組名: モーニング娘。の年（'26 と '27）が違っても、同じ番組のキー")
check(_lk.norm_name("モーニング娘。20周年記念") != _lk.norm_name("モーニング娘。記念") and _lk.norm_name("Juice=Juice'26ライブ") != _lk.norm_name("Juice=Juice'27ライブ"), "番組名: 「20周年」や、ほかのグループの年は、外さない")
_gs = [_ep("CBCラジオ「モーニング娘。'27井上春華のはるさんち」", d, "RADIO") for d in ("2027-01-04", "2027-01-11", "2027-01-18")]
_gst = os.path.join(tempfile.mkdtemp(), "rss_media_hp.json")
rss.save_state(_gst, {"seen": {}, "items": [], "series": {"RADIO|モーニング娘26井上春華のはるさんち": "2026-12-04", "TV|キタコイ": "2026-11-01"}})   # 昔の記録（年つきのキー）
_gnow = _dt.datetime(2027, 1, 1, 12, 0, tzinfo=_JST)
_gi, _gs2, _gn = rss.update_media("hp", "https://helloproject.com", _gs, {}, _gst, _gnow, SeasonRk())
check(_gn == 0 and not any("はるさんち" in i["name"] for i in _gi), "開始: 番組名の年が変わっても（'26 → '27）、毎週の番組の開始を、また出さない")
check("RADIO|モーニング娘井上春華のはるさんち" in _gs2["series"] and not any("26" in k or "27" in k for k in _gs2["series"] if "はるさんち" in k) and _gs2["series"]["RADIO|モーニング娘井上春華のはるさんち"] == "2026-12-04", "状態: 昔の記録のキーも、年を外したキーに直す（早い日付を残す）")

# ハロショ: 公式のRSSのカテゴリの呼び名が変わっても（2026-12 のリニューアル）分けられる。見たことの無い呼び名は、1回だけ知らせる
import fc_shop
_who, _cats, _gen = fc_shop.shop_classify(["グッズ", "名古屋", "大阪", "モーニング娘。'26"])
check(_cats == ["goods"] and _who == ["morningmusume"] and not _gen, "ハロショ: 新しい呼び名「グッズ」も、昔の「グッズ情報」と同じ goods")
check(fc_shop.shop_classify(["生写真"])[1] == ["photo"] and fc_shop.shop_classify(["店頭", "イベント"])[1] == ["shops", "event"] and fc_shop.shop_classify(["ショップ", "お知らせ"])[1] == ["shop", "news"], "ハロショ: 生写真・店頭・ショップ・イベント・お知らせ")
check(fc_shop.shop_classify(["お知らせ", "WebStore"])[2], "ハロショ: グループの印が無ければ general")
_mk = lambda g, cats, t="題名": {"guid": g, "title": t, "categories": cats, "date": "2026-12-09T10:00:00+09:00"}
_dir = tempfile.mkdtemp()
_shop_items = [_mk("a", ["お知らせ", "WebStore"]), _mk("b", ["グッズ", "大阪"])]
check(fc_shop.shop_notice(_shop_items, _dir) == 0, "ハロショ: 知っている呼び名だけなら、知らせない")
_shop_items2 = _shop_items + [_mk("c", ["ニュース", "グッズ"], "新しい呼び名"), _mk("d", [], "カテゴリ無し")]
check(fc_shop.shop_notice(_shop_items2, _dir) == 2, "ハロショ: 見たことの無い呼び名と、カテゴリが付かない記事を知らせる")
check(fc_shop.shop_notice(_shop_items2, _dir) == 0, "ハロショ: 同じものは、もう一度知らせない")

# ハロショ: 前は付いていたのに、出なくなったカテゴリ・印を知らせる（件数と日数の両方。一度に何十件も載る日があるため）
_d0 = _dt.datetime(2026, 12, 10, 12, 0, tzinfo=fc_shop.JST)
def _arts(spec):
    """spec: [(何日前, カテゴリ名のリスト)] を、新しい順の記事に"""
    return [{"guid": f"g{n}", "title": f"記事{n}", "categories": c, "date": (_d0 - _dt.timedelta(days=d)).isoformat()} for n, (d, c) in enumerate(spec)]
_busy = [(0, ["お知らせ"])] + [(1, ["グッズ", "大阪"])] * 45 + [(20 + 2 * k, ["お知らせ", "WebStore"]) for k in range(4)] + [(30 + k, ["グッズ"]) for k in range(5)]
check(fc_shop.shop_silent(_arts(_busy), set()) == {"label:WebStore": "WebStore"}, "ハロショ: 件数も日数も超えて出なくなった印（WebStore）だけ見つける")
_bulk = [(0, ["お知らせ"])] + [(1, ["グッズ"])] * 45 + [(12 + 5 * k, ["イベント", "店頭"]) for k in range(4)]
check(fc_shop.shop_silent(_arts(_bulk), set()) == {}, "ハロショ: 件数は多くても、日数が過去の間隔の範囲なら、知らせない（一括投稿で誤報にしない）")
check(fc_shop.shop_silent(_arts(_busy[:30]), set()) == {}, "ハロショ: 溜めた記事が少ない間は見ない")
check(fc_shop.shop_silent(_arts([(0, ["お知らせ"])] + [(1, ["グッズ"])] * 45), {"label:大阪"}) == {"label:大阪": "大阪"}, "ハロショ: 溜めた記事から消えた印も、出なくなった扱い")
_dir2 = tempfile.mkdtemp()
check(fc_shop.shop_notice(_arts(_busy), _dir2) == 1, "ハロショ: 出なくなった印を知らせる")
check(fc_shop.shop_notice(_arts(_busy), _dir2) == 0, "ハロショ: 同じものは、もう一度知らせない")
_back = [(0, ["お知らせ", "WebStore"])] + _busy[1:]
check(fc_shop.shop_notice(_arts(_back), _dir2) == 0 and fc_shop.shop_notice(_arts(_busy), _dir2) == 1, "ハロショ: また出たら備え直す（次に消えたら、また知らせる）")
# 公式がカテゴリを付け替えたとき、取り直した分は最新にする（題名・日付は、そのまま）
_xml = lambda cats: """<rss><channel><item><title>題</title><link>https://www.helloshop.info/?p=1</link><guid>https://www.helloshop.info/?p=1</guid><pubDate>Wed, 09 Dec 2026 10:00:00 +0900</pubDate>%s</item></channel></rss>""" % "".join(f"<category>{c}</category>" for c in cats)
_orig_get = fc_shop.shop_get
fc_shop.shop_get = lambda url, etag=None: (_xml(["グッズ", "掲載期間終了"]), "e2")
_it, _stt, _nw = fc_shop.update_wp({"items": [{"guid": "shop-1", "title": "題", "date": "2026-12-09T10:00:00+09:00", "sort": "x", "categories": ["グッズ情報"], "who": [], "cats": ["goods"], "general": True}], "etag": "e1"},
                                  "https://www.helloshop.info/feed", lambda t: (lambda r: (r, [x["guid"] for x in r]))(fc_shop.shop_parse(t)), 1)
fc_shop.shop_get = _orig_get
check(_nw == 0 and len(_it) == 1 and _it[0]["categories"] == ["グッズ", "掲載期間終了"] and _it[0]["cats"] == ["goods"], "ハロショ: 公式がカテゴリを付け替えたら、溜めた記事も最新にする")

# トップ: 一覧のフィードには、全部に「コピー」「確かめる」のボタンがある（アメブロ・YouTube・ハロショの、公式のRSSにも）
_src_idx = [{"site": "ameblo", "who": [{"type": "group", "label": "アンジュルム", "blogs": ["angerme-new", "angerme-ss-shin"]}]},
            {"site": "youtube", "who": [{"label": "ハロプロ公式", "channels": ["UCAnEQSCJ8zlKFlJ6Wb7sXDA"]}]}]
_top = rss.index_html(_feeds, _dt.datetime(2026, 12, 18, 12, 0), _src_idx)
_lis = re.findall(r"<li[ >].*?</li>", _top, re.S)
_rss_lis = [x for x in _lis if "<code>" in x]
check(len(_rss_lis) >= 5 and all('class="ck"' in x and 'class="cp"' in x for x in _rss_lis), "トップ: URL を載せた行は、全部に「コピー」「確かめる」のボタン")
check(_top.count('class="ck"') == len(_rss_lis) and "rssblog.ameba.jp/angerme-new/rss20.xml" in _top and "videos.xml?channel_id=UCAnEQSCJ8zlKFlJ6Wb7sXDA" in _top, "トップ: アメブロ・YouTube にもボタン")
check("/feedcheck?u=" in _top and 'querySelectorAll("item, entry")' in _top, "トップ: ほかのサイトのRSSは、中継（/feedcheck）で読む。Atom（YouTube）も読む")
_shop_top = _top[_top.index("ハロー！プロジェクト オフィシャルショップ（公式のRSS"):]
_shop_top = _shop_top[:_shop_top.index("</details>")]
_heads = re.findall(r'<p class="mute">([^<]*)</p><ul>', _shop_top)
_urls = re.findall(r"<code>(https://www.helloshop.info/[^<]*)</code>", _shop_top)
check(_heads == ["新着情報", "商品情報", "アーティスト別", "ショップ情報"], "トップ: ハロショは、公式のメニューと同じ4つの見出し（新着情報・商品情報・アーティスト別・ショップ情報）")
check(_urls[:3] == [f"https://www.helloshop.info/category/{x}/feed" for x in ("news", "info", "event")]
      and _urls[3:7] == [f"https://www.helloshop.info/category/{x}/feed" for x in ("goods-all", "photo", "goods", "mall")]
      and _urls[-1] == "https://www.helloshop.info/category/shop/feed" and len(_urls) == 18, "トップ: ハロショは、公式の導線の順（新着情報3・商品情報4・アーティスト10・ショップ1）")
import siteconf, fc_shop
_artists = dict(siteconf.SHOP_NAV)["アーティスト別"]
check([(p.split("/")[1], n) for n, p in _artists] == [(k, l) for k, l in fc_shop.SHOP_WHO], "トップ: アーティスト別は、取り込みの対応表（SHOP_WHO）と、タグのIDも名前も同じ")

# ハロショ: 店舗・販売（東京・名古屋・大阪・WebStore）は、カテゴリとは別の項目。「店舗」は画面から外れて、キーだけ残る
check(fc_shop.shop_stores(["グッズ", "東京", "名古屋", "大阪", "WebStore", "モーニング娘。'26"]) == ["tokyo", "nagoya", "osaka", "webstore"] and fc_shop.shop_stores(["お知らせ"]) == [], "ハロショ: 東京・名古屋・大阪・WebStore を、店舗・販売のキーにする")
check([n for _, n in fc_shop.SHOP_CATS] == ["お知らせ", "イベント", "その他グッズ", "生写真", "ショップ情報", "臨時店"] and "shops" not in dict(fc_shop.SHOP_CATS) and "shops" in fc_shop.SHOP_RETIRED, "ハロショ: カテゴリの名前は公式のメニューの呼び方。「店舗」は画面から外す")
check(fc_shop.shop_classify(["店舗"])[1] == ["shops"] and fc_shop.shop_classify(["グッズ情報", "生写真情報", "ショップ情報"])[1] == ["goods", "photo", "shop"], "ハロショ: 昔の呼び名（店舗・グッズ情報・生写真情報・ショップ情報）も、同じキー")
_srcx = _sel.make_source(tempfile.mkdtemp(), "helloshop", "ハロショ", "news", "新着", [{"guid": "a", "title": "t", "date": "2026-12-10T10:00:00+09:00", "sort": "x", "link": "https://x", "html": "", "categories": ["お知らせ", "東京"], "cats": ["news"], "who": [], "stores": ["tokyo"]}],
                         [], fc_shop.SHOP_CATS, store_info=fc_shop.SHOP_STORES, cat_hidden=list(fc_shop.SHOP_RETIRED.items()))
check([o["key"] for o in _srcx["store"]] == ["tokyo", "nagoya", "osaka", "webstore"] and _srcx["cat_hidden"] == [{"key": "shops", "label": "店舗"}], "選択肢: store・cat_hidden が出る")
check(fc_shop.shop_silent([{"guid": f"g{n}", "title": "x", "categories": ["グッズ", "店舗"] if n > 45 else ["グッズ"], "date": (_d0 - _dt.timedelta(days=n)).isoformat()} for n in range(60)], {"cat:shops"}) == {}, "ハロショ: 付かなくなった「店舗」は、出なくなったと知らせない")

# ハロショ WebStore: 公式にRSSが無いので、お知らせの一覧のページを読む（webstore.py）
import webstore
_art = lambda n, d, body: f'<article class="p-newsList-content__main" id="newsId-{n}"><section class="p-newsList-content__article"><p class="p-newsList-content__article-date-posted">{d}</p>{body}</section></article>'
_page = lambda *arts: '<main><article><div class="p-newsList-content"><h1>お知らせ</h1>' + "".join(arts) + "</div></article></main>"
_ws_arts = [_art(1, "2026.12.14", "<p><strong>12/26（土）販売開始商品</strong></p><hr><p>■生写真</p><ul><li><p>「A」</p></li></ul>"),
            _art(2, "2026.12.14", "<p><strong>【更新】12/19（土）販売開始商品</strong></p><p>● 『トートバッグ』</p>"),
            _art(3, "2026.12.10", "<p><strong>12/16（水）　リニューアルオープン</strong></p>")]
_rows = webstore.parse(_page(*_ws_arts))
check([r["title"] for r in _rows] == ["12/26（土）販売開始商品", "【更新】12/19（土）販売開始商品", "12/16（水） リニューアルオープン"] and [r["day"].isoformat() for r in _rows] == ["2026-12-14", "2026-12-14", "2026-12-10"], "WebStore: お知らせの見出しと日付を読む（ページの上が新しい）")
check(len({r["link"] for r in _rows}) == 3 and all(r["link"].startswith("https://webstore.helloshop.info/news/list#hr-2026") and "newsId" not in r["link"] for r in _rows), "WebStore: リンクは一覧のページ＋記事ごとに違う印（並び順の番号 #newsId-N は使わない）")
_shifted = webstore.parse(_page(_art(1, "2026.12.20", "<p><strong>新しいお知らせ</strong></p>"), *[a.replace(f'id="newsId-{n}"', f'id="newsId-{n + 1}"') for n, a in enumerate(_ws_arts, 1)]))
check({r["guid"] for r in _rows} <= {r["guid"] for r in _shifted} and {r["link"] for r in _rows} <= {r["link"] for r in _shifted}, "WebStore: 新しいお知らせが増えて、並び順の番号がずれても、guid・リンクは変わらない")
check(len(webstore.parse(_page(_ws_arts[0], _ws_arts[0]))) == 1, "WebStore: 同じ日の同じ見出しは、1つにする")
_ws_t = dt.datetime(2026, 12, 18, 12, tzinfo=rss.JST)
_it, _stt, _n = webstore.update(None, _ws_t, _page(*_ws_arts))
check(_n == 0 and len(_it) == 3 and [i["title"] for i in _it] == [r["title"] for r in _rows] and all(i["date"].endswith("12:00:00+09:00") for i in _it), "WebStore: 初回は、日付の正午。同じ日は、ページの上のほうが新しい")
_it2, _stt2, _n2 = webstore.update(_stt, _ws_t, _page(_art(1, "2026.12.17", "<p><strong>新着の告知</strong></p>"), *_ws_arts))
check(_n2 == 1 and _it2[0]["title"] == "新着の告知" and _it2[0]["date"] == _ws_t.isoformat() and [i["guid"] for i in _it2[1:]] == [i["guid"] for i in _it], "WebStore: 新しく載ったお知らせは、見つけた時刻で足す。出したものは、そのまま")
_it3, _, _n3 = webstore.update(_stt2, _ws_t, _page(_art(1, "2026.12.17", "<p><strong>【更新】新着の告知</strong></p>"), *_ws_arts))
check(_n3 == 1 and _it3[0]["title"] == "【更新】新着の告知" and any(i["title"] == "新着の告知" for i in _it3), "WebStore: 見出しが変わったお知らせは、新しいお知らせとして出る（出したものは、編集しない）")
_bad = False
try:
    webstore.update(_stt, _ws_t, "<html>書式が変わった</html>")
except ValueError:
    _bad = True
check(_bad, "WebStore: お知らせが1件も読めなければ、エラー（書式が変わった）")
# 通しで書く（取得は偽物にする）。取得に失敗したら、前回の状態で書く
_wout, _wst = tempfile.mkdtemp(), tempfile.mkdtemp()
_orig_ws = fc_shop.shop_get
fc_shop.shop_get = lambda url, etag=None: (_page(*_ws_arts), None)
_wf, _wsrc = webstore.build(_wout, _wst, "https://hello-rss.example", _ws_t)
_wxml = open(os.path.join(_wout, "webstore/news/all.xml"), encoding="utf-8").read()
check(_wf == [{"site": "webstore", "kind": "news", "name": "お知らせ", "url": "https://hello-rss.example/webstore/news/all.xml"}] and _wxml.count("<item>") == 3, "WebStore: フィード（webstore/news/all.xml）に3件")
check(_wsrc[0]["site"] == "webstore" and _wsrc[0]["who"] == [] and _wsrc[0]["cat"] == [] and _wsrc[0]["general"] is False and json.load(open(os.path.join(_wout, "data/webstore-news.json"), encoding="utf-8"))["items"][0]["title"].startswith("12/26"), "WebStore: 選んで作る RSS は、言葉だけ（人・カテゴリ・全体のものの項目は無い）")
def _down(url, etag=None):
    raise OSError("down")
fc_shop.shop_get = _down
_wout2 = tempfile.mkdtemp()
webstore.build(_wout2, _wst, "https://hello-rss.example", _ws_t)
check(open(os.path.join(_wout2, "webstore/news/all.xml"), encoding="utf-8").read().count("<item>") == 3, "WebStore: 取得に失敗したら、前回の状態で書く")
fc_shop.shop_get = _orig_ws
_top_ws = rss.index_html(_wf, _dt.datetime(2026, 12, 18, 12, 0), [])
check("RSSはありません。このサイトが作ります" in _top_ws and "https://hello-rss.example/webstore/news/all.xml" in _top_ws and _top_ws.count('class="ck"') == 18 + 1, "トップ: WebStore の欄（ボタンつき）")
check("ハロショ WebStore ― お知らせ" in rss.opml(_wf) and "/webstore/*" in rss.headers_file(), "WebStore: OPML と配信のヘッダーに入る")
check("ハロショ WebStore" in rss.about_page(_dt.datetime(2026, 12, 18, 12, 0)) and [s for s in _sel.SOURCE_ORDER][_sel.SOURCE_ORDER.index("helloshop") + 1] == "webstore", "WebStore: このサイトについて・選ぶ画面の並び順にも入る")


# e-LineUP!: 公式の Atom（Shopify）から作る（eline.py）
import eline
def _ent(eid, title, pub, link=None):
    return (f"<entry><id>{eid}</id><published>{pub}</published><updated>{pub}</updated><link rel='alternate' type='text/html' href='{link or eid}'/>"
            f"<title>{title}</title><author><name>担当者</name></author><content type='html'>&lt;p&gt;本文&lt;/p&gt;</content></entry>")
_atom = lambda *es: '<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><title>e-LineUP! - お知らせ</title>' + "".join(es) + "</feed>"
_el_es = [_ent("https://e-lineup.com/blogs/news/c", "ENPLEX × Hello! Project グッズ公開！", "2026-12-23T14:30:02+09:00"),
          _ent("https://e-lineup.com/blogs/news/b", "年末年始休業のお知らせ", "2026-12-23T02:15:00+09:00"),
          _ent("https://e-lineup.com/blogs/news/a", "★プレオープン★ &amp; お知らせ", "2026-12-23T02:00:00+09:00")]
_er = eline.parse(_atom(*_el_es))
check([r["title"] for r in _er] == ["ENPLEX × Hello! Project グッズ公開！", "年末年始休業のお知らせ", "★プレオープン★ & お知らせ"] and _er[0]["date"].isoformat() == "2026-12-23T14:30:02+09:00", "e-LineUP!: 題名・公開日時（時刻つき）を読む。&amp; は戻す")
check(len({r["guid"] for r in _er}) == 3 and all(r["link"].startswith("https://e-lineup.com/blogs/news/") for r in _er), "e-LineUP!: guid・リンクは、記事ごとに違う（公式の URL）")
_eit, _est, _en = eline.update(None, _atom(*_el_es))
check(_en == 0 and len(_eit) == 3 and _eit[0]["date"] == "2026-12-23T14:30:02+09:00" and _eit[0]["html"] == "" and _eit[0]["who"] == [] and "担当者" not in json.dumps(_eit, ensure_ascii=False), "e-LineUP!: 初回は公開日時のまま。本文・担当者名は持たない")
_eit2, _est2, _en2 = eline.update(_est, _atom(_ent("https://e-lineup.com/blogs/news/d", "新しいお知らせ", "2026-12-24T10:00:00+09:00"), *_el_es))
check(_en2 == 1 and _eit2[0]["title"] == "新しいお知らせ" and [i["guid"] for i in _eit2[1:]] == [i["guid"] for i in _eit], "e-LineUP!: 新しく載ったお知らせだけ足す。出したものは、編集しない")
_eit3, _, _en3 = eline.update(_est, _atom(*[e.replace("年末年始休業のお知らせ", "年末年始休業のお知らせ（修正）") for e in _el_es]))
check(_en3 == 0 and any(i["title"] == "年末年始休業のお知らせ" for i in _eit3) and not any("修正" in i["title"] for i in _eit3), "e-LineUP!: 公式が後から題名を直しても（同じ URL）、出したものは編集しない")
_ebad = 0
for _x in ("<html>書式が変わった</html>", _atom()):
    try:
        eline.update(_est, _x)
    except ValueError:
        _ebad += 1
check(_ebad == 2, "e-LineUP!: 読めない・1件も無いときは、エラー（書式が変わった）")
_eout, _est_dir = tempfile.mkdtemp(), tempfile.mkdtemp()
_orig_el = fc_shop.shop_get
fc_shop.shop_get = lambda url, etag=None: (_atom(*_el_es), None)
_ef, _esrc = eline.build(_eout, _est_dir, "https://hello-rss.example")
_exml = open(os.path.join(_eout, "e-lineup/news/all.xml"), encoding="utf-8").read()
check(_ef == [{"site": "e-lineup", "kind": "news", "name": "お知らせ", "url": "https://hello-rss.example/e-lineup/news/all.xml"}] and _exml.count("<item>") == 3 and "担当者" not in _exml, "e-LineUP!: フィード（e-lineup/news/all.xml）に3件。担当者名は出さない")
check(_esrc[0]["site"] == "e-lineup" and _esrc[0]["who"] == [] and _esrc[0]["cat"] == [] and _esrc[0]["general"] is False
      and json.load(open(os.path.join(_eout, "data/e-lineup-news.json"), encoding="utf-8"))["items"][0]["title"].startswith("ENPLEX"), "e-LineUP!: 選んで作る RSS の元データ（言葉だけ。人・カテゴリ・全体は無い）")
fc_shop.shop_get = _down
_eout2 = tempfile.mkdtemp()
eline.build(_eout2, _est_dir, "https://hello-rss.example")
check(open(os.path.join(_eout2, "e-lineup/news/all.xml"), encoding="utf-8").read().count("<item>") == 3, "e-LineUP!: 取得に失敗したら、前回の状態で書く")
fc_shop.shop_get = _orig_el
_top_el = rss.index_html(_ef, _dt.datetime(2026, 12, 23, 12, 0), [])
check("公式のAtomから、このサイトが作ります" in _top_el and "https://hello-rss.example/e-lineup/news/all.xml" in _top_el, "トップ: e-LineUP! の欄")
check("e-LineUP! ― お知らせ" in rss.opml(_ef) and "/e-lineup/*" in rss.headers_file(), "e-LineUP!: OPML と配信のヘッダーに入る")
check("e-LineUP!" in rss.about_page(_dt.datetime(2026, 12, 23, 12, 0)) and _sel.SOURCE_ORDER.index("e-lineup") == _sel.SOURCE_ORDER.index("webstore") + 1, "e-LineUP!: このサイトについて・選ぶ画面の並び順にも入る")


# ---- 人・グループ・カテゴリの見張り（roster.py）
import datetime as _dt
import roster as _roster
_rd = tempfile.mkdtemp()
_pm = {"1": ("angerme", "アンジュルム", "group"), "2": ("a_taro", "太郎", "member")}
_sch = [{"category": "TV"}, {"category": "RADIO"}]
_nw = [{"category": "NEWS"}, {"category": "EVENT"}]
_d0 = _dt.date(2026, 12, 1)
check(_roster.check("jproom", "JPROOM", "https://x", _pm, _sch, _nw, _rd, _d0) == [], "見張り: 初めては覚えるだけで知らせない")
check(_roster.check("jproom", "JPROOM", "https://x", _pm, _sch, _nw, _rd, _d0) == [], "見張り: 変わらなければ知らせない")
_pm2 = {**_pm, "3": ("rika", "島倉りか", "member"), "4": ("newg", "新グループ", "group")}
_l = _roster.check("jproom", "JPROOM", "https://x", _pm2, _sch + [{"category": "STAGE"}], _nw, _rd, _d0)
check(len(_l) == 3 and any("新しい人: 島倉りか" in x for x in _l) and any("新しいグループ: 新グループ" in x for x in _l) and any("新しいカテゴリ（スケジュール）: STAGE" in x for x in _l), "見張り: 新しい人・グループ・カテゴリを知らせる")
check(_roster.check("jproom", "JPROOM", "https://x", _pm2, _sch + [{"category": "STAGE"}], _nw, _rd, _d0) == [], "見張り: 同じものは、もう一度知らせない")
_pm3 = {**_pm2, "2": ("a_taro", "太郎", "unit")}
check(_roster.check("jproom", "JPROOM", "https://x", _pm3, _sch + [{"category": "STAGE"}], _nw, _rd, _d0) == [], "見張り: 所属・種別が変わっても知らせない")
_d1 = _d0 + _dt.timedelta(days=10)
check(_roster.check("jproom", "JPROOM", "https://x", _pm2, _sch, _nw, _rd, _d1) == [], "見張り: 消えてすぐは知らせない（猶予）")
_d2 = _d0 + _dt.timedelta(days=15)
_l = _roster.check("jproom", "JPROOM", "https://x", _pm2, _sch, _nw, _rd, _d2)
check(len(_l) == 1 and "出なくなったカテゴリ（スケジュール）: STAGE" in _l[0], "見張り: 出なくなったカテゴリを知らせる")
check(_roster.check("jproom", "JPROOM", "https://x", _pm2, _sch, _nw, _rd, _d2) == [], "見張り: 出なくなったものは、一度だけ")
check(_roster.check("jproom", "JPROOM", "https://x", _pm2, _sch + [{"category": "STAGE"}], _nw, _rd, _d2) == [], "見張り: また出ても知らせない（新しくはない）")
_roster.check("upfront", "UF", "https://u", _pm, _sch, _nw, _rd, _d0, {"x"})
_l = _roster.check("upfront", "UF", "https://u", _pm2, _sch, _nw, _rd, _d0, {"x"})
check(any("hp_people.txt に無い" in x for x in _l), "見張り: アップフロントは、名簿に無い人を、そう書いて知らせる")
check(_roster.notice("jproom", "JPROOM", []) == 0, "見張り: 知らせることが無ければ、何も出さない")

print(f"\nall {ok} ok")
