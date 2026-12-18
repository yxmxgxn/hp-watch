"""公式の人・グループ・カテゴリが変わったときの見張り（ハロプロ・JPROOM・アップフロント）

公式のデータ（artist_list.json のプロフィール、スケジュールとお知らせの category）から、次を Discord に1回ずつ知らせる。
  ・新しい人・グループ（プロフィールに、前は無かったもの）
  ・新しいカテゴリ（お知らせ・スケジュールの category に、前は無かったもの）
  ・出なくなったカテゴリ（前は出ていたのに、データに無くなって RECENT_DAYS 日以上たったもの。また出たら、次に備える）
グループの移動（人の所属が変わること）は見ない。初めてのサイトは、覚えるだけで知らせない。記録は state/roster_seen.json。
知らせが来たら、人は選択肢に自動で出る（アップフロントだけ hp_people.txt に足す）。カテゴリは rss.py の CAT_LABELS・MEDIA_CATS を直す。
"""
import datetime as dt
import json
import os

import hpwatch
import selectable
from common import save_state

GONE_DAYS = 14   # カテゴリが、データから消えて、これだけたったら「出なくなった」とする
NAME = "roster_seen.json"


def _load(path):
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f) or {}
    return {}


def check(site, label, base, pm, schedules, news_raw, state_dir, today, roster=None):
    """知らせる文（行のリスト）を返し、記録を更新する。初めてのサイトは覚えるだけ（空を返す）"""
    path = os.path.join(state_dir, NAME)
    allst = _load(path)
    old = allst.get(site)
    people = {k: [n, t] for k, n, t in pm.values()}
    cats = {"news": {x.get("category") or "NEWS" for x in news_raw}, "schedule": {x.get("category") for x in schedules if x.get("category")}}
    if old is None:
        allst[site] = {"people": people, "cats": {k: {c: today.isoformat() for c in v} for k, v in cats.items()}, "gone": []}
        save_state(path, allst)
        return []
    lines = []
    new = [(k, v) for k, v in people.items() if k not in old.get("people", {}) and v[0].strip()]
    for k, (n, t) in new:
        kind = "グループ" if t in selectable.GROUP_TYPES else "人"
        extra = ""
        if roster is not None and selectable.compact_name(n) not in roster:
            extra = "（hp_people.txt に無い。ハロプロ関係なら足す）"
        lines.append(f"新しい{kind}: {n} {base}/{k}/{extra}")
    seen = {k: dict(v) for k, v in (old.get("cats") or {}).items()}
    gone_prev = set(old.get("gone") or [])
    gone_now = set()
    for kind, name in (("news", "お知らせ"), ("schedule", "スケジュール")):
        mem = seen.setdefault(kind, {})
        for c in sorted(cats[kind]):
            if c not in mem:
                n = sum(1 for x in (news_raw if kind == "news" else schedules) if (x.get("category") or ("NEWS" if kind == "news" else None)) == c)
                lines.append(f"新しいカテゴリ（{name}）: {c}（{n}件）")
            mem[c] = today.isoformat()
        total = len(news_raw) if kind == "news" else len(schedules)
        for c, last in mem.items():
            if c in cats[kind] or not total:
                continue
            key = f"{kind}:{c}"
            if (today - dt.date.fromisoformat(last)).days >= GONE_DAYS:
                gone_now.add(key)
                if key not in gone_prev:
                    lines.append(f"出なくなったカテゴリ（{name}）: {c}（最後に見たのは {last}）")
    allst[site] = {"people": {**old.get("people", {}), **people}, "cats": seen, "gone": sorted(gone_now)}
    save_state(path, allst)
    return lines


def notice(site, label, lines, hook=None):
    if not lines:
        return 0
    embed = {"title": f"{label}: 人・グループ・カテゴリが変わりました", "description": "\n".join(lines)[:3500], "color": 0xE0A000}
    if hook:
        hpwatch.send_embeds(hook, [embed], label, suffix="")
    else:
        print(embed["title"] + "\n" + embed["description"])
    return len(lines)
