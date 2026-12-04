"""GitHub Actions の作業が失敗したとき、Discord に知らせる（失敗した手順の、いちばん最後に、if: failure() で呼ぶ）

  python ci_notify.py --name rss [--log build.log]

実行のURL（GITHUB_SERVER_URL・GITHUB_REPOSITORY・GITHUB_RUN_ID から作る）と、ログの終わり数行を送る。
DISCORD_WEBHOOK_URL が無ければ、標準出力に出すだけ。送れなくても、失敗にしない（元の失敗が分かるように）
"""
import argparse
import json
import os
import sys
import urllib.request

UA = "hp-watch-ci"


def build(name, run_url, log_tail):
    desc = f"作業 `{name}` が失敗しました。\n{run_url}"
    if log_tail:
        desc += "\n\n最後のログ:\n```\n" + log_tail[-1500:] + "\n```"
    return {"title": f"作業の失敗: {name}", "description": desc[:3800], "color": 0xC62828}


def tail(path, n=15):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return "".join(f.readlines()[-n:]).strip()
    except OSError:
        return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--log", default="")
    args = ap.parse_args()
    run_url = f"{os.environ.get('GITHUB_SERVER_URL', 'https://github.com')}/{os.environ.get('GITHUB_REPOSITORY', '')}/actions/runs/{os.environ.get('GITHUB_RUN_ID', '')}"
    e = build(args.name, run_url, tail(args.log) if args.log else "")
    hook = os.environ.get("DISCORD_WEBHOOK_URL")
    if not hook:
        print(e["title"] + "\n" + e["description"])
        return
    try:
        req = urllib.request.Request(hook, data=json.dumps({"username": "hello-rss 監視", "embeds": [e]}).encode(),
                                     headers={"Content-Type": "application/json", "User-Agent": UA})
        urllib.request.urlopen(req, timeout=30).read()
    except Exception as ex:
        print(f"warn: Discord に送れませんでした: {ex}", file=sys.stderr)


if __name__ == "__main__":
    main()
