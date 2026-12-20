"""1回叩くと「今出すべきもの」を1件だけ投稿する。

Windowsのタスクスケジューラから1日数回呼ぶ想定。
連投を避けるため、前回投稿からの間隔と1日の上限を自分で見張る。

使い方:
  python post_runner.py --dry-run   # 何が出るか見るだけ（投稿しない）
  python post_runner.py --limit     # 残りの投稿枠をAPIに聞く
  python post_runner.py             # 実際に投稿する
"""

import argparse
import json
import os
import random
import sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
JST = timezone(timedelta(hours=9))


def load_json(name, default=None):
    path = os.path.join(HERE, name)
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_json(name, data):
    path = os.path.join(HERE, name)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def now():
    return datetime.now(JST)


def parse_dt(s):
    return datetime.fromisoformat(s)


def blank_state():
    return {"posted": {}, "pending_follow_ups": [], "history": []}


def posts_today(state):
    today = now().date()
    return [h for h in state["history"] if parse_dt(h["at"]).date() == today]


def minutes_since_last(state):
    if not state["history"]:
        return 10**6
    last = parse_dt(state["history"][-1]["at"])
    return (now() - last).total_seconds() / 60


def pick_next(posts, state):
    """次に出すものを決める。follow_up の期限が来ていればそれを最優先。"""
    for fu in state["pending_follow_ups"]:
        if now() >= parse_dt(fu["due"]):
            return ("follow_up", fu)

    done = set(state["posted"].keys())
    remaining = [p for p in posts["items"] if p["id"] not in done]
    if not remaining:
        return (None, None)
    return ("post", remaining[0])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--limit", action="store_true")
    ap.add_argument("--force", action="store_true", help="間隔と1日上限のチェックを飛ばす")
    args = ap.parse_args()

    config = load_json("config.json") or {}
    posts = load_json("posts.json") or {"items": []}
    state = load_json("state.json") or blank_state()

    if args.limit:
        from threads_client import client_from_env

        print(json.dumps(client_from_env().publishing_limit(), ensure_ascii=False, indent=2))
        return

    max_per_day = config.get("maxPerDay", 5)
    min_gap = config.get("minGapMinutes", 90)

    if not args.force:
        if len(posts_today(state)) >= max_per_day:
            print(f"本日はすでに{max_per_day}件投稿済み。終了。")
            return
        gap = minutes_since_last(state)
        if gap < min_gap:
            print(f"前回投稿から{gap:.0f}分。{min_gap}分空けるまで待機。")
            return

    kind, item = pick_next(posts, state)
    if kind is None:
        print("投稿できるネタがありません。posts.json を補充してください。")
        return

    # ---- 投稿内容を組み立てる ----
    if kind == "follow_up":
        plan = [{"text": item["text"], "reply_to_id": item["reply_to"], "link": None}]
        label = f"follow_up of {item['id']}"
    else:
        plan = [{"text": item["text"], "reply_to_id": None, "link": None}]
        reply = item.get("reply")
        if reply:
            if not reply.get("link"):
                # リンクが無いPRリプは出さない。提携承認前に「PR」だけの投稿が出るのを防ぐ
                print(f"[注意] {item['id']} のPRリプにリンクが未設定のため、本投稿だけを出します。")
            else:
                plan.append(
                    {
                        "text": reply["text"],
                        "reply_to_id": "<親投稿のID>",
                        "link": reply["link"],
                    }
                )
        label = item["id"]

    for p_ in plan:
        if "#" in p_["text"]:
            print(f"[警告] 本文に # が含まれています。Threadsのトピックタグが意図せず付きます（例: #PR → PRタグ）。")

    if args.dry_run:
        print(f"=== DRY RUN: {label} ===")
        for i, p in enumerate(plan, 1):
            head = "本投稿" if p["reply_to_id"] is None else f"返信(→{p['reply_to_id']})"
            print(f"\n--- {i}. {head} ---")
            if os.getenv("GITHUB_ACTIONS"):  # 公開の記録には、まだ出ていない本文を残さない
                print(f"（本文 {len(p['text'])} 字。本文は手元で --dry-run すると見られる）")
                continue
            print(p["text"])
            if p["link"]:
                print(f"[link_attachment] {p['link']}")
        return

    # ---- 実投稿 ----
    from threads_client import client_from_env, ThreadsError

    client = client_from_env()
    wait = config.get("waitSecondsBeforePublish", 5)

    try:
        parent_id = None
        for i, p in enumerate(plan):
            reply_to = p["reply_to_id"]
            if reply_to == "<親投稿のID>":
                reply_to = parent_id
            posted_id = client.post_text(
                p["text"], link_attachment=p["link"], reply_to_id=reply_to, wait_seconds=wait
            )
            if i == 0:
                parent_id = posted_id
            print(f"投稿しました: {posted_id}")
            if i + 1 < len(plan):
                import time

                time.sleep(config.get("gapBetweenParentAndReplySeconds", 30))
    except ThreadsError as e:
        if parent_id is None:
            print(f"投稿に失敗しました: {e}", file=sys.stderr)
            sys.exit(1)
        # 本投稿は出ている。ここで止めると記録が残らず次回に同じ投稿が重複するので、記録まで進める
        print(f"[注意] 本投稿は出ましたが、セルフリプに失敗しました: {e}", file=sys.stderr)

    # ---- 記録 ----
    stamp = now().isoformat()
    if kind == "follow_up":
        state["pending_follow_ups"] = [
            f for f in state["pending_follow_ups"] if f is not item
        ]
    else:
        state["posted"][item["id"]] = {"post_id": parent_id, "at": stamp}
        fu = item.get("follow_up")
        if fu:
            due = now() + timedelta(hours=fu.get("after_hours", 6))
            state["pending_follow_ups"].append(
                {
                    "id": item["id"],
                    "text": fu["text"],
                    "reply_to": parent_id,
                    "due": due.isoformat(),
                }
            )
            print(f"答えの投稿を {due:%m/%d %H:%M} に予約しました。")

    state["history"].append({"id": label, "at": stamp})
    save_json("state.json", state)


if __name__ == "__main__":
    main()
