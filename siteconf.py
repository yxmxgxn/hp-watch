"""サイトごとの設定と、ページの URL・ページを作るための入れ物（rss.py から分けたもの）"""
import datetime as dt

import radiko
import sitemeta


SITES = {
    "hp": {"label": "ハロプロ", "base": "https://helloproject.com", "by_group": True, "official": "ハロー！プロジェクト",
           "urls": {"news": "https://helloproject.com/news/", "media": "https://helloproject.com/schedule/", "today": "https://helloproject.com/schedule/"}},
    "jproom": {"label": "JPROOM", "base": "https://www.jp-r.co.jp", "by_group": False, "official": "J.P ROOM", "urls": {"*": "https://www.jp-r.co.jp/"}},
    "upfront": {"label": "アップフロント", "base": "https://up-front-create.com", "by_group": False, "official": "アップフロントクリエイト", "urls": {"*": "https://up-front-create.com/"}},
}


KINDS = {"news": "お知らせ", "media": "MEDIA", "today": "今日の予定"}


WEEK = "月火水木金土日"


def md(date):
    d = dt.date.fromisoformat(date)
    return f"{d.month}/{d.day}({WEEK[d.weekday()]})"


TODAY_PAGES = {}   # サイト → 今日の予定のページの、日ごとの中身（build_site が足す）


NOW_TV = []        # 今、見られる TVer の回（/now/ のページ。build_site が足す）


NOW_RADIO = []     # 今、聴ける radiko のタイムフリー（同上）


RADIO_CHECK = {}  # 番組名 → {局のID（または局名）: {"name", "airings": {公式の日付: 開始}}}（ダッシュボードの「ラジオの訂正」の元。build_site が足し、main が data/radio_check.json にする）
RADIO_SCAN = {}   # 番組名 → 公式が、その番組の局としている局のID（ほかの局も放送していないかを探すもの。build_site が足し、main が読む）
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
