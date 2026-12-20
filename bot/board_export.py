"""運用ボード用に、Threads側の数字をまとめたJSONを作る。

使い方: python board_export.py 出力先.json
分析の型（保管庫の 分析の型.md）に沿って、次を出す。
- 投稿ごとの数字（出た時間帯・12〜36時間時点の表示・反応率）
- 要因ごとの比較（時間帯・型・軸・リンクの有無）
- 直近7日と、その前の7日の比較（診断用）
- 実施中の試験（bot/tests.json）の今の値と判定
"""
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import median

from threads_client import client_from_env

HERE = Path(__file__).parent
JST = timezone(timedelta(hours=9))
FORM_LABEL = {
    "jitsuwa": "実話（場面がある）",
    "jokyo": "読む人の状況＋言い切り",
    "dokuhaku": "男の独白（短い）",
    "old": "前の書き方・まとめ",
}
KIND_LABEL = {"keikoku": "注意喚起", "atama": "男の頭の中"}
ANGLE_LABEL = {"kokai": "後悔・弱さが見える", "iiate": "読む人の状況を言い当てる", "kaisetsu": "男の行動の解説"}
SLOT_LABEL = {"night": "深夜（0〜5時）", "morning": "朝〜昼（6〜14時）", "evening": "夕方〜夜（15〜23時）"}
START = datetime(2026, 9, 23, tzinfo=JST)
REACT_TARGET = 1.5  # Threadsのフォロワー5万未満の典型は1.5〜4%


def slot_of(hour):
    if hour < 6:
        return "night"
    if hour < 15:
        return "morning"
    return "evening"


def med(xs):
    xs = [x for x in xs if x is not None]
    return round(median(xs)) if xs else None


def views_at_24h(points):
    """(投稿からの時間, 表示) の中から、12〜36時間で24時間に一番近いものを返す"""
    cands = [(abs(a - 24), v, a) for a, v in points if 12 <= a <= 36]
    if not cands:
        return None, None
    _, v, a = min(cands)
    return v, round(a)


def summarize(rows):
    views = sum(r["views"] for r in rows)
    react = sum(r["react"] for r in rows)
    return {
        "n": len(rows),
        "median24": med([r["views24"] for r in rows]),
        "reactRate": round(react / views * 100, 2) if views else None,
        "react": react,
        "views": views,
    }


def main(out_path):
    client = client_from_env()
    uid = client.user_id
    now = datetime.now(JST)
    posts = {p["id"]: p for p in json.loads((HERE / "posts.json").read_text(encoding="utf-8"))["items"]}
    state = json.loads((HERE / "state.json").read_text(encoding="utf-8"))
    records = json.loads((HERE / "metrics.json").read_text(encoding="utf-8")).get("records", [])
    tests = json.loads((HERE / "tests.json").read_text(encoding="utf-8"))["tests"]

    # 持ち主が出した返信（reply_queue → replies_sent）も返信数に入るので、投稿ごとに数えて引く
    queue = json.loads((HERE / "reply_queue.json").read_text(encoding="utf-8"))["items"] if (HERE / "reply_queue.json").exists() else []
    sent = json.loads((HERE / "replies_sent.json").read_text(encoding="utf-8")) if (HERE / "replies_sent.json").exists() else {}
    own_replies = {}
    for q in queue:
        if q["reply_to"] in sent:
            own_replies[q.get("post")] = own_replies.get(q.get("post"), 0) + 1

    history = {}
    for r in records:
        history.setdefault(r["item_id"], []).append(r)

    rows = []
    for item_id, rec in state["posted"].items():
        at = datetime.fromisoformat(rec["at"]).astimezone(JST)
        res = client._get(f"/{rec['post_id']}/insights", {"metric": "views,likes,replies,reposts,quotes"})
        v = {d["name"]: d["values"][0]["value"] for d in res["data"]}
        p = posts.get(item_id, {})
        # セルフリプ（自分で付けたnoteリンク）と持ち主の返信も返信数に数えられるので、その分を引く
        own = (1 if p.get("reply") and v.get("replies", 0) > 0 else 0) + own_replies.get(item_id, 0)
        replies = max(v.get("replies", 0) - own, 0)
        react = v.get("likes", 0) + replies + v.get("reposts", 0) + v.get("quotes", 0)
        age_now = (now - at).total_seconds() / 3600
        # 記録した時刻。logged_at が無い古い記録は、Actions が実際に動いた時刻（その日の3〜5時）を4時とみなす
        def logged(r):
            if r.get("logged_at"):
                return datetime.fromisoformat(r["logged_at"])
            return datetime.fromisoformat(r["date"] + "T04:00:00+09:00")
        points = [((logged(r) - at).total_seconds() / 3600, r["views"]) for r in history.get(item_id, [])
                  if r["date"] != "2026-09-23"]  # 9/23の記録は手元で途中に取ったもので時刻が不明
        points.append((age_now, v.get("views", 0)))
        v24, a24 = views_at_24h(points)
        rows.append({
            "id": item_id,
            "at": at.strftime("%m/%d %H:%M"),
            "date": at.strftime("%Y-%m-%d"),
            "hour": at.hour,
            "slot": slot_of(at.hour),
            "slotLabel": SLOT_LABEL[slot_of(at.hour)],
            "head": (p.get("text", "").split("\n")[0])[:28],
            "form": p.get("form", "old"),
            "formLabel": FORM_LABEL.get(p.get("form", "old"), ""),
            "kind": p.get("kind", ""),
            "kindLabel": KIND_LABEL.get(p.get("kind", ""), "前の書き方"),
            "angle": p.get("angle", ""),
            "angleLabel": ANGLE_LABEL.get(p.get("angle", ""), ""),
            "views": v.get("views", 0),
            "views24": v24,
            "age24": a24,
            "ageNow": round(age_now),
            "likes": v.get("likes", 0),
            "replies": replies,
            "react": react,
            "reactRate": round(react / v["views"] * 100, 2) if v.get("views") else None,
            "link": bool(p.get("reply")),
            "linkUrl": (p.get("reply") or {}).get("link"),
        })
    rows.sort(key=lambda r: r["at"], reverse=True)
    new_style = [r for r in rows if r["form"] != "old"]

    def by(key, labels):
        out = []
        for k, label in labels.items():
            g = [r for r in new_style if r[key] == k]
            if g:
                out.append({"key": k, "label": label, **summarize(g)})
        return out

    factors = {
        "angle": by("angle", ANGLE_LABEL),
        "slot": by("slot", SLOT_LABEL),
        "form": by("form", {k: v for k, v in FORM_LABEL.items() if k != "old"}),
        "kind": by("kind", KIND_LABEL),
        "link": by("link", {True: "リンクあり", False: "リンクなし"}),
    }

    # 直近7日と、その前の7日（投稿した日で分ける）
    t7, t14 = now - timedelta(days=7), now - timedelta(days=14)
    this_w = [r for r in rows if datetime.fromisoformat(r["date"] + "T12:00:00+09:00") >= t7]
    prev_w = [r for r in rows if t14 <= datetime.fromisoformat(r["date"] + "T12:00:00+09:00") < t7]

    def clicks(since, until):
        d = client._get(f"/{uid}/threads_insights", {"metric": "clicks", "since": int(since.timestamp()), "until": int(until.timestamp())})
        vals = d["data"][0].get("link_total_values", []) if d.get("data") else []
        return [{"url": c["link_url"], "clicks": c["value"]} for c in vals]

    clicks_all = clicks(START, now)
    clicks_7 = clicks(t7, now)
    note_clicks = lambda cs: sum(c["clicks"] for c in cs if "note.com" in c["url"])
    followers = client._get(f"/{uid}/threads_insights", {"metric": "followers_count"})["data"][0]["total_value"]["value"]

    weekly = {
        "this": {**summarize(this_w), "noteClicks": note_clicks(clicks_7)},
        "prev": {**summarize(prev_w), "noteClicks": note_clicks(clicks_all) - note_clicks(clicks_7)},
    }

    # 試験の今の値
    test_out = []
    for t in tests:
        s, e = t["start"], t["end"]
        inwin = [r for r in rows if s <= r["date"] <= e and r["form"] != "old"]
        status = "実施中" if now.strftime("%Y-%m-%d") <= e else "判定待ち"
        item = {k: t[k] for k in ("id", "name", "hypothesis", "change", "start", "end", "baselineLabel", "successLabel", "ifSuccess", "ifFail")}
        if t["id"] == "time":
            g = [r for r in inwin if r["slot"] == "evening"]
            m = med([r["views24"] for r in g])
            sg = summarize(g)
            item.update(baseline=t["baseline"], current=m, n=len(g), reactRate=sg["reactRate"],
                        unit="12〜36時間時点の表示（中央値）")
            if status == "判定待ち":
                ok = (m or 0) >= t["threshold"] and (sg["reactRate"] or 0) >= t.get("reactThreshold", 0)
                item["verdict"] = "成功" if ok else "失敗（元に戻す）"
        elif t["id"] == "angle":
            ga = summarize([r for r in inwin if r["angle"] == "kokai"])
            gb = summarize([r for r in inwin if r["angle"] == "kaisetsu"])
            item.update(current=ga["reactRate"], baseline=gb["reactRate"], n=ga["n"], nBase=gb["n"],
                        unit="反応率：後悔型／解説型")
            if status == "判定待ち":
                a, b = ga["reactRate"] or 0, gb["reactRate"] or 0
                ok = ga["n"] > 0 and a >= t["reactThreshold"] and a >= b * t["ratio"]
                item["verdict"] = "成功" if ok else "失敗（別の型で試す）"
        elif t["id"] == "link":
            wl = [r for r in inwin if r["link"]]
            nl = [r for r in inwin if not r["link"]]
            ml, mn = med([r["views24"] for r in wl]), med([r["views24"] for r in nl])
            art = sum(c["clicks"] for c in clicks_all if "/n/" in c["url"])
            item.update(current=ml, baseline=mn, n=len(wl), nBase=len(nl), articleClicks=art,
                        clicksPerPost=round(art / len(wl), 1) if wl else None,
                        unit="12〜36時間時点の表示（中央値）：リンクあり／なし")
            if status == "判定待ち":
                ok = ml is not None and mn and ml >= mn * 0.8 and wl and art / len(wl) >= 1
                item["verdict"] = "成功" if ok else "失敗（やめる）"
        item["status"] = status
        test_out.append(item)

    # 日ごとの推移：毎日の記録（3〜5時ごろ）の差分を、前日の分として足す
    def logged_at(r):
        return datetime.fromisoformat(r["logged_at"]) if r.get("logged_at") else datetime.fromisoformat(r["date"] + "T04:00:00+09:00")
    day = {}
    for item_id, recs in history.items():
        recs = sorted((r for r in recs if r["date"] != "2026-09-23"), key=logged_at)
        pv = pr = 0
        for r in recs:
            rv = r.get("views", 0)
            rr = r.get("likes", 0) + r.get("replies", 0) + r.get("reposts", 0) + r.get("quotes", 0)
            d = (logged_at(r) - timedelta(hours=12)).strftime("%Y-%m-%d")
            slot = day.setdefault(d, {"date": d, "views": 0, "react": 0, "posts": 0})
            slot["views"] += max(rv - pv, 0)
            slot["react"] += max(rr - pr, 0)
            pv, pr = rv, rr
    for r in rows:
        if r["date"] in day:
            day[r["date"]]["posts"] += 1
    daily = sorted(day.values(), key=lambda x: x["date"])[-30:]

    stock = [p for i, p in posts.items() if i not in state["posted"]]
    total_views = sum(r["views"] for r in rows)
    total_react = sum(r["react"] for r in rows)
    out = {
        "posts": rows,
        "factors": factors,
        "weekly": weekly,
        "daily": daily,
        "tests": test_out,
        "reactTarget": REACT_TARGET,
        "clicks": clicks_all,
        "noteClicks": note_clicks(clicks_all),
        "followers": followers,
        "postCount": len(rows),
        "views": total_views,
        "react": total_react,
        "reactRate": round(total_react / total_views * 100, 2) if total_views else 0,
        "stock": len(stock),
        "stockWithLink": sum(1 for p in stock if p.get("reply")),
        "updatedAt": now.strftime("%Y-%m-%d %H:%M"),
    }
    Path(out_path).write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: out[k] for k in ("factors", "weekly", "tests", "noteClicks", "followers", "reactRate", "stock")}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main(sys.argv[1])
