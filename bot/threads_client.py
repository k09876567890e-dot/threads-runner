"""Threads API の薄いラッパー。

公式仕様（2026-09-22 時点で確認済み）:
- 投稿は2段階: POST /{user-id}/threads でコンテナ作成 → POST /{user-id}/threads_publish で公開
- テキスト投稿は500文字まで（絵文字はUTF-8バイト数でカウント）
- 1プロフィールあたり 250投稿 / 24時間
- link_attachment はテキストのみ投稿で使用可。リンクは5個まで
- 公開前に平均30秒待つことが推奨されている

未確認（実機で確認すること）:
- reply_to_id で自分の投稿に返信をぶら下げられる（複数の開発者資料で一致。公式リファレンス未確認）
- 返信が250投稿/日の枠と別枠か
"""

import os
import time
import requests

BASE = "https://graph.threads.com/v1.0"
TEXT_LIMIT = 500


class ThreadsError(RuntimeError):
    pass


class ThreadsClient:
    def __init__(self, user_id: str, access_token: str, timeout: int = 30):
        if not user_id or not access_token:
            raise ThreadsError("THREADS_USER_ID と THREADS_ACCESS_TOKEN が必要です")
        self.user_id = user_id
        self.token = access_token
        self.timeout = timeout

    # ---- 内部 ----
    def _post(self, path: str, data: dict) -> dict:
        data = {k: v for k, v in data.items() if v is not None}
        data["access_token"] = self.token
        r = requests.post(f"{BASE}/{path}", data=data, timeout=self.timeout)
        if r.status_code >= 400:
            raise ThreadsError(f"POST {path} -> {r.status_code}: {r.text}")
        return r.json()

    def _get(self, path: str, params: dict | None = None) -> dict:
        params = dict(params or {})
        params["access_token"] = self.token
        r = requests.get(f"{BASE}/{path}", params=params, timeout=self.timeout)
        if r.status_code >= 400:
            raise ThreadsError(f"GET {path} -> {r.status_code}: {r.text}")
        return r.json()

    # ---- 公開API ----
    def publishing_limit(self) -> dict:
        """残りの投稿枠を返す。"""
        return self._get(
            f"{self.user_id}/threads_publishing_limit",
            {"fields": "quota_usage,config,reply_quota_usage,reply_config"},
        )

    def create_container(
        self,
        text: str,
        link_attachment: str | None = None,
        reply_to_id: str | None = None,
        topic_tag: str | None = None,
    ) -> str:
        if count_text(text) > TEXT_LIMIT:
            raise ThreadsError(f"本文が{TEXT_LIMIT}文字（UTF-8バイト換算）を超えています")
        res = self._post(
            f"{self.user_id}/threads",
            {
                "media_type": "TEXT",
                "text": text,
                "link_attachment": link_attachment,
                "reply_to_id": reply_to_id,
                "topic_tag": topic_tag,
            },
        )
        return res["id"]

    def publish(self, creation_id: str) -> str:
        res = self._post(f"{self.user_id}/threads_publish", {"creation_id": creation_id})
        return res["id"]

    def post_text(
        self,
        text: str,
        link_attachment: str | None = None,
        reply_to_id: str | None = None,
        wait_seconds: int = 5,
    ) -> str:
        """テキスト投稿を作成して公開し、投稿IDを返す。"""
        container = self.create_container(text, link_attachment, reply_to_id)
        time.sleep(wait_seconds)
        return self.publish(container)


def count_text(text: str) -> int:
    """Threadsの文字数カウント。絵文字はUTF-8バイト数で数える仕様。

    通常の文字は1文字=1としてカウントし、非ASCIIのうち絵文字域はバイト数で数える。
    安全側に倒すため、ここでは「ASCIIは1、それ以外はUTF-8バイト数」で見積もる。
    """
    total = 0
    for ch in text:
        total += 1 if ord(ch) < 128 else len(ch.encode("utf-8"))
    return total


def client_from_env() -> ThreadsClient:
    from dotenv import load_dotenv

    load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))
    token = os.getenv("THREADS_ACCESS_TOKEN", "")
    uid = os.getenv("THREADS_USER_ID", "")
    if token and not uid:  # 番号が登録されていない時は、鍵から自分の番号を聞く
        r = requests.get(f"{BASE}/me", params={"fields": "id", "access_token": token}, timeout=30)
        uid = str(r.json().get("id", "")) if r.ok else ""
    return ThreadsClient(uid, token)
