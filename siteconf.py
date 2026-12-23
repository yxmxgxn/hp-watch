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


# ハロショ WebStore（公式にRSSが無い。お知らせの一覧のページから作る: webstore.py）
WEBSTORE = {"label": "ハロー！プロジェクト オフィシャルショップ WebStore", "title": "ハロショ WebStore",
            "base": "https://webstore.helloshop.info", "list": "https://webstore.helloshop.info/news/list"}


# e-LineUP!（e-lineup.com。Shopify。公式の Atom から作る: eline.py）
ELINE = {"label": "e-LineUP!", "title": "e-LineUP!", "base": "https://e-lineup.com", "list": "https://e-lineup.com/blogs/news",
         "atom": "https://e-lineup.com/blogs/news.atom"}


# ハロショ（helloshop.info）の公式の導線（2026-12 のリニューアル後のメニュー）。トップの一覧は、これと同じ並びで、公式のRSSを載せる。
# 公式のメニューが変わったら、ここを直す。(名前, 公式のパス)。RSS は、パスの末尾に /feed。
# 「Web Store 限定」は、公式では固定ページ（/mall-only。RSS は無い）。同じ WebStore の印の付いた記事の RSS（/category/mall/feed）を使う
SHOP_NAV = [
    ("新着情報", [("ALL", "category/news"), ("お知らせ", "category/info"), ("イベント", "category/event")]),
    ("商品情報", [("ALL", "category/goods-all"), ("生写真", "category/photo"), ("その他グッズ", "category/goods"), ("Web Store 限定", "category/mall")]),
    ("アーティスト別", [("モーニング娘。'26", "tag/morningmusume"), ("アンジュルム", "tag/angerme"), ("Juice=Juice", "tag/juicejuice"),
                   ("つばきファクトリー", "tag/tsubakifactory"), ("BEYOOOOONDS", "tag/beyooooonds"), ("OCHA NORMA", "tag/ocha-norma"),
                   ("ロージークロニクル", "tag/rosychronicle"), ("ハロプロ卒業メンバー", "tag/sotsugyo"), ("ハロプロ研修生", "tag/kensyu"), ("その他", "tag/other")]),
    ("ショップ情報", [("ショップからのお知らせ", "category/shop")]),
]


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
