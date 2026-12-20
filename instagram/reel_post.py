"""作ったリールを Instagram に送る（Instagram ログイン版の API）。

使い方:
  python reel_post.py test ID     … 動画を Instagram に送って「投稿できる状態」になるかだけ確かめる。公開はしない
  python reel_post.py post ID     … その1本を公開する（持ち主のOKが出た分だけ）
  python reel_post.py auto        … 定時実行用。approved の先頭を、前の投稿から minDaysBetween 日以上あいていれば公開する

動画は out/ID/ID.mp4（reel_make.py が作る）。
送り方は2通り。
  1. 直接送る（upload_type=resumable → rupload.facebook.com）。公開の置き場が要らない
  2. 公開の置き場（持ち主の公開リポジトリ hidari-reels）に置いて、その URL を読ませる（video_url）。
     Instagram ログイン版では 1 が断られる（2026-12-19 確認）ので、実際はこちら。鍵は Secrets の REELS_PUSH_TOKEN
鍵は GitHub Secrets の INSTAGRAM_ACCESS_TOKEN / INSTAGRAM_USER_ID。
"""
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

HERE = Path(__file__).parent
QUEUE = HERE / "reels_queue.json"
LOG = HERE / "reels_log.json"
JST = timezone(timedelta(hours=9))
VER = "v25.0"
BASE = f"https://graph.instagram.com/{VER}"


def log(entry):
    data = json.loads(LOG.read_text(encoding="utf-8")) if LOG.exists() else []
    entry["at"] = datetime.now(JST).strftime("%Y-%m-%d %H:%M")
    data.append(entry)
    LOG.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(entry, ensure_ascii=False))


def call(method, url, token, **kw):
    r = requests.request(method, url, params={**kw.pop("params", {}), "access_token": token}, timeout=120, **kw)
    try:
        data = r.json()
    except ValueError:
        data = {"raw": r.text[:300]}
    if r.status_code >= 400 or "error" in data:
        err = data.get("error", data)
        raise RuntimeError(f"{url.split('?')[0].replace(token, '***')} {r.status_code}: {json.dumps(err, ensure_ascii=False)[:400]}")
    return data


def create_container(uid, token, spec, mp4):
    base = {"media_type": "REELS", "caption": spec.get("caption", ""), "share_to_feed": "true"}
    errors = []
    try:  # 1. 直接送る
        c = call("POST", f"{BASE}/{uid}/media", token, params={**base, "upload_type": "resumable"})
        cid = c["id"]
        size = mp4.stat().st_size
        for host in (f"https://rupload.facebook.com/ig-api-upload/{VER}/{cid}", f"https://rupload.facebook.com/ig-api-upload/{cid}"):
            r = requests.post(host, headers={"Authorization": f"OAuth {token}", "offset": "0", "file_size": str(size)},
                              data=mp4.read_bytes(), timeout=300)
            if r.ok:
                return cid, "direct"
            errors.append(f"upload {r.status_code}: {r.text[:300]}")
    except RuntimeError as e:
        errors.append(str(e))
    url = publish_video(mp4) if os.getenv("REELS_PUSH_TOKEN") else ""
    if not url and os.getenv("REEL_PUBLIC_BASE"):
        url = f"{os.environ['REEL_PUBLIC_BASE'].rstrip('/')}/{mp4.name}"
    if url:  # 2. 公開の置き場から読ませる
        c = call("POST", f"{BASE}/{uid}/media", token, params={**base, "video_url": url})
        return c["id"], "video_url"
    raise RuntimeError("動画を送れなかった（公開の置き場の鍵 REELS_PUSH_TOKEN が無い）: " + " / ".join(errors))


def publish_video(mp4):
    """公開リポジトリ（持ち主が作った置き場）に動画を置き、誰でも読める URL を返す。
    Instagram ログイン版の API は直接送れない（2026-12-19 に試して「video_url が必要」で断られた）ため。"""
    import base64
    repo = os.getenv("REELS_PUBLIC_REPO", "k09876567890e-dot/hidari-reels")
    gh = {"Authorization": f"Bearer {os.environ['REELS_PUSH_TOKEN']}", "Accept": "application/vnd.github+json"}
    api = f"https://api.github.com/repos/{repo}/contents/{mp4.name}"
    old = requests.get(api, headers=gh, timeout=60)
    body = {"message": f"リール {mp4.stem}", "content": base64.b64encode(mp4.read_bytes()).decode()}
    if old.ok:
        body["sha"] = old.json()["sha"]
    r = requests.put(api, headers=gh, json=body, timeout=300)
    if not r.ok:
        raise RuntimeError(f"公開の置き場に置けなかった {r.status_code}: {r.text[:300]}")
    sha = r.json()["commit"]["sha"]
    url = f"https://raw.githubusercontent.com/{repo}/{sha}/{mp4.name}"
    for _ in range(12):  # 置いた直後は読めないことがあるので、読めるまで待つ
        if requests.head(url, timeout=30).ok:
            break
        time.sleep(5)
    return url


def wait_ready(cid, token, limit=600):
    start = time.time()
    while time.time() - start < limit:
        s = call("GET", f"{BASE}/{cid}", token, params={"fields": "status_code,status"})
        if s.get("status_code") == "FINISHED":
            return s
        if s.get("status_code") in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram 側の処理で止まった: {s}")
        time.sleep(10)
    raise RuntimeError("10分待っても投稿できる状態にならなかった")


def pick_auto(q):
    posted = [r for r in q["reels"] if r.get("status") == "posted" and r.get("postedAt")]
    if posted:
        last = max(datetime.strptime(r["postedAt"][:10], "%Y-%m-%d").date() for r in posted)
        if (datetime.now(JST).date() - last).days < q.get("minDaysBetween", 2):
            return None
    return next((r for r in q["reels"] if r.get("status") == "approved"), None)


def main(mode, rid=None):
    token, uid = os.getenv("INSTAGRAM_ACCESS_TOKEN", ""), os.getenv("INSTAGRAM_USER_ID", "")
    if token and not uid:  # 番号が登録されていない時は、鍵から自分の番号を聞く
        _me = requests.get(f"{BASE}/me", params={"fields": "user_id,id", "access_token": token}, timeout=30)
        uid = str((_me.json().get("user_id") or _me.json().get("id") or "")) if _me.ok else ""
    if not token or not uid:
        raise SystemExit("INSTAGRAM_ACCESS_TOKEN / INSTAGRAM_USER_ID が無い")
    q = json.loads(QUEUE.read_text(encoding="utf-8"))
    if mode == "auto":
        spec = pick_auto(q)
        if not spec:
            print("今日は出す分なし")
            return
    else:
        spec = next((r for r in q["reels"] if r["id"] == rid), None)
        if not spec:
            raise SystemExit(f"{rid} が在庫に無い")
    if mode in ("post", "auto") and spec.get("status") != "approved":
        raise SystemExit(f"{spec['id']} は status={spec.get('status')}。持ち主のOK（approved）が無いので出さない")
    if spec.get("status") == "posted":
        raise SystemExit(f"{spec['id']} は投稿済み")

    mp4 = HERE / "out" / spec["id"] / f"{spec['id']}.mp4"
    if not mp4.exists():
        sys.path.insert(0, str(HERE))
        import reel_make
        mp4 = reel_make.render(spec, mp4.parent)

    try:
        cid, how = create_container(uid, token, spec, mp4)
        wait_ready(cid, token)
    except RuntimeError as e:
        log({"id": spec["id"], "mode": mode, "ok": False, "error": str(e).replace(token, "***").replace(uid, "（ID）")})
        raise SystemExit(1)
    if mode == "test":
        log({"id": spec["id"], "mode": "test", "ok": True, "how": how, "note": "投稿できる状態まで確認。公開はしていない"})
        return
    try:
        pub = call("POST", f"{BASE}/{uid}/media_publish", token, params={"creation_id": cid})
        media = call("GET", f"{BASE}/{pub['id']}", token, params={"fields": "permalink,timestamp"})
    except RuntimeError as e:
        log({"id": spec["id"], "mode": mode, "ok": False, "error": str(e).replace(token, "***")})
        raise SystemExit(1)
    spec.update(status="posted", postedAt=datetime.now(JST).strftime("%Y-%m-%d %H:%M"),
                mediaId=pub["id"], link=media.get("permalink"))
    QUEUE.write_text(json.dumps(q, ensure_ascii=False, indent=2), encoding="utf-8")
    log({"id": spec["id"], "mode": mode, "ok": True, "how": how, "link": media.get("permalink")})


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
