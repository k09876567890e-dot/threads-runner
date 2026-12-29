"""運用ボード（note×Threads 運用ボード）に書き込む中身を、リポジトリの記録から作る。

使い方: python bot/board_payload.py 今の推移.json 出力先.json
  今の推移.json … ボードの metrics/history の data をそのまま保存したもの（無ければ空の {} でよい）
出力: {"threads": ..., "instagram": ..., "history": ...}
  threads   … bot/board_threads.json（毎日 insights.yml が作る）。metrics/threads に merge する
  instagram … bot/instagram_metrics.json（毎日 instagram.yml が作る）。metrics/instagram に merge する
              （taps・goalReach・goalTaps・testStart・testEnd はボード側だけにあるので、merge なら消えない）
  history   … 推移の rows に、今日の1行（Threadsのフォロワー・noteへのクリック合計）を足したもの。
              noteの数字（PV・メンバー・フォロワー）は、bot/note_numbers.json（PCのClaude Codeが入れる）の日付が今日のときだけ入れる
  noteNumbers … note_numbers.json が今日の日付のときだけ。metrics/summary の note・goal と metrics/sales に入れる分
"""
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).parent
JST = timezone(timedelta(hours=9))
NOTE_KEYS = ("notePv", "notePvWeek", "paidShareWeek", "members", "noteFollowers")



def _per_day():
    """bot/config.json の maxPerDay（1日に出す本数）。読めなければ「—」"""
    try:
        import json as _j, os as _o
        with open(_o.path.join(_o.path.dirname(_o.path.abspath(__file__)), "config.json"), encoding="utf-8") as f:
            return _j.load(f).get("maxPerDay", "—")
    except Exception:
        return "—"

def load(path, default):
    p = Path(path)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def note_clicks_total(threads):
    clicks = threads.get("clicks") or []
    total = 0
    for c in clicks if isinstance(clicks, list) else []:
        if "note.com" in str(c.get("url", "")):
            total += c.get("clicks") or 0
    return total or (threads.get("noteClicks") or {}).get("total")


def note_date(rows):
    for r in reversed(rows):
        if r.get("notePvWeek") is not None:
            return r["date"]
    return None


def summary_part(threads, insta, last, rows):
    """ホームの「時点」と「今日の結論」。数字から言えることだけを書く"""
    now = datetime.now(JST)
    w = (threads.get("weekly") or {}).get("this") or {}
    nd = note_date(rows)
    nd_txt = f"{int(nd[5:7])}/{int(nd[8:10])}" if nd else "未記録"
    ig_at = str(insta.get("updatedAt") or "")[:10]
    pending = [
        {"t": "Threads", "b": f"直近7日で{w.get('n', 0)}本・表示{w.get('views', 0)}・noteへのクリック{w.get('noteClicks', 0)}回。フォロワー{threads.get('followers', '—')}人。"},
        {"t": "在庫", "b": (f"残り{threads.get('stock', '—')}本（リンク付き{threads.get('stockWithLink', '—')}本）。1日{_per_day()}本で出る。在庫が少なくなったら下書きを作ってOKを聞く。"
                            if threads.get("stock") != 0 else "在庫切れで、投稿は止まっている。次の下書きを足せば、1日" + str(_per_day()) + "本で再開する。")},
        {"t": "note・売上", "b": f"{nd_txt}時点の数字のまま。日曜の夜（PCが点いている時）にまとめて更新する。"},
        {"t": "Instagram", "b": (f"{ig_at}時点の数字のまま。うまく取れていない（理由は {insta.get('error')}）。" if insta.get("error")
                                 else f"{ig_at}の数字。毎晩23時半に自動で記録している。")},
    ]
    points = [
        f"在庫{threads.get('stock', '—')}本・リンク付き{threads.get('stockWithLink', '—')}本",
        f"noteへのクリック 累計{note_clicks_total(threads) or '—'}回",
        f"noteの数字は{nd_txt}時点",
    ]
    return {
        "updatedAt": f"{now:%Y-%m-%d %H:%M}（Threads）",
        "followersPrev": last.get("threadsFollowers"),
        "points": points,
        "pending": pending,
    }


def main(history_path, out_path):
    today = datetime.now(JST).strftime("%Y-%m-%d")
    threads = load(HERE / "board_threads.json", {})
    insta = load(HERE / "instagram_metrics.json", {})
    hist = load(history_path, {})
    same_day = [r for r in hist.get("rows", []) if r.get("date") == today]
    rows = [r for r in hist.get("rows", []) if r.get("date") != today]
    last = rows[-1] if rows else {}
    # noteの数字は週1の手入力の日だけ入れる。古い値を今日の行に写すと推移が実際と違って見えるため写さない
    row = {"date": today}
    for k in NOTE_KEYS:
        if same_day and same_day[-1].get(k) is not None:
            row[k] = same_day[-1][k]
    # PCのClaude Codeが push した noteの数字（bot/note_numbers.json）が今日の日付なら、今日の行に入れる
    nn = load(HERE / "note_numbers.json", {})
    note_today = nn if nn.get("date") == today else None
    if note_today:
        for k in NOTE_KEYS:
            if note_today.get(k) is not None:
                row[k] = note_today[k]
    row["threadsFollowers"] = threads.get("followers", last.get("threadsFollowers"))
    row["noteClicksTotal"] = note_clicks_total(threads) if threads else last.get("noteClicksTotal")
    rows.append(row)
    out = {"threads": threads, "instagram": insta, "history": {"rows": rows},
           "summary": summary_part(threads, insta, last, rows)}
    if note_today:  # metrics/summary の note・goal に入れる分（今日 note の数字が届いた日だけ）
        out["noteNumbers"] = {
            "note": {k2: note_today[k1] for k1, k2 in (("notePv", "pv"), ("notePvWeek", "pvWeek"),
                     ("paidShareWeek", "paidShareWeek"), ("noteFollowers", "followers")) if note_today.get(k1) is not None},
            "goal": {"members": note_today["members"]} if note_today.get("members") is not None else {},
            "sales": note_today.get("sales") or [],
        }
    Path(out_path).write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    print("ボードに書く中身を作りました")  # 公開の記録に数字を残さない


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
