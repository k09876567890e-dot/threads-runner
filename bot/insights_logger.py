"""投稿ごとの数字を記録する。

state.json に記録された投稿IDそれぞれについて、閲覧数・いいね・返信などを取得し、
metrics.json に日付つきで追記する。1日1回動かす想定。

どの「型」の投稿が伸びたかを後から分析できるように、posts.json の kind も一緒に残す。

  python insights_logger.py          # 記録する
  python insights_logger.py --show   # 溜まった数字を型ごとに集計して表示
"""

import argparse
import json
import os
from datetime import datetime, timedelta, timezone

import requests
from dotenv import load_dotenv

HERE = os.path.dirname(os.path.abspath(__file__))
JST = timezone(timedelta(hours=9))
BASE = "https://graph.threads.com/v1.0"
METRICS = ["views", "likes", "replies", "reposts", "quotes"]


def load(name, default):
    p = os.path.join(HERE, name)
    if not os.path.exists(p):
        return default
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def save(name, data):
    p = os.path.join(HERE, name)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, p)


def fetch_insights(post_id, token):
    r = requests.get(
        f"{BASE}/{post_id}/insights",
        params={"metric": ",".join(METRICS), "access_token": token},
        timeout=30,
    )
    if r.status_code >= 400:
        return None
    out = {}
    for d in r.json().get("data", []):
        vals = d.get("values") or [{}]
        out[d.get("name")] = vals[0].get("value", 0)
    return out


def collect():
    load_dotenv(os.path.join(HERE, ".env"))
    token = os.getenv("THREADS_ACCESS_TOKEN", "")
    if not token:
        raise SystemExit("THREADS_ACCESS_TOKEN がありません")

    state = load("state.json", {"posted": {}})
    posts = {p["id"]: p for p in load("posts.json", {"items": []})["items"]}
    metrics = load("metrics.json", {"records": []})

    today = datetime.now(JST).strftime("%Y-%m-%d")
    added = 0

    for item_id, info in state.get("posted", {}).items():
        post_id = info.get("post_id")
        if not post_id:
            continue
        ins = fetch_insights(post_id, token)
        if ins is None:
            print(f"{item_id}: 取得できませんでした")
            continue
        # 同じ日の同じ投稿は上書きする
        metrics["records"] = [
            r for r in metrics["records"]
            if not (r["date"] == today and r["post_id"] == post_id)
        ]
        metrics["records"].append({
            "date": today,
            "logged_at": datetime.now(JST).isoformat(timespec="minutes"),
            "item_id": item_id,
            "post_id": post_id,
            "kind": posts.get(item_id, {}).get("kind", "不明"),
            "posted_at": info.get("at", "")[:10],
            **{m: ins.get(m, 0) for m in METRICS},
        })
        added += 1
        # 公開リポジトリの記録（Actions のログ）に数字を残さない

    save("metrics.json", metrics)
    print(f"\n{added}件を記録しました（累計 {len(metrics['records'])} 行）")


def show():
    """公開リポジトリの記録に数字を残さないため、行数だけ出す（中身は threads-data の metrics.json を手元で見る）"""
    metrics = load("metrics.json", {"records": []})
    print(f"記録 {len(metrics['records'])} 行")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--show", action="store_true")
    a = ap.parse_args()
    show() if a.show else collect()
