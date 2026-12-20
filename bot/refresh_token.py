"""長期アクセストークンを更新する。

長期トークンは60日で切れる。60日以上更新しないと失効して、投稿が全部止まる。
月1回このスクリプトを実行する（タスクスケジューラに登録推奨）。

  python refresh_token.py

成功すると .env の THREADS_ACCESS_TOKEN を新しい値に書き換える。
"""

import os
import re
import requests
from dotenv import load_dotenv

HERE = os.path.dirname(os.path.abspath(__file__))
ENV = os.path.join(HERE, ".env")


def main():
    load_dotenv(ENV)
    token = os.getenv("THREADS_ACCESS_TOKEN", "")
    if not token:
        raise SystemExit(".env に THREADS_ACCESS_TOKEN がありません")

    r = requests.get(
        "https://graph.threads.com/refresh_access_token",
        params={"grant_type": "th_refresh_token", "access_token": token},
        timeout=30,
    )
    if r.status_code >= 400:
        raise SystemExit(f"更新に失敗: {r.status_code} {r.text}")

    data = r.json()
    new_token = data["access_token"]
    days = int(data.get("expires_in", 0)) // 86400

    with open(ENV, encoding="utf-8") as f:
        body = f.read()
    body = re.sub(r"^THREADS_ACCESS_TOKEN=.*$", f"THREADS_ACCESS_TOKEN={new_token}", body, flags=re.M)
    with open(ENV, "w", encoding="utf-8") as f:
        f.write(body)

    print(f"更新しました。あと{days}日有効です。")


if __name__ == "__main__":
    main()
