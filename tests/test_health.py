"""取得の失敗の見張り（health.py）と、CI の失敗通知（ci_notify.py）の確認。ネットワークなし"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # リポジトリの直下（rss.py など）を読めるように
import datetime as dt
import os
import tempfile

import ci_notify
import health

n_ok = n_ng = 0


def check(cond, msg):
    global n_ok, n_ng
    if cond:
        n_ok += 1
        print("ok:", msg)
    else:
        n_ng += 1
        print("NG:", msg)


D = lambda d: dt.date(2026, 12, d)
with tempfile.TemporaryDirectory() as t:
    p = os.path.join(t, "h.json")
    sent = []

    def run(day, fail=(), ok=()):
        h = health.Health(p)
        for n in fail:
            h.fail(n, "HTTP 404")
        for n in ok:
            h.ok(n)
        return health.finish(h, D(day), "hook", lambda hook, e: sent.extend(e))

    check(run(4, fail=["FC"]) == 0 and run(4, fail=["FC"]) == 0, "失敗が、同じ日に2回までは、知らせない（一時的な失敗）")
    check(run(4, fail=["FC"]) == 1 and "取得の失敗が続いています: FC" in sent[-1]["title"] and "3 回" in sent[-1]["description"], "同じ日に3回続けたら、知らせる")
    check(run(4, fail=["FC"]) == 0, "知らせたあとは、同じ日には、もう知らせない")
    check(run(5, fail=["FC"]) == 1 and "まだ失敗しています: FC" in sent[-1]["title"], "次の日も失敗していたら、1回だけ『まだ失敗しています』")
    check(run(5, fail=["FC"]) == 0, "その日のうちは、また鳴らさない")
    check(run(5, ok=["FC"]) == 1 and "直りました: FC" in sent[-1]["title"] and not os.path.getsize(p) > 5, "直ったら『直りました』を1回。記録は消える")
    check(run(5, ok=["FC"]) == 0, "直ったあとは、何も知らせない")
    run(6, fail=["SHOP"]); run(6, fail=["SHOP"]); run(6, ok=["SHOP"])
    check(run(6, fail=["SHOP"]) == 0 and run(6, fail=["SHOP"]) == 0, "途中に成功があれば、数え直す（連続で3回）")
    # 複数の源は、別々に数える
    n0 = len(sent)
    for _ in range(3):
        run(7, fail=["A", "B"], ok=["C"])
    check(len(sent) - n0 == 2, "複数の源は、別々に知らせる")
    # Discord の URL が無ければ、標準出力（送らない）
    h = health.Health(os.path.join(t, "x.json")); [h.fail("Z", "e") for _ in range(1)]
    check(health.finish(h, D(8), None, None) == 0, "Discord の URL が無くても、落ちない")

e = ci_notify.build("rss", "https://github.com/o/r/actions/runs/1", "line1\nline2")
check(e["title"] == "作業の失敗: rss" and "https://github.com/o/r/actions/runs/1" in e["description"] and "line2" in e["description"], "CI の失敗通知: 作業名・実行のURL・ログの終わり")
with tempfile.TemporaryDirectory() as t:
    lg = os.path.join(t, "a.log")
    open(lg, "w", encoding="utf-8").write("".join(f"行{i}\n" for i in range(40)))
    tl = ci_notify.tail(lg, 5)
    check(tl.splitlines() == [f"行{i}" for i in range(35, 40)] and ci_notify.tail(os.path.join(t, "none.log")) == "", "ログの終わり数行。ログが無ければ空")

print(f"\nall {n_ok} ok" if not n_ng else f"\n{n_ng} NG / {n_ok + n_ng}")
raise SystemExit(1 if n_ng else 0)
