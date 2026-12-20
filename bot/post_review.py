"""投稿ごとの振り返り（24時間たった投稿の数字を、ほかの投稿と比べる）。

使い方:
  python post_review.py fetch            … まだ振り返っていない・24時間以上たった投稿の数字を取り、
                                           bot/review_today.json に比べた結果を書く（watch.yml が毎朝動かす）
  python post_review.py save notes.json  … Claude が書いた「次にどう変えるか」を、数字と一緒に
                                           bot/reviews.json に残す。notes.json は {"投稿のid": "次にどう変えるか", ...}

鍵（THREADS_ACCESS_TOKEN / INSTAGRAM_ACCESS_TOKEN）が無いときは、記録済みの数字（metrics.json /
instagram_metrics.json）で計算する（手元で試す用）。

比べ方:
- Threads … ほかの投稿の「投稿の翌日の記録」の閲覧数と比べる（全部・同じ型・直前の10本の中央値）。
  振り返り済みの投稿は、振り返った時の数字を使う。
- Instagram … 投稿ごとの日々の記録が無いので、ほかのリールの今の数字（ほぼ伸び切った数字）と比べる。
  振り返り済みのリールは、振り返った時の数字を使う。
reviews.json は Claude だけが書く。review_today.json は GitHub Actions だけが書く。
"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import median

HERE = Path(__file__).parent
JST = timezone(timedelta(hours=9))
TODAY_OUT = HERE / "review_today.json"
REVIEWS = HERE / "reviews.json"
THREADS_FROM = "2026-12-18"   # 振り返りを始めた日（これより前の投稿は振り返らない。比べる相手には使う）
INSTAGRAM_FROM = "2026-12-19"
MIN_HOURS = 24
FORM_NAMES = {"jitsuwa": "実話", "jokyo": "状況＋言い切り", "dokuhaku": "独白", "old": "旧まとめ"}


def load(path, default):
    p = Path(path)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def med(xs):
    xs = [x for x in xs if isinstance(x, (int, float))]
    return round(median(xs)) if xs else None


def rank_pct(value, others):
    """ほかの投稿のうち、何％より上か（0〜100）"""
    others = [x for x in others if isinstance(x, (int, float))]
    if not others or value is None:
        return None
    return round(100 * sum(1 for x in others if x < value) / len(others))


def ratio(value, base):
    return round(value / base, 2) if value is not None and base else None


def parse_time(s):
    if not s:
        return None
    if len(s) == 10:
        return datetime.fromisoformat(s).replace(tzinfo=JST)
    return datetime.fromisoformat(s.replace("+0000", "+00:00")).astimezone(JST)


# ---------- Threads ----------

def threads_fresh(post_id):
    token = os.getenv("THREADS_ACCESS_TOKEN", "")
    if not token:
        return None
    import requests
    r = requests.get(f"https://graph.threads.com/v1.0/{post_id}/insights",
                     params={"metric": "views,likes,replies,reposts,quotes", "access_token": token}, timeout=30)
    if r.status_code >= 400:
        return None
    return {d["name"]: (d.get("values") or [{}])[0].get("value", 0) for d in r.json().get("data", [])}


def day1_values(records):
    """投稿ごとの「投稿の翌日以降で最初の記録」の閲覧数など"""
    by_post = {}
    for r in sorted(records, key=lambda x: x["date"]):
        by_post.setdefault(r["item_id"], []).append(r)
    out = {}
    for item_id, rows in by_post.items():
        posted = rows[0].get("posted_at") or rows[0]["date"]
        next_day = (datetime.fromisoformat(posted) + timedelta(days=1)).strftime("%Y-%m-%d")
        pick = next((r for r in rows if r["date"] >= next_day), None)
        if pick:
            out[item_id] = pick
    return out


def threads_part(now, reviewed, metrics, state, posts):
    posted = state.get("posted", {})
    records = metrics.get("records", [])
    latest = {}
    for r in sorted(records, key=lambda x: (x["date"], x.get("logged_at", ""))):
        latest[r["item_id"]] = r
    day1 = day1_values(records)
    for rid, rv in reviewed.items():  # 振り返り済みは振り返った時の数字で比べる
        if rv.get("platform") == "threads":
            day1[rid] = rv
    order = sorted(posted, key=lambda k: posted[k].get("at", ""))
    out = []
    for item_id in order:
        rec = posted[item_id]
        at = parse_time(rec.get("at"))
        if not at or at.strftime("%Y-%m-%d") < THREADS_FROM or item_id in reviewed:
            continue
        age = (now - at).total_seconds() / 3600
        if age < MIN_HOURS:
            continue
        fresh = threads_fresh(rec["post_id"])
        src = "今朝取った数字" if fresh else f"{latest.get(item_id, {}).get('logged_at', latest.get(item_id, {}).get('date', '記録なし'))}の記録"
        nums = fresh or {k: latest.get(item_id, {}).get(k) for k in ("views", "likes", "replies", "reposts", "quotes")}
        post = posts.get(item_id, {})
        others = {k: v for k, v in day1.items() if k != item_id}
        before = [k for k in order[:order.index(item_id)] if k in others][-10:]
        same_form = [k for k in others if posts.get(k, {}).get("form") == post.get("form")]
        all_views = [others[k].get("views") for k in others]
        views = nums.get("views")
        act = sum((nums.get(k) or 0) for k in ("likes", "replies", "reposts", "quotes"))
        base = {
            "allMedian": med(all_views), "allN": len(all_views),
            "formMedian": med([others[k].get("views") for k in same_form]), "formN": len(same_form),
            "recentMedian": med([others[k].get("views") for k in before]), "recentN": len(before),
            "rankPct": rank_pct(views, all_views),
            "allReactRate": round(100 * sum(sum((others[k].get(m) or 0) for m in ("likes", "replies", "reposts", "quotes")) for k in others)
                                  / max(1, sum((others[k].get("views") or 0) for k in others)), 2),
        }
        out.append({
            "platform": "threads", "id": item_id, "postId": rec["post_id"],
            "form": post.get("form"), "formName": FORM_NAMES.get(post.get("form"), post.get("form")),
            "kind": post.get("kind"), "angle": post.get("angle"), "hasLink": bool(post.get("reply")),
            "text": post.get("text", ""), "postedAt": at.strftime("%Y-%m-%d %H:%M"), "ageHours": round(age),
            "source": src, **{k: nums.get(k) for k in ("views", "likes", "replies", "reposts", "quotes")},
            "reactRate": round(100 * act / views, 2) if views else None,
            "baseline": base,
            "vsAll": ratio(views, base["allMedian"]), "vsForm": ratio(views, base["formMedian"]),
            "vsRecent": ratio(views, base["recentMedian"]),
        })
    return out


# ---------- Instagram ----------

def instagram_fresh(media_id, is_reel):
    token = os.getenv("INSTAGRAM_ACCESS_TOKEN", "")
    if not token:
        return None
    import requests
    metric = ("reach,views,saved,shares,likes,comments,ig_reels_avg_watch_time,reels_skip_rate" if is_reel
              else "reach,views,saved,shares,likes,comments,profile_visits")
    r = requests.get(f"https://graph.instagram.com/v25.0/{media_id}/insights",
                     params={"metric": metric, "access_token": token}, timeout=30)
    data = r.json()
    if "error" in data:
        return None
    return {d["name"]: d["values"][0]["value"] for d in data.get("data", [])}


def instagram_part(now, reviewed, insta):
    posts = insta.get("posts", [])
    year = now.year
    out = []
    reels = [p for p in posts if p.get("kind") == "reel"]
    for p in reels:
        try:
            at = datetime.strptime(f"{p['date'][:4]}/{p['at']}", "%Y/%m/%d %H:%M").replace(tzinfo=JST)
        except (KeyError, ValueError):
            continue
        if p["date"] < INSTAGRAM_FROM or p["id"] in reviewed:
            continue
        age = (now - at).total_seconds() / 3600
        if age < MIN_HOURS:
            continue
        fresh = instagram_fresh(p["id"], True)
        nums = fresh or p
        others = []
        for q in reels:
            if q["id"] == p["id"]:
                continue
            others.append(reviewed.get(q["id"], q))
        before = [o for o in others if o.get("date", "") < p["date"]][:5]  # posts は新しい順
        reach = nums.get("reach")
        out.append({
            "platform": "instagram", "id": p["id"], "link": p.get("link"), "topic": p.get("topic", ""),
            "postedAt": at.strftime("%Y-%m-%d %H:%M"), "ageHours": round(age),
            "source": "今朝取った数字" if fresh else f"{insta.get('updatedAt')}の記録",
            **{k: nums.get(k) for k in ("reach", "views", "saved", "shares", "likes", "comments",
                                       "ig_reels_avg_watch_time", "reels_skip_rate")},
            "baseline": {
                "reachMedian": med([o.get("reach") for o in others]), "n": len(others),
                "recentReachMedian": med([o.get("reach") for o in before]), "recentN": len(before),
                "watchMedianMs": med([o.get("ig_reels_avg_watch_time") for o in others]),
                "skipMedian": med([o.get("reels_skip_rate") for o in others]),
                "rankPct": rank_pct(reach, [o.get("reach") for o in others]),
                "note": "ほかのリールは今の数字（ほぼ伸び切り）。この投稿は24時間前後の数字",
            },
        })
    del year
    return out


def fetch():
    try:
        from dotenv import load_dotenv
        load_dotenv(HERE / ".env")
    except ImportError:
        pass
    now = datetime.now(JST)
    reviewed = {r["id"]: r for r in load(REVIEWS, {"items": []})["items"]}
    posts = {p["id"]: p for p in load(HERE / "posts.json", {"items": []})["items"]}
    out = {
        "generatedAt": now.strftime("%Y-%m-%d %H:%M"),
        "threads": threads_part(now, reviewed, load(HERE / "metrics.json", {"records": []}),
                                load(HERE / "state.json", {"posted": {}}), posts),
        "instagram": instagram_part(now, reviewed, load(HERE / "instagram_metrics.json", {})),
    }
    TODAY_OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"振り返る投稿: Threads {len(out['threads'])} 本・Instagram {len(out['instagram'])} 本")
    for t in out["threads"]:
        b = t["baseline"]
        print(f"  {t['id']} {t['formName']} 閲覧{t['views']}（全体の中央値{b['allMedian']}・同じ型{b['formMedian']}・直前10本{b['recentMedian']}）"
              f" 反応{t['reactRate']}% {t['ageHours']}時間")
    for i in out["instagram"]:
        b = i["baseline"]
        print(f"  {i['id']} リーチ{i['reach']}（中央値{b['reachMedian']}・直前5本{b['recentReachMedian']}）"
              f" 平均視聴{i['ig_reels_avg_watch_time']}ms {i['ageHours']}時間")


def save(notes_path):
    notes = load(notes_path, {})
    today = load(TODAY_OUT, {"threads": [], "instagram": []})
    reviews = load(REVIEWS, {"items": []})
    done = {r["id"] for r in reviews["items"]}
    now = datetime.now(JST).strftime("%Y-%m-%d %H:%M")
    added = 0
    for item in today.get("threads", []) + today.get("instagram", []):
        if item["id"] in done or item["id"] not in notes:
            continue
        reviews["items"].append({**{k: v for k, v in item.items() if k != "text"}, "reviewedAt": now,
                                 "next": notes[item["id"]]})
        added += 1
    REVIEWS.write_text(json.dumps(reviews, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"振り返りを {added} 本残しました（合計 {len(reviews['items'])} 本）")


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "fetch":
        fetch()
    elif len(sys.argv) >= 3 and sys.argv[1] == "save":
        save(sys.argv[2])
    else:
        print(__doc__)
        sys.exit(1)
