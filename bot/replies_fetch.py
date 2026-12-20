"""Threads の投稿に付いた返信を拾い、新しいものを bot/replies_inbox.json に足す。

使い方: python replies_fetch.py        （鍵は THREADS_USER_ID / THREADS_ACCESS_TOKEN）
毎朝 watch.yml（毎朝の見張り）が動かす。

- 自分の投稿ごとに会話（/conversation。自分の返信へのさらに返信も入る）を取る。取れなければ /replies
- 自分（hidari_left_14）の書き込みは拾わない
- 一度拾った返信の id は replies_seen.json に入れ、二度と拾わない
- 7日より前の返信は既読にするだけで、受け箱には入れない（古いものを今さら聞かないため）

受け箱 replies_inbox.json は GitHub Actions だけが書く（足すだけ）。
どれを聞いた・送った・見送ったかは Claude が replies_handled.json に書く。
持ち主がOKした返事は reply_queue.json に入れて push → reply.yml が reply_runner.py で出す。
"""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from threads_client import client_from_env, ThreadsError

HERE = Path(__file__).parent
SEEN = HERE / "replies_seen.json"
INBOX = HERE / "replies_inbox.json"
OWN = "hidari_left_14"
JST = timezone(timedelta(hours=9))
FIELDS = "id,text,username,timestamp,replied_to,root_post"
FRESH_DAYS = 7


def load(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def fetch_all(client, post_id):
    """その投稿の会話を全部取る（ページ送りあり）。会話が取れないときは直下の返信だけ"""
    last_err = None
    for path in (f"/{post_id}/conversation", f"/{post_id}/replies"):
        try:
            res = client._get(path, {"fields": FIELDS, "limit": 100})
        except ThreadsError as e:
            last_err = e
            continue
        out = list(res.get("data", []))
        pages = 0
        while (res.get("paging") or {}).get("next") and pages < 5:
            after = res["paging"].get("cursors", {}).get("after")
            if not after:
                break
            res = client._get(path, {"fields": FIELDS, "limit": 100, "after": after})
            out.extend(res.get("data", []))
            pages += 1
        return out
    raise last_err


def main():
    client = client_from_env()
    now = datetime.now(JST)
    state = load(HERE / "state.json", {"posted": {}})
    posts = {p["id"]: p for p in load(HERE / "posts.json", {"items": []})["items"]}
    seen = set(load(SEEN, []))
    inbox = load(INBOX, {"items": []})
    in_box = {i["id"] for i in inbox["items"]}
    own_ids = {rec["post_id"] for rec in state["posted"].values()}

    new_count, errors = 0, []
    for item_id, rec in state["posted"].items():
        try:
            replies = fetch_all(client, rec["post_id"])
        except ThreadsError as e:
            errors.append(f"{item_id}: {e}")
            continue
        for r in replies:
            if r.get("username") == OWN or r["id"] in seen or r["id"] in own_ids:
                continue
            seen.add(r["id"])
            at = datetime.fromisoformat(r["timestamp"].replace("+0000", "+00:00")).astimezone(JST)
            if at < now - timedelta(days=FRESH_DAYS) or r["id"] in in_box:
                continue
            parent = (r.get("replied_to") or {}).get("id")
            inbox["items"].append({
                "platform": "threads",
                "id": r["id"],
                "post": item_id,
                "postText": posts.get(item_id, {}).get("text", ""),
                "toMyReply": bool(parent and parent != rec["post_id"]),
                "parentId": parent,
                "username": r.get("username"),
                "text": r.get("text", ""),
                "at": at.strftime("%Y-%m-%d %H:%M"),
                "fetchedAt": now.strftime("%Y-%m-%d %H:%M"),
            })
            new_count += 1
            print(f"新しい返信 {item_id}")  # 公開の記録に名前と本文を残さない

    SEEN.write_text(json.dumps(sorted(seen), ensure_ascii=False, indent=1), encoding="utf-8")
    inbox["updatedAt"] = now.strftime("%Y-%m-%d %H:%M")
    inbox["threadsErrors"] = errors[:5]
    INBOX.write_text(json.dumps(inbox, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Threads の新しい返信 {new_count} 件（取れなかった投稿 {len(errors)} 本）")
    for e in errors[:5]:
        print("  ", e)
    if errors and len(errors) == len(state["posted"]):
        raise SystemExit("Threads の返信が1本も取れませんでした（鍵か許可の問題の可能性）")


if __name__ == "__main__":
    main()
