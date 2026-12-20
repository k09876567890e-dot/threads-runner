# threads-bot

Threads と Instagram の投稿・数字の記録・返信を、GitHub Actions で動かす仕組み（コードと workflow だけ）。
データ（投稿の在庫・数字・返信など）は別の非公開リポジトリにあり、workflow が実行の時だけ取り出して使う。
鍵はすべて GitHub の Secrets にあり、このリポジトリには入っていない。
