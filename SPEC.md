# hello-rss 仕様（引き継ぎ用）

ハロプロ関連の公式サイトの予定・お知らせを、RSS とページで読めるようにする、非公式のサイト（https://hello-rss.karin-archive.com/）。
このファイルは、**今の仕様**と、**何を読んで（参照）、何を書くか（編集）**をまとめたもの。経緯は書かない。細かい説明（運用・設定・各機能のくわしい挙動）は `README.md`。`radio/`（NAS の録音）は別の仕組みで、`radio/README.md`。

## 1. 全体の流れ

```
入力（読む）                 処理（GitHub Actions / Worker）            出力
─────────────────────       ─────────────────────────────────         ─────────────────────
公式サイトの JSON  ─────►   rss.py ─► public/（フィード・ページ・data/） ─► Cloudflare Worker が配る
radiko の番組表・ページ ──►   tver.py ─► state/tver_episodes.json（回ごとの TVer）  （hello-rss.karin-archive.com）
TVer の検索（ブラウザ） ──►   Worker の時計（cron）が、上の作業を決まった時刻に呼ぶ
手で書く manual/*.json ───►
```

- **記憶（状態）は、`state/` のファイルだけ**。KV などは使わない。作業のたびに、`state/` をコミットする。
- 配るのは、タイトルとリンクだけ（本文・画像は持たない）。
- 公開用のファイル（`public/`）は、コミットしない。`rss.yml` が作って、Cloudflare に送る。

## 2. ファイルと、読む・書く関係

### 2-1. コード

| ファイル | 役割 | 読む | 書く |
|---|---|---|---|
| `rss.py` | フィードと `data/` を作る（お知らせ・MEDIA・今日の予定の組み立てと `main`）。ページは `pages.py`、ほかの源は `fc_shop.py` | 公式の JSON、`state/`、`manual/*.json`、`hp_people.txt`、radiko | `public/`、`state/rss_*.json`、`state/radiko_seasons.json` |
| `fc_shop.py` | ファンクラブ・ハロショ・アメブロ・YouTube の取得と整形（`rss.py` から呼ぶ） | upfc.jp・helloshop.info・アメブロ・YouTube | `state/rss_fc*.json`、`state/rss_helloshop.json`、`state/youtube_channels.json` |
| `eline.py` | e-LineUP! のお知らせ（公式の Shopify の Atom を読む）。フィードと、選んで作る RSS の元データ（`rss.py` から呼ぶ） | `e-lineup.com/blogs/news.atom` | `state/rss_e-lineup.json` |
| `webstore.py` | ハロショ WebStore のお知らせ（公式にRSSが無い。お知らせの一覧のページを読む）。フィードと、選んで作る RSS の元データ（`rss.py` から呼ぶ） | `webstore.helloshop.info/news/list` | `public/webstore/`、`state/rss_webstore.json` |
| `roster.py` | 公式（ハロプロ・JPROOM・アップフロント）の、新しい人・グループ・カテゴリ、出なくなったカテゴリの見張り（Discord に知らせる）。`rss.py` の `build_site` から呼ぶ | 公式の名簿（プロフィール）・スケジュール・お知らせ、`state/roster_seen.json` | `state/roster_seen.json`、Discord |
| `common.py` | `rss.py` と `fc_shop.py` が共に使う小さな部品（`write`・`save_state`・`rss_xml`・取得失敗の見張り `HEALTH`） | なし | なし |
| `links.py` | 番組のリンク（TVer・radiko・Spotify・YouTube）、公式の読み替え（`manual/radio_fixes.json`）、番組表と合わない番組の通知（`rss.py` から呼ぶ） | `manual/programs.json`・`sources.json`・`radio_fixes.json`、radiko | なし（通知だけ） |
| `pages.py` | 一覧ページ・OPML・about・今日の予定・いま見られる・聴けるものの各ページ（HTML・CSS・JS）（`rss.py` から呼ぶ） | `rss.py` から受け取る中身 | なし（文字列を返す） |
| `siteconf.py` | サイトごとの設定（`SITES`・`KINDS`）、ページの URL、ページを作るための入れ物（`TODAY_PAGES`・`NOW_TV` など。`build_site` が足し、`pages.py` が読む） | なし | なし |
| `hpwatch.py` | 公式サイトの JSON の取得と正規化（`rss.py` が使う） | 公式の JSON | `state/helloproject.json` などの記録 |
| `radiko.py` | radiko の局・番組表・番組ページ・リンク作り | radiko の API | `state/radiko_seasons.json`（`rss.py` 経由） |
| `tver.py` | 放送後の TVer のエピソードを探す（Playwright） | 公式の予定（`rss.py` と同じ）、`manual/programs.json` | `state/tver_episodes.json`、`manual/programs.json`（番組ページを足す） |
| `selectable.py` | 「選んで作る RSS」の元データと画面 | `rss.py` から受け取る記事 | `public/data/*.json`、`public/custom/` |
| `sitemeta.py` | `<head>`・OGP・フッター・共通の文言 | なし | なし |
| `watcher/src/index.js` | Worker の入口と「時計」（cron） | GitHub の API | GitHub の Actions を呼ぶ |
| `watcher/src/custom.js` | `/custom.xml`（選んで作る RSS） | `public/data/` | なし |
| `watcher/src/import.js` | `/import`（ダッシュボード。鍵つき。タブ2つ: 「番組のリンク」＝テレビ・ラジオの番組の、TVer・radiko の番組のページを入れる／「ラジオの訂正」＝公式のラジオの予定と、いまの radiko の番組表を見比べて、訂正を足す・取り下げる） | `data/programs.json`、`data/radio_check.json`、`manual/programs.json`、`manual/radio_fixes.json` | `manual/programs.json`・`manual/radio_fixes.json` を GitHub に書き、`rss.yml` を呼ぶ |
| `watcher/src/ameblo.js`・`youtube.js` | アメブロ・YouTube を、取りに来たときに取る（保存しない） | 公式の RSS | なし |
| `watcher/src/feedcheck.js` | `/feedcheck?u=`（トップの「確かめる」ボタンが、ほかのサイトの公式のRSSを読むための中継。ブラウザからは CORS で読めない）。取りに行くのは、許可した公式のRSS（ハロショの `SHOP_NAV` のもの・アメブロ・YouTube）の URL の形だけ。ほかは400 | 公式のRSS | なし |
| `watcher/src/report.js` | `/report`（このサイトについての連絡フォーム） | なし | 作者への通知 |

### 2-2. 手で編集するファイル

| ファイル | 中身 | 誰が読む |
|---|---|---|
| `manual/programs.json` | 番組ごとの TVer の番組ページ（`tver`）と、TVer に無い印（`no_tver`）。`tver.py` も、見つけたら足す | `rss.py`（番組のリンク）、`tver.py` |
| `manual/sources.json` | 番組ごとの Spotify・YouTube（チャンネル）・radiko のポッドキャストのページ。**公式の予定にある番組だけ** | `rss.py`（番組のリンク）、`episodes.py` |
| `manual/radio_fixes.json` | 公式のラジオの予定の、手での訂正（`fixes`）。`kind` で3種類: `replace`（公式の局が間違っている。既定）・`skip`（その日だけ、その局はお休み。`date` つき）・`add`（公式に無い局を、毎週足す。遅れ局など）。Discord の通知を見て足す | `rss.py`（`radiko.py` に渡す） |
| `mute.txt` | スケジュールの Discord 通知から外すタイトル（正規表現。1行1つ） | `hpwatch.py` |
| `hp_people.txt` | アップフロントの「人」の選択肢を、ハロプロ関係の人に絞る名簿（1行に1人）。名簿に無い人の記事は、消えない | `rss.py`（アップフロントだけ） |
| `radiko.py` の `ALIAS` | 公式の局名 → radiko の局 ID（書き方が違う局） | `radiko.py` |
| `fc_shop.py` の `YT_CHANNELS` | YouTube の公式チャンネルと、今の事務所に所属している人の個人チャンネル | `fc_shop.py` |

### 2-3. 自動で書くファイル（手で触らない）

| ファイル | 書く人 | 中身 |
|---|---|---|
| `state/tver_episodes.json` | `tver.py` | 放送ごとの TVer のエピソード（`guid`・`air`・`until`・`links`・`match`・`rule`） |
| `state/tver_prefetch.json` | `tver.py` | 番組のページを前もって探して、見つからなかった番組と日付（数日おいて探し直す） |
| `state/rss_media_{hp,jproom,upfront}.json` | `rss.py` | 新着（MEDIA）の記事。**最初に作ったときの本文を、そのまま持つ** |
| `state/rss_today_{hp,jproom,upfront}.json` | `rss.py` | 今日の予定のフィードの記事（その日の分を、最初に作ったときのまま） |
| `state/rss_news_*.json`・`rss_fc*.json`・`rss_helloshop.json` ほか | `rss.py` | お知らせ・ファンクラブ・ハロショなど、各フィードの記録 |
| `state/shop_labels_notified.json` | `fc_shop.py` | ハロショのカテゴリ名で、見たことが無くて知らせたもの（同じ呼び名は1回だけ知らせる） |
| `state/roster_seen.json` | `roster.py` | サイトごとに、見たことのある人・グループ（キー→名前・種別）と、お知らせ・スケジュールのカテゴリ（最後に見た日）、出なくなったと知らせたもの。**初めてのサイトは、覚えるだけで知らせない** |
| `state/rss_e-lineup.json` | `eline.py` | e-LineUP! のお知らせ（題名・URL・公開日時。最初に見つけたときのまま） |
| `state/rss_webstore.json` | `webstore.py` | ハロショ WebStore のお知らせ（見出し・日付・リンク。最初に見つけたときのまま） |
| `state/radiko_withdraw_notified.json` | `rss.py` | 訂正の取り下げを知らせた日（訂正ごと） |
| `state/radiko_extra.json` | `rss.py` | 遅れ局の探し直しの記録（番組ごとの、探した日・見つかった局・候補の中身〔`cands`〕） |
| `state/radiko_seasons.json` | `rss.py` | 「局＋番組名」→ radiko の番組ページの番号（無かった番組は `""` と調べた日） |
| `state/youtube_channels.json` | `rss.py` | YouTube のチャンネル ID（一覧に足したときの1回だけ引く） |
| `state/helloproject.json`・`jproom.json` | `hpwatch.py` | 公式の予定の記録（単発・毎週・イベント） |

## 3. 出力（公開されるもの）

- **トップの一覧**: URL を載せた行は、全部に「コピー」「確かめる」のボタンを付ける（`feed_li`。自分のフィードも、アメブロ・YouTube・ハロショの公式のRSSも）。自分のフィードは直接、ほかのサイトのRSSは `/feedcheck` 経由で読む（RSS も Atom も読む）。ハロショは、公式のメニュー（2026-12 のリニューアル後）と同じ並びで、公式のRSS 18本（`siteconf.py` の `SHOP_NAV`）: 新着情報（ALL＝`/category/news`・お知らせ＝`/category/info`・イベント＝`/category/event`）／商品情報（ALL＝`/category/goods-all`・生写真・その他グッズ＝`/category/goods`・Web Store 限定）／アーティスト別（`/tag/{ID}` の10）／ショップ情報（`/category/shop`）。**公式のメニューが変わったら `SHOP_NAV` を直す**（`/feedcheck` の許可リストも）。「Web Store 限定」は、公式では RSS の無い固定ページ（`/mall-only`）なので、同じ WebStore の印の付いた記事のRSS（`/category/mall/feed`）で代える。グループ・店舗・人名・言葉で絞るのは、選んで作る RSS。

- **フィード**（`/{site}/news/*.xml`・`/{site}/media/*.xml`・`/{site}/today.xml` ほか。`site` は `hp`・`jproom`・`upfront`。ファンクラブ・ハロショ・アメブロ・YouTube もある）。一覧は、トップページと `all.opml`。
- **ページ**: `/`（一覧）、`/about/`、`/custom/`（選んで作る RSS）、`/now/`・`/now/jproom/`・`/now/upfront/`・`/now/group/{グループ}/`（いま見られる・聴けるもの。グループごとはハロプロだけ）、`/today/`（ハロプロ）・`/today/jproom/`・`/today/upfront/`（今日の予定）、`/import`（ダッシュボード）。
- **データ**（`/data/`）: `radio_check.json`（ダッシュボードの「ラジオの訂正」の元）・`options.json`・`{site}-{kind}.json`（選んで作る RSS の元）、`programs.json`（番組のリンクを入れる番組の一覧）、`watch.json`（公式の ETag）。
- **Worker のルート**: `/custom.xml`（選んで作る RSS）、`/feedcheck`（トップの「確かめる」の中継）、`/import`（ダッシュボード）、`/report`（連絡フォーム）。それ以外で、ファイルが無いパスは、トップへ 302。

## 4. 作業と時刻（Cloudflare の Cron Trigger が呼ぶ。GitHub の cron は使わない）

| 作業（`.github/workflows/`） | いつ | 何をする |
|---|---|---|
| `rss.yml` | 15分ごとの検知で、公式の JSON の ETag が変わったとき／ハロショが更新されたとき／毎朝 5:00 JST／ほかの作業が変更をコミットしたとき | `rss.py` を回して、`public/` を作り、Cloudflare に公開し、`state/` をコミット |
| `tver.yml` | 5:00・12:00・18:00・23:30 JST（1日4回） | `tver.py`。変わったら、`state/tver_episodes.json` をコミットして、`rss.yml` を呼ぶ |

- 公式（ハロプロ・JPROOM・アップフロント）は、**同じ版（`versionDir`）で、10分刻みで作り直される**。こちらの検知は15分ごとで、JSON のヘッダー（ETag）だけを見る。
- 12:00・23:30 の呼び出しは、15分ごとの検知の実行の中で、時刻を見て呼ぶ（cron の数は3つのまま）。
- 手で回すときは、`workflow_dispatch`（`gh api -X POST repos/yxmxgxn/hp-watch/actions/workflows/rss.yml/dispatches -f ref=main`）。

## 5. 仕様（ルール）

### 5-1. フィード
- **最初に出したあとは、編集しない**。MEDIA の記事は、最初に見つけたときの本文を `state/` に保存して、そのまま出す。今日の予定の記事も、その日の分を、最初に作ったとき（5:00 JST 以降）のまま出す。
- 今日の予定の記事の先頭に、「最新の内容を見る」（`/today/#d-日付` へのリンク）を付ける（リーダーは、最初の記事を持ち続けるため）。
- **MEDIA**（TV・RADIO・MAGAZINE・WEB）: 新しく載った**単発**の予定（だいたい1週間前に載る）。毎週・毎月の番組は含めない（公式の「毎週」「毎月」「第2木曜日」などの印か、公式のレギュラー登録）。印が無くても、**同じ局の同じ番組が、連続する週（前の放送から8日以内）に、3つ以上の別の日にあれば、毎週の番組として入れない**（`series_ids`。局は区別する。テレビ・ラジオだけ。WEB・雑誌は、1件ずつが別の記事なので対象外）。放送日を過ぎてから載ったテレビ・ラジオは出さない（WEB・雑誌は「掲載済」で出す）。
- **毎週の番組の開始**: 毎週の番組（印のあるもの・連続する週のもの）が、初めて載ったとき（`state/rss_media_*.json` の `series` に、番組のキー〔種類＋番組名。局は区別しない〕が無いとき）は、いちばん早い1件を「毎週の番組」の印つきで、1回だけ出す。最初の放送が今日より前なら、出さない。この仕組みを入れた最初の回は、いま見えている番組を、すべて「始まっている」ことにする（出さない）。
- **番組名の年**: 公式は、毎年の初めに、番組名の「モーニング娘。'26」を「'27」に変える。同じ番組なので、番組のキー（`links.norm_name`）では、モーニング娘。の年を外す（「20周年」など、年でないものは外さない）。昔の記録（`series`）のキーも、読むときに同じ形に直す。外さないと、年が変わった日に、既存の毎週の番組が「新しく始まった」と出る（2027-01-01 に、はるさんち・モーニング女学院で起きた）。
- **整理**: すでに出した記事のうち、毎週の番組・連続する週の番組の、2件目以降は、`update_media` が、記事の一覧（`state/rss_media_*.json`）から外す（いちばん早い1件だけ残す）。

### 5-2. リンクの種類と、付く場所
| 種類 | 例 | フィードの記事 | 今日の予定のページ |
|---|---|---|---|
| **番組のリンク**（分かっている番組だけ。無ければ付けない） | TVer の番組ページ（`/series/…`）、radiko の番組ページ（`/r_seasons/…`）、Spotify・YouTube のチャンネル、radiko のポッドキャスト | 付く（最初に出すとき） | 付く（すべての行） |
| **回ごとのリンク** | TVer のエピソード | **付かない** | 付く |
| radiko のタイムフリー（その局のその回） | `https://radiko.jp/share/?sid=局&t=開始` | 付く（最初に出すとき） | 付く。**番組の終了の30分後まで、ブラウザが隠す**（`data-from`）。明日以降の行には出さない |

生放送のリンクは、付けない（スマホで、スマホ版のトップに飛ぶため）。

### 5-3. TVer（`tver.py`）
- **探す項目**: 放送日から3日以内の、テレビの予定（新しく載った単発と、毎週・毎月の番組の1回分）。番組名で、TVer の検索ページをブラウザで読む。
- **選び方**: 番組名と**同じ放送日**の回だけ付ける（ラベル「TVer」）。前後の日の回・先週分・前の回は付けない。毎週の番組は、最速の局の放送の日時を基準に、回を決める（`cycle_pick`）。遅れて放送する局の分も、同じ回なら付ける（最速の局の放送から6.5日以内。それ以上なら先週の回なので付けない）。
- **TVer の検索結果の書式が変わったら**、放送日が1行も読めない。そのときは、昔の分を外さず、ログに警告を出す（`parse_row` を直す）。
- **番組ページ**: 見つかったエピソードのページから、`/series/…` を取って、`manual/programs.json` の `tver` に足す。`no_tver: true` の番組は探さない。
- 期限: 放送日の3日後（`until`）。選び方を変えたら、`RULE` の数字を上げる（昔の分を、1回、探し直す）。

### 5-4. radiko（`radiko.py`）
- **局**: 公式の局名（「FM石川「番組」」の「」の前）→ radiko の局 ID。`ALIAS` → 局名の一致 → 包含、の順。引けない局（JFN のネット・コミュニティ FM など）は、リンクなし。
- **番組表**: 局ごとの週間番組表（`api.radiko.jp/program/v3/weekly/{局}.xml`）で、その時刻の番組を探す。**番組名が、公式の番組名と合うかを確かめる**（`title_match`）。合わなければ、前後2時間で、合う番組を探して使う。見つからず、違う番組だと分かれば、リンクなし。公式の局が間違っている番組は、`manual/radio_fixes.json`（手で書く読み替え表）に足す。番組表と合わない番組は、`rss.yml` が Discord に通知する（ほかの局の候補つき。自動では使わない）。英字だけの名前の違いは、確かめられないのでそのまま。番組表の外は、公式の時刻のまま。`ts_in_ng`（タイムフリー不可）の番組は、リンクなし。
- **番組ページ**: 番組表の放送ごとの ID から、スマホ向けのエピソードのページ（`/mobile/events/ID`。スマホの UA で取る）を開き、中の `/r_seasons/番号` を読む。「局＋番組名（`(1)`・`(2)` の番号を除く）」ごとに、`state/radiko_seasons.json` に記憶する。無かった番組は、7日あとに探し直す。長時間の番組（`(1)(2)(3)` に分かれるもの）は、引けないことがある。
- 番組ページの一覧は、キー局（最初に放送する局）の回が並ぶ（確認は1例）。
- **手での訂正の見え方**: 訂正した行・リンクには、**【訂正】**の目印を付ける（今日の予定・いま見られる・聴けるもの）。`skip` は、その日の、その局のリンクを付けず、行に「【訂正】局名: この回はお休み」を出す。`add` は、**公式の放送から `delay_days` 日あと**（既定0。前後12時間）に、その局の番組表にある、番組名が合う回のリンクを付ける（遅れ局の遅れ日数を記録しておく）。フィードの記事は、最初に出すときの分だけ（あとから編集しない）。`skip` は日付が過ぎたら効かなくなる
- **ダッシュボードの「ラジオの訂正」**: `rss.py` が `data/radio_check.json`（`radio_check_data`）を毎回書く。番組ごとに、公式の局・放送日・開始と、いまの番組表での状態（合う・合わない・番組表の外・訂正済み・局が引けない）、radiko で確かめるリンク、ほかの局の候補（探し直しの記録 `state/radiko_extra.json` の `cands`。遅れの日数の案つき）。画面のボタン: 今回だけお休み（`skip`＋日付）・毎週外す（`skip`・日付なし）・毎週で足す（`add`＋`delay_days`。同じ遅れの局は、まとめて）・代わりにする（`replace`）・取り下げ。保存は `manual/radio_fixes.json` を GitHub に書いて `rss.yml` を呼ぶ。日付つきの `skip` は、日付から14日過ぎたら整理する
- **訂正の取り下げの通知**（`links.py` の `withdraw_candidates`・`radio_withdraw_notice`）: 手で訂正したことが、公式の予定の側で直っていたら、Discord に知らせる。日付つきお休み＝公式がその回を外した（今日の2日先までの日付だけ見る。公式は1週間前に載せるので、先はまだ載っていないだけ）／毎週お休み＝公式から、その局が無くなった／足した局＝公式にも載った／読み替え＝間違っていた局が無くなった（または正しい局が載った）。ダッシュボードでは、その訂正に「公式が直したようです」と出る。取得に失敗したサイトがある回は見ない。同じものは7日あとに、もう一度。記録は `state/radiko_withdraw_notified.json`
- **公式に無い放送**（ダッシュボードの確認用データ）: radiko の番組表にはあるのに、公式の予定に無い放送。毎週の番組（公式が、同じ曜日・同じ時刻で2回以上載せているもの）だけ、今日の2日先まで。出演する回だけを載せる番組・帯番組は見ない。通知はしない（画面だけ）
- **ほかの局の探し直し**（`links.py` の `radio_extra_scan`）: 公式の局が合っていても、遅れ局が載っていないことがある。今日の前後のラジオ番組を、全局の番組表で探し（`same_program`。厳しい照合）、公式に無い局が見つかったら Discord に知らせる（自動では載せない）。新しく載った番組はすぐ、ほかは28日ごと（1回40番組まで）。記録は `state/radiko_extra.json`
- **地域**: 無料で聴けるのは、自分の地域の局だけ。ほかの地域は、エリアフリー（有料）。

### 5-4b. ハロショ（`fc_shop.py`）
- 公式の WordPress の RSS（`/feed`）の、題名・リンク・時刻・カテゴリ名を溜める。**2026-12 のリニューアル**で、公式の画面は「お知らせ」「イベント」の2つが前に出た（`/category/news` は「ALL」、お知らせは `/category/info`、イベントは `/category/event`）。RSS のカテゴリ名は、「お知らせ」「イベント」はそのまま、「グッズ情報→グッズ」「生写真情報→生写真」「ショップ情報→ショップ」「店舗→店頭」に変わった。
- 分け方（`shop_classify`・`shop_stores`）: 公式のRSSの呼び名 → キー（`SHOP_CAT_LABELS`）。新旧の呼び名を同じキー（`news`・`event`・`goods`・`photo`・`shop`・`shops`・`extra`）にする。溜めた記事は、作り直すたびに、今の対応表で分け直す。
- **選んで作る RSS の項目**: ①カテゴリ（`SHOP_CATS`: お知らせ・イベント・その他グッズ・生写真・ショップ情報・臨時店。名前は公式のメニューの呼び方。キーは変えない＝保存済みの URL が使える）。②**店舗・販売**（`SHOP_STORES`: 東京・名古屋・大阪・WebStore。リニューアルで、「店舗」の代わりに付くようになった。`store=` で指定。カテゴリとは別の項目で、カテゴリと「かつ」。同じ項目の中は「どれか」）。③「店舗」（`shops`）は、リニューアルで付かなくなったので、画面から外した（`SHOP_RETIRED`。`cat=shops` の昔の URL は、受け付ける＝`cat_hidden`）。出なくなったカテゴリの見張りも、これは見ない。
- **付け替え**: 公式は、載せたあとにカテゴリ・タグを付け替える（リニューアルのとき、掲載期間が終わったとき〔`掲載期間終了`〕）。取り直した分（1ページ目）は、溜めた記事のカテゴリ・タグを最新にする（題名・日付は変えない）。
- **見張り**（`shop_notice`）: Discord に1回ずつ知らせる。(1) 対応表に無い呼び名（`SHOP_STORES` の店舗・販売、`SHOP_STATUS_LABELS` の状態の印も含めて、知らないもの）が出たとき。(2) カテゴリが1つも付かない記事が出たとき。(3) **前は付いていたのに、出なくなったカテゴリ・印**（`shop_silent`）: カテゴリは新旧の呼び名をまとめたキー、印は東京・名古屋・大阪・WebStore。その最後の記事より新しい記事が40件より多く、**かつ**最新の記事より `max(14日, 過去の最大の間隔×2)` 日より前のとき。一度に何十件も載る日があるので、件数だけでは見ない。溜めた記事が40件に届かない間と、過去3回に満たない分類は見ない。また出たら備え直す。知らせが来たら、`SHOP_CATS`・`SHOP_CAT_LABELS`・`SHOP_STORES`・`SHOP_WHO`・`SHOP_STATUS_LABELS` を直す（`/feed` と `/category/info/feed`・`/category/event/feed` で確かめる）。

### 5-4d. e-LineUP!（`eline.py`）
- 公式（Shopify）の Atom（`https://e-lineup.com/blogs/news.atom`）を読んで、フィード `/e-lineup/news/all.xml` と、選んで作る RSS（`site=e-lineup`。**言葉だけ**）を作る。
- 持つのは、題名・URL・公開日時（`published`。時刻つきなので、そのまま使う）だけ。本文・担当者名（個人名）は持たない。
- **タグ（カテゴリ）は、公式の記事に付いていない**（2026-12 時点）。人・グループ・カテゴリの絞り込みは付けていない。付いたら考える（題名の言葉から決める案もあるが、題名に名前が無い記事が漏れる）。
- guid・リンクは、公式の記事の URL。公式が URL を変えたら、新しい記事として出る（2026-12-23 時点で、1件が `/blogs/news/テスト` のまま）。公式が後から直した記事（`updated`）は、編集しない。
- ETag が毎回変わる（中身が同じでも）ので、検知には使わない。`rss.yml` が動くたびに取る（Atom は最新の数件で、軽い）。e-LineUP! だけが更新されたときの反映は、次の実行まで。
- 取得に失敗したとき・記事が1件も読めないとき（書式の変更）は、前回の状態で書き、`HEALTH` が Discord に知らせる。状態がまだ無いときは、失敗にする。
- 旧 e-LineUP!Mall の後のオンラインストア。ハロショ・ハロショ WebStore との棲み分けは、記事からは読み取れない（しばらく見て決める）。

### 5-4c. ハロショ WebStore（`webstore.py`）
- 公式にRSSが無い。お知らせの一覧（`/news/list`）は、**全件が1ページに並ぶ**（`?page=2` も同じ中身。2026-12 で6件）。ここを読んで、フィード `/webstore/news/all.xml` と、選んで作る RSS（`site=webstore`。言葉だけ）を作る。
- 題名は見出し（最初の `<strong>`）、日付は掲載日。時刻の決め方は、ファンクラブと同じ（初回と古いものは日付の正午、新しいものは見つけた時刻）。同じ日は、ページの上のほうが新しい。
- **リンク**: お知らせごとの URL が無い。公式の `#newsId-N` は一覧の並び順の番号で、新しいお知らせが載るとずれるので、**使わない**。一覧のページに、記事ごとに違う `#hr-日付-ハッシュ` を付ける（ページは普通に開く。リーダーがリンクで重複を判定しても、潰れない）。guid は日付と見出しのハッシュ。
- 見出しが変わったお知らせ（【更新】など）は、新しいお知らせとして出る（出したものは、編集しない）。
- 更新の印（ETag・Last-Modified）が無く、HEAD も使えない。`rss.yml` が動くたびに一覧を取る（1日に十数回。5:00 の次が10時ごろになることがある）。WebStore だけが更新されたときの反映は、次の実行まで。足りなければ、Worker に検知（記事部分のハッシュ）を足す。
- 取得に失敗したとき・お知らせが1件も読めないとき（書式の変更）は、前回の状態で書き、`HEALTH`（取得の失敗の見張り）が Discord に知らせる。状態がまだ無いときは、失敗にする。
- 商品（ピックアップ商品・新着）は入れない（JavaScript で描くページで、別の取り方になる）。WebStore の商品情報の記事は、ハロショの `/category/mall/feed` で追える。

### 5-4d. 公式の人・グループ・カテゴリの見張り（`roster.py`）
- ハロプロ・JPROOM・アップフロントごとに、`rss.py` が動くたび、次を Discord に1回ずつ知らせる。(1) **新しい人・グループ**（プロフィールに、前は無かったもの。種別が group・unit ならグループ）。(2) **新しいカテゴリ**（お知らせ・スケジュールの `category`）。(3) **出なくなったカテゴリ**（前は出ていたのに、データから消えて14日以上。また出たら、次に備える）。
- **見ないもの**: 人の所属・種別の変化（お知らせの出方でわかる）、人が消えたこと。初めて見るサイトは、覚えるだけ。
- アップフロントの新しい人には、`hp_people.txt` に無いことを書く（ハロプロ関係なら、名簿に足す。足すまで、「人」の選択肢には出ない）。人は、ほかのサイトでは、記事が出れば選択肢に自動で出る（スケジュールは、プロフィールにいれば出る）。
- 知らせが来たら: 新しいカテゴリは、`rss.py` の `CAT_LABELS`・`MEDIA_CATS` に足すか、無視してよいかを決める。失敗しても、フィードの公開は止めない。

### 5-5. 今日の予定
- 日ごとの行: 同じ番組・同じ時刻・同じ出演者で、局だけ違うものは、1行にまとめる。
- フィード（`today.xml`）: 今日と過去6日分の7本。記事の時刻は、5:00 JST。
- ページ: 今日（開く）、これから（明日〜3日後）、これまで（昨日〜7日前）。8日前より前と、4日後より先は載せない。

## 6. 決めた方針

1. **TVer の「先週分」「前の回」「近い日の回」をやめた**（同じ日の回だけ付ける）。radiko には、もともと無い（タイムフリーは放送後1週間まで）。
2. **ダッシュボードは、TVer と radiko の「番組のリンク」を入れる用途だけ**にした（回ごとのリンク・ゲスト・メモ・`manual/import.json` はやめた）。入れた分は、今日の予定に反映する。
3. **「今、見られる・聴けるもの」のページ**（`/now/`）を、今日の予定とは別に作った。TVer 単発・TVer 毎週・radiko 単発・radiko 毎週。TVer は期限（放送から3日）まで（毎週は、次の回が出たら置き換え）。radiko は放送後1週間まで（毎週は、局ごとに最新の放送だけ）。番組ごとに1行にまとめて、局を並べる（遅れ局のリンクも付ける）。**3サイトは、分けた**（`/now/`・`/now/jproom/`・`/now/upfront/`。同じ番組が重なっても、それぞれに出す）。番組名は「番組（出演者・出演者）」
4. **TVer の番組ページを、これから出る番組についても、前もって探す**（今日〜10日先に放送されるテレビ番組。1回に10本まで。新着に入る前に、番組のリンクを付けておく）。新しい番組（TVer に回がまだ無い）は付かなくてよい（3日あとに探し直す。記録は `state/tver_prefetch.json`）
5. 遅れ局と TVer の関係を、実データで数えた（2026-12-02）。TVer は、最速の局の放送のあと30分〜14時間で上がる（回のページの `datePublished`）。遅れ局の放送177件は、最速の局の放送の中央値4.4日あと（最大6.9日）。だから、**放送前に付くことを許した**（毎週の番組は、放送の6日前から。`LEAD_DAYS`）

## 7. 作業の約束

- **変更ごとに、PR を作る**。**マージは、「マージして」と言われてから**。マージのあとは、`rss.yml`（必要なら `tver.yml`）を回して、**新しいコードでしか出ない条件**で、本番を確かめる。
- GitHub は、`gh api`（REST）を使う。PR の作成・マージ・作業の呼び出し、すべて。`gh pr` などは使えない。マージは、スカッシュ（`merge_method=squash`）。
- PR の枝は、毎回、新しいもの（`ccr-…-N`）。強制 push は、しない。
- コミットメッセージと PR の本文に、モデル名を書かない。コミットの末尾は `Claude-Session: …` だけ。PR の本文の末尾は `🤖 Generated with [Claude Code](https://claude.com/claude-code)` と、セッションの URL。
- 秘密（`GH_TOKEN`・`GH_DATA_TOKEN`・`DASHBOARD_KEY`・Webhook）は、Worker の Secret。**値は、チャットにも、ファイルにも出さない**。
- 一時ファイルは、作業用の置き場（scratchpad）に置く。リポジトリには入れない。ファイルを消すコマンド（`rm`）は、避ける。
- `/about/` の更新履歴（`pages.py` の `CHANGELOG`）は、利用者に関係のあることだけを、短く（8行まで。内部のページ・仕組みのことは書かない。古いものは、まとめる）。更新したら先頭に1行足す。
- 公開の文書（`README.md`・`/about/`・このファイル）に、内部の JSON の名前を出しすぎない（このファイルは、引き継ぎ用で、例外）。

## 8. テスト・確認の方法

```
sh tests/run.sh                  # python のテスト3本を順に（PUBLIC_DIR=<出力先> を付けると node watcher/test.mjs も）
python3 tests/test_weekly.py      # ページ・リンク・今日の予定・radiko（ネットワーク不要）
python3 tests/test_tver.py        # TVer の読み取りと選び方
node watcher/test.mjs       # Worker（時計・選んで作る RSS・ダッシュボード・連絡フォーム）。公式の実データに依存する1件が、時刻によって揺れる
python3 rss.py --out OUT --state-dir ST   # 通しで作る（ST は state/ のコピーを使う。公式・radiko を実際に取る。数分）
TVER_CHROMIUM=/opt/pw-browsers/chromium python3 tver.py --list   # 探す項目だけを出す（ブラウザなし）
```

- 本番の確認: `curl -s https://hello-rss.karin-archive.com/today/` や `/hp/today.xml` の中身を読む。ブラウザの確認は、Playwright（`page.clock.install(time=…)` で時刻を変えられる）。
- GitHub の Actions の結果: `gh api repos/yxmxgxn/hp-watch/actions/runs` ほか。
- スマホの radiko アプリ・Inoreader など、実機での挙動は、この環境では確かめられない。
