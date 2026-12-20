"""Instagram（@hidari_left_14）の投稿に付いたコメントを拾い、新しいものを bot/replies_inbox.json に足す。

使い方: python instagram_comments.py   （鍵は INSTAGRAM_USER_ID / INSTAGRAM_ACCESS_TOKEN）
毎朝 watch.yml（毎朝の見張り）が動かす。Instagram ログイン版の API（graph.instagram.com）。
コメントを読むには鍵に instagram_business_manage_comments の許可が要る。

- 直近30本の投稿のコメントと、コメントへの返信を取る。自分の書き込みは拾わない
- 一度拾った id は instagram_comments_seen.json に入れ、二度と拾わない
- 7日より前のコメントは既読にするだけで、受け箱には入れない
返事を送るのは reply_runner.py（POST /{コメントのid}/replies）。
"""
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv

HERE = Path(__file__).parent
SEEN = HERE / "instagram_comments_seen.json"
INBOX = HERE / "replies_inbox.json"
BASE = "https://graph.instagram.com/v25.0"
OWN = "hidari_left_14"
JST = timezone(timedelta(hours=9))
FRESH_DAYS = 7


def load(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def get(path, token, **params):
    r = requests.get(f"{BASE}{path}", params={**params, "access_token": token}, timeout=30)
    data = r.json()
    if "error" in data:
        raise RuntimeError(f"{path}: {data['error'].get('message')}")
    return data


def main():
    load_dotenv(HERE / ".env")
    token, uid = os.getenv("INSTAGRAM_ACCESS_TOKEN", ""), os.getenv("INSTAGRAM_USER_ID", "")
    if token and not uid:  # 番号が登録されていない時は、鍵から自分の番号を聞く
        _me = requests.get(f"{BASE}/me", params={"fields": "user_id,id", "access_token": token}, timeout=30)
        uid = str((_me.json().get("user_id") or _me.json().get("id") or "")) if _me.ok else ""
    if not token or not uid:
        raise SystemExit("INSTAGRAM_ACCESS_TOKEN と INSTAGRAM_USER_ID が要ります")
    now = datetime.now(JST)
    seen = set(load(SEEN, []))
    inbox = load(INBOX, {"items": []})
    in_box = {i["id"] for i in inbox["items"]}

    media = get(f"/{uid}/media", token, fields="id,caption,permalink,comments_count,timestamp", limit=30).get("data", [])
    new_count, errors = 0, []
    for m in media:
        if not m.get("comments_count"):
            continue
        try:
            comments = get(f"/{m['id']}/comments", token, limit=50,
                           fields="id,text,username,timestamp,replies{id,text,username,timestamp}").get("data", [])
        except RuntimeError as e:
            errors.append(str(e))
            continue
        cap = (m.get("caption") or "").strip()
        for c in comments:
            items = [(c, None)] + [(r, c["id"]) for r in (c.get("replies") or {}).get("data", [])]
            for r, parent in items:
                if r.get("username") == OWN or r["id"] in seen:
                    continue
                seen.add(r["id"])
                at = datetime.fromisoformat(r["timestamp"].replace("+0000", "+00:00")).astimezone(JST)
                if at < now - timedelta(days=FRESH_DAYS) or r["id"] in in_box:
                    continue
                inbox["items"].append({
                    "platform": "instagram",
                    "id": r["id"],
                    "replyTo": parent or r["id"],  # Instagram は返信の返信ができないので、元のコメントに返す
                    "post": m["id"],
                    "postText": cap[:200],
                    "postLink": m.get("permalink"),
                    "toMyReply": False,
                    "parentId": parent,
                    "username": r.get("username"),
                    "text": r.get("text", ""),
                    "at": at.strftime("%Y-%m-%d %H:%M"),
                    "fetchedAt": now.strftime("%Y-%m-%d %H:%M"),
                })
                new_count += 1
                print(f"新しいコメント {m['id']}")  # 公開の記録に名前と本文を残さない

    SEEN.write_text(json.dumps(sorted(seen), ensure_ascii=False, indent=1), encoding="utf-8")
    inbox["updatedAt"] = now.strftime("%Y-%m-%d %H:%M")
    inbox["instagramErrors"] = errors[:5]
    INBOX.write_text(json.dumps(inbox, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Instagram の新しいコメント {new_count} 件（取れなかった投稿 {len(errors)} 本）")
    for e in errors[:5]:
        print("  ", e)


if __name__ == "__main__":
    main()
