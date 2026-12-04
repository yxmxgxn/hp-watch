"""取得の失敗の見張り（前回の状態で書いた、など。公開は続くが、古い内容が出続ける失敗）を、数えて、Discord に知らせる

- 取得（ファンクラブ・ハロショなど）が、失敗したら fail、成功したら ok を呼ぶ。最後に finish
- 同じ日のうちに、連続で FAIL_LIMIT 回失敗したら、「失敗が続いています」を、1回知らせる（一時的な失敗では、鳴らさない）。
  成功が1回でもあれば、数え直す。まだ直っていなければ、1日に1回、「まだ失敗しています」
- 直ったら（知らせたあとに、成功したら）「直りました」を、1回
- 記録は state/source_health.json。Discord の URL が無ければ、標準出力に出す
"""
import datetime as dt
import json
import os

FAIL_LIMIT = 3


class Health:
    def __init__(self, path):
        self.path = path
        self.state = {}
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as f:
                    self.state = json.load(f) or {}
            except (OSError, ValueError):
                self.state = {}
        self.failed = {}   # この実行で失敗した源 → エラー
        self.good = set()  # この実行で成功した源

    def fail(self, name, err):
        self.failed[name] = str(err)[:300]
        self.good.discard(name)

    def ok(self, name):
        if name not in self.failed:
            self.good.add(name)

    def update(self, today):
        """記録を更新して、知らせるもの [(種類, 源, 中身)] を返す。種類: down（失敗が続く）・still（まだ失敗）・up（直った）"""
        notes = []
        day = today.isoformat()
        for name, err in sorted(self.failed.items()):
            rec = self.state.setdefault(name, {"day": day, "count": 0, "down": False, "notified": ""})
            if rec.get("day") != day:
                rec["day"], rec["count"] = day, 0
            rec["count"] += 1
            rec["last"] = err
            if not rec.get("down") and rec["count"] >= FAIL_LIMIT:
                rec["down"], rec["notified"] = True, day
                notes.append(("down", name, err, rec["count"]))
            elif rec.get("down") and rec.get("notified") != day:
                rec["notified"] = day
                notes.append(("still", name, err, rec["count"]))
        for name in sorted(self.good):
            rec = self.state.get(name)
            if not rec:
                continue
            if rec.get("down"):
                notes.append(("up", name, "", 0))
            del self.state[name]   # 成功したら、数え直す
        return notes

    def save(self):
        text = json.dumps(self.state, ensure_ascii=False, indent=1, sort_keys=True) + "\n"
        old = open(self.path, encoding="utf-8").read() if os.path.exists(self.path) else ""
        if text != old:
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            with open(self.path, "w", encoding="utf-8") as f:
                f.write(text)
            return True
        return False


def embed(kind, name, err, count):
    if kind == "up":
        return {"title": f"直りました: {name}", "description": "取得できるようになりました。", "color": 0x2E7D32}
    head = "取得の失敗が続いています" if kind == "down" else "まだ失敗しています"
    body = f"{name}: 同じ日に {count} 回、続けて取得に失敗しました。公開は、前回の状態のまま続いています（内容が古くなります）。\n\n最後のエラー:\n{err}"
    return {"title": f"{head}: {name}", "description": body[:3500], "color": 0xC62828}


def finish(health, today, hook=None, send=None):
    """記録を更新して保存し、知らせる。知らせた件数を返す。send(hook, embeds) は、Discord への送信（テスト用に差し替えられる）"""
    notes = health.update(today)
    health.save()
    if not notes:
        return 0
    embeds = [embed(*n) for n in notes]
    if hook and send:
        send(hook, embeds)
    else:
        print("\n\n".join(f"{e['title']}\n{e['description']}" for e in embeds))
    return len(notes)
