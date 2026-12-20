"""運用ボード用に、Instagram の数字をまとめた JSON を作る。

使い方: python instagram_export.py 出力先.json
鍵は GitHub Secrets の INSTAGRAM_ACCESS_TOKEN と INSTAGRAM_USER_ID。毎日 instagram.yml が動かし、結果を bot/instagram_metrics.json に残す。
Instagram ログイン版の API（graph.instagram.com）。1回の実行で叩くのは「アカウント1回＋7日分の数字1回＋投稿一覧1回＋リール1本につき1回」。
プロフィールのリンクのタップ数は API で取れない（2026-10 時点で website_clicks が無い）ので、ボードには手入力で足す。
"""
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import median

import requests
from dotenv import load_dotenv

HERE = Path(__file__).parent
JST = timezone(timedelta(hours=9))
BASE = "https://graph.instagram.com/v25.0"
REEL_METRICS = "reach,views,saved,shares,likes,comments,ig_reels_avg_watch_time,reels_skip_rate"
FEED_METRICS = "reach,views,saved,shares,likes,comments,profile_visits"
SELF_DIAG = re.compile(r"[0-9０-９①-⑳]")  # 「私は3と9」のような自己診断コメント。本文と相手の名前は残さない
HISTORY_DAYS = 400


BOILER = ("投稿が良いと思ったら", "いいね、シェア", "見返したい時は")


def topic_of(caption):
    """決まり文句の段落を飛ばし、中身の最初の段落を120字まで（リールの話題の重なりを調べるため）"""
    for para in caption.split("\n\n"):
        para = para.strip()
        if para and not para.startswith(BOILER) and not para.startswith("#"):
            return para[:120]
    return ""


def get(path, token, **params):
    r = requests.get(f"{BASE}{path}", params={**params, "access_token": token}, timeout=30)
    data = r.json()
    if "error" in data:
        raise RuntimeError(f"{path}: {data['error'].get('message')}")
    return data


def main(out_path):
    load_dotenv(HERE / ".env")
    token, uid = os.getenv("INSTAGRAM_ACCESS_TOKEN", ""), os.getenv("INSTAGRAM_USER_ID", "")
    if token and not uid:  # 番号が登録されていない時は、鍵から自分の番号を聞く
        _me = requests.get(f"{BASE}/me", params={"fields": "user_id,id", "access_token": token}, timeout=30)
        uid = str((_me.json().get("user_id") or _me.json().get("id") or "")) if _me.ok else ""
    now = datetime.now(JST)
    out = {"connected": False, "updatedAt": now.strftime("%Y-%m-%d %H:%M")}
    prev_path = Path(out_path)
    prev = json.loads(prev_path.read_text(encoding="utf-8")) if prev_path.exists() else {}
    prev_posts = {p["id"]: p for p in prev.get("posts", [])}
    if not token or not uid:
        out["error"] = "bot/.env に INSTAGRAM_ACCESS_TOKEN と INSTAGRAM_USER_ID が無い"
        Path(out_path).write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
        print(out["error"])
        return

    me = get(f"/{uid}", token, fields="username,followers_count,media_count")
    out.update(connected=True, username=me.get("username"), followers=me.get("followers_count"),
               mediaCount=me.get("media_count"))

    # 直近7日のアカウント全体
    since, until = int((now - timedelta(days=7)).timestamp()), int(now.timestamp())
    try:
        ins = get(f"/{uid}/insights", token, metric="reach,views,accounts_engaged", period="day",
                  metric_type="total_value", since=since, until=until)
        out["week"] = {d["name"]: d.get("total_value", {}).get("value") for d in ins.get("data", [])}
    except RuntimeError as e:
        out["week"] = {"error": str(e)}
    try:  # フォロワーが少ないと取れないことがあるので分けて取る
        ins = get(f"/{uid}/insights", token, metric="profile_views", period="day",
                  metric_type="total_value", since=since, until=until)
        out["week"].update({d["name"]: d.get("total_value", {}).get("value") for d in ins.get("data", [])})
    except RuntimeError:
        pass

    media = get(f"/{uid}/media", token, fields="id,caption,media_type,media_product_type,timestamp,permalink",
                limit=30).get("data", [])
    rows = []
    for m in media:
        is_reel = m.get("media_product_type") == "REELS"
        posted = datetime.fromisoformat(m["timestamp"].replace("+0000", "+00:00")).astimezone(JST)
        row = {
            "id": m["id"],
            "kind": "reel" if is_reel else ("carousel" if m.get("media_type") == "CAROUSEL_ALBUM" else "feed"),
            "date": posted.strftime("%Y-%m-%d"),
            "at": posted.strftime("%m/%d %H:%M"),
            "head": (m.get("caption") or "").split("\n")[0][:30],
            "topic": topic_of(m.get("caption") or ""),
            "link": m.get("permalink"),
            "followersAtPost": prev_posts.get(m["id"], {}).get("followersAtPost", me.get("followers_count")),
        }
        if row["kind"] != "carousel":  # 複数枚の投稿は数字が取れない（公式ドキュメント）
            try:
                mi = get(f"/{m['id']}/insights", token, metric=REEL_METRICS if is_reel else FEED_METRICS)
                for d in mi.get("data", []):
                    row[d["name"]] = d["values"][0]["value"]
            except RuntimeError as e:
                row["error"] = str(e)
        if row.get("comments"):
            try:
                texts = [c.get("text", "") for c in get(f"/{m['id']}/comments", token, fields="text", limit=50).get("data", [])]
                row["selfDiag"] = sum(1 for t in texts if SELF_DIAG.search(t))
            except RuntimeError as e:
                row["commentsError"] = str(e)
        rows.append(row)

    reels = [r for r in rows if r["kind"] == "reel" and isinstance(r.get("reach"), int)]
    out["posts"] = rows
    out["reelMedianReach"] = round(median([r["reach"] for r in reels])) if reels else None
    out["reelCount"] = len(reels)
    today = now.strftime("%Y-%m-%d")
    history = [h for h in prev.get("history", []) if h.get("date") != today]
    history.append({"date": today, "followers": out["followers"], "reach": out["week"].get("reach"),
                    "profileViews": out["week"].get("profile_views")})
    out["history"] = history[-HISTORY_DAYS:]
    Path(out_path).write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: out[k] for k in ("username", "followers", "mediaCount", "week", "reelCount", "reelMedianReach")},
                     ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1])
