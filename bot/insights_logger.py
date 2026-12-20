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
        print(f"{item_id} ({posts.get(item_id,{}).get('kind','?')}): "
              f"閲覧{ins.get('views',0)} いいね{ins.get('likes',0)} 返信{ins.get('replies',0)}")

    save("metrics.json", metrics)
    print(f"\n{added}件を記録しました（累計 {len(metrics['records'])} 行）")


def show():
    metrics = load("metrics.json", {"records": []})
    if not metrics["records"]:
        print("まだ記録がありません")
        return
    # 投稿ごとに最新の値だけ取る
    latest = {}
    for r in sorted(metrics["records"], key=lambda x: x["date"]):
        latest[r["post_id"]] = r

    by_kind = {}
    for r in latest.values():
        k = r["kind"]
        by_kind.setdefault(k, []).append(r)

    print(f"{'型':<10} {'本数':>4} {'平均閲覧':>8} {'平均いいね':>10} {'平均返信':>8}")
    print("-" * 46)
    for k, rows in sorted(by_kind.items(), key=lambda x: -sum(r["views"] for r in x[1]) / len(x[1])):
        n = len(rows)
        print(f"{k:<10} {n:>4} {sum(r['views'] for r in rows)/n:>8.1f} "
              f"{sum(r['likes'] for r in rows)/n:>10.1f} {sum(r['replies'] for r in rows)/n:>8.1f}")

    print("\n--- 投稿ごと（閲覧数順） ---")
    for r in sorted(latest.values(), key=lambda x: -x["views"])[:15]:
        print(f"{r['item_id']:<6} {r['kind']:<10} 閲覧{r['views']:>5} いいね{r['likes']:>4} 返信{r['replies']:>3}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--show", action="store_true")
    a = ap.parse_args()
    show() if a.show else collect()
