"""持ち主がOKした返信を出す（半自動の返信）。

流れ: 「数字取って」で新しいリプと返事の案を出す → 持ち主がOK → reply_queue.json に入れて push
      → GitHub Actions がこれを毎時呼び、まだ出していないものだけ返信する。
出したものは replies_sent.json に記録する（Actions だけが書く。reply_queue.json は人が書く）。
Instagram のコメントへの返事は "platform": "instagram" を付け、reply_to にコメントの id を入れる
（POST graph.instagram.com/{コメントのid}/replies。鍵は INSTAGRAM_ACCESS_TOKEN）。platform が無いものは Threads。
伸びた自分の投稿にあとから記事リンクを付ける時も、reply_to にその投稿のid、link に記事URLを入れて使う。

使い方:
  python reply_runner.py --dry-run   # 何が出るか見るだけ（返信しない）
  python reply_runner.py             # 実際に返信する
"""
import argparse
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).parent
QUEUE = HERE / "reply_queue.json"
SENT = HERE / "replies_sent.json"
JST = timezone(timedelta(hours=9))
MAX_PER_RUN = 10  # 1回で出す上限。短時間に連打しない（9/24に開発者アカウントが停止した）


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    queue = json.loads(QUEUE.read_text(encoding="utf-8"))["items"] if QUEUE.exists() else []
    sent = json.loads(SENT.read_text(encoding="utf-8")) if SENT.exists() else {}
    todo = [q for q in queue if q["reply_to"] not in sent][:MAX_PER_RUN]
    if not todo:
        print("出す返信はありません。")
        return

    if args.dry_run:
        for q in todo:
            print(f"--- {q.get('post', '')} 宛先 {q['reply_to']}")
        return

    from threads_client import client_from_env, ThreadsError

    client = None
    failed = 0
    for i, q in enumerate(todo):
        try:
            if q.get("platform") == "instagram":
                posted_id = instagram_reply(q["reply_to"], q["text"])
            else:
                client = client or client_from_env()
                posted_id = client.post_text(q["text"], link_attachment=q.get("link"), reply_to_id=q["reply_to"], wait_seconds=5)
        except (ThreadsError, RuntimeError) as e:
            print(f"返信に失敗しました（{q['reply_to']}）: {e}", file=sys.stderr)
            failed += 1
            continue
        sent[q["reply_to"]] = {"id": posted_id, "at": datetime.now(JST).isoformat(timespec="minutes"),
                               "platform": q.get("platform", "threads")}
        SENT.write_text(json.dumps(sent, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"返信しました: {q['reply_to']} → {posted_id}")
        if i + 1 < len(todo):
            time.sleep(30)
    if failed:
        raise SystemExit(f"{failed} 件の返信が出せませんでした")


def instagram_reply(comment_id, text):
    """Instagram のコメントに返事を付け、付いた返事の id を返す"""
    import os
    import requests
    from dotenv import load_dotenv

    load_dotenv(HERE / ".env")
    token = os.getenv("INSTAGRAM_ACCESS_TOKEN", "")
    if not token:
        raise RuntimeError("INSTAGRAM_ACCESS_TOKEN がありません")
    r = requests.post(f"https://graph.instagram.com/v25.0/{comment_id}/replies",
                      data={"message": text, "access_token": token}, timeout=30)
    data = r.json()
    if "error" in data:
        raise RuntimeError(data["error"].get("message"))
    return data.get("id")


if __name__ == "__main__":
    main()
