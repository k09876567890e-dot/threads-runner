"""下書きの検査と、OKが出た下書きを在庫（posts.json）に足す。

  python bot/check_posts.py bot/drafts/2026-12-17.json          # 検査だけ
  python bot/check_posts.py bot/drafts/2026-12-17.json --add    # 検査して posts.json の末尾に足す

--add は、持ち主がOKした後にだけ使う。posts.json に入ると、次の自動投稿の回から順に出る。
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
KINDS = {"keikoku", "atama"}
FORMS = {"jitsuwa", "jokyo", "dokuhaku", "old"}
LINK_PREFIX = "https://note.com/vast_gerbil398/n/"


def check(items, posts):
    errors = []
    used = {p["id"] for p in posts["items"]}
    used_text = {p["text"] for p in posts["items"]}
    seen = set()
    prev_link = None
    for it in items:
        i = it.get("id", "?")
        for key in ("id", "kind", "form", "text"):
            if not it.get(key):
                errors.append(f"{i}: {key} がない")
        if i in used or i in seen:
            errors.append(f"{i}: id が重複")
        seen.add(i)
        if it.get("kind") not in KINDS:
            errors.append(f"{i}: kind は {sorted(KINDS)} のどれか")
        if it.get("form") not in FORMS:
            errors.append(f"{i}: form は {sorted(FORMS)} のどれか")
        text = it.get("text", "")
        if len(text) > 500:
            errors.append(f"{i}: 本文が500字を超えている（{len(text)}字）")
        if "#" in text or "＃" in text:
            errors.append(f"{i}: 本文に # がある（トピックタグになる）")
        if "http" in text:
            errors.append(f"{i}: 本文にURLがある（リンクはセルフリプだけ）")
        if text in used_text:
            errors.append(f"{i}: 投稿済みと同じ本文")
        reply = it.get("reply")
        link = None
        if reply:
            link = reply.get("link")
            if not link or not link.startswith(LINK_PREFIX):
                errors.append(f"{i}: セルフリプのリンクは {LINK_PREFIX} で始まる記事だけ")
            if "http" in reply.get("text", ""):
                errors.append(f"{i}: セルフリプの文にURLを書かない（link に入れる）")
        if link:
            if link == prev_link:
                errors.append(f"{i}: 前のリンク付き投稿と同じ記事を続けて貼っている")
            prev_link = link
    linked = sum(1 for it in items if it.get("reply"))
    if items and linked > len(items) / 2:
        errors.append(f"リンク付きが {linked}/{len(items)} 本。半分以下にする")
    return errors


def main():
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    draft_path = Path(sys.argv[1])
    add = "--add" in sys.argv
    draft = json.loads(draft_path.read_text(encoding="utf-8"))
    posts_path = HERE / "posts.json"
    posts = json.loads(posts_path.read_text(encoding="utf-8"))
    items = draft["items"]
    errors = check(items, posts)
    for it in items:
        print(f"--- {it['id']} ({it['kind']}/{it['form']}) {len(it['text'])}字{' ＋記事' if it.get('reply') else ''}")
        print(it["text"])
    if errors:
        print("\n検査で止まりました:")
        for e in errors:
            print(" -", e)
        sys.exit(1)
    print(f"\n検査OK（{len(items)}本）")
    if not add:
        return
    keep = ("id", "kind", "form", "angle", "text", "reply", "follow_up")
    for it in items:
        posts["items"].append({k: it.get(k) for k in keep if k in it or k in ("reply", "follow_up")})
    posts["version"] = posts.get("version", 0) + 1
    posts["note"] = f"{draft.get('batch', '')}弾 {len(items)}本を追加（{draft.get('made', '')}作成・持ち主OK）"
    tmp = posts_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(posts, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(posts_path)
    draft["status"] = "持ち主OK・在庫に追加済み"
    draft_path.write_text(json.dumps(draft, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"posts.json に {len(items)} 本を足しました（version {posts['version']}）")


if __name__ == "__main__":
    main()
