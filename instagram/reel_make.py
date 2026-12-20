"""リールの動画を作る（Muse で出していた形に合わせた版。2026-12-19）。

使い方: python reel_make.py reels_queue.json ID [出力フォルダ]
出力: 出力フォルダ/ID.mp4（縦1080×1920・30fps・自作BGM付き）と ID.jpg（表紙）と caption.txt

形（12/16 のリールを見て合わせた）:
  1. 表紙   … 小見出し（黄）→ 大見出し（白）→ 黄色の大きな文字 → 一言（白）
  2. 中身   … 上に黄色の札、番号つきの項目を2つまで（見出し＋説明）、下に黄色の線と一言
  3. 最後   … まとめ（白）→ 続きは note → 保存のお願い（黄）→ @hidari_left_14 | 元遊び人の本音
背景はどの画面も同じ1枚（暗い街の写真。bg/ にある自由に使える写真）を暗くして使う。
台本は reels_queue.json の1件（形は README を参照）。
"""
import json
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).parent
W, H = 1080, 1920
WHITE = (255, 255, 255)
SOFT = (226, 226, 226)
YELLOW = (246, 200, 92)
DARK = (34, 30, 26)
GREY = (190, 190, 190)
HANDLE = "@hidari_left_14"
FONT_DIRS = ["/usr/share/fonts/opentype/noto", "/usr/share/fonts/noto-cjk", "/usr/share/fonts/truetype/noto"]


def _font_path(weight):
    name = "NotoSansCJK-Bold.ttc" if weight == "bold" else "NotoSansCJK-Medium.ttc"
    for d in FONT_DIRS:
        p = Path(d) / name
        if p.exists():
            return str(p)
        p = Path(d) / "NotoSansCJK-Regular.ttc"
        if weight != "bold" and p.exists():
            return str(p)
    raise SystemExit("日本語のフォント（fonts-noto-cjk）が入っていない")


_cache = {}


def font(size, weight="bold"):
    key = (size, weight)
    if key not in _cache:
        _cache[key] = ImageFont.truetype(_font_path(weight), size, index=0)  # 0 = 日本語
    return _cache[key]


def fit(d, lines, size, max_w, weight="bold", min_size=34):
    """一番長い行が max_w に収まるまで文字を小さくする"""
    while size > min_size and max(d.textlength(l, font=font(size, weight)) for l in lines) > max_w:
        size -= 2
    return size


def center_text(d, y, text, size, color, weight="bold", shadow=True):
    f = font(size, weight)
    x = (W - d.textlength(text, font=f)) / 2
    if shadow:
        d.text((x + 3, y + 3), text, font=f, fill=(0, 0, 0))
    d.text((x, y), text, font=f, fill=color)


def background(path):
    img = Image.open(path).convert("RGB")
    s = max(W / img.width, H / img.height)
    img = img.resize((round(img.width * s), round(img.height * s)), Image.LANCZOS)
    left, top = (img.width - W) // 2, (img.height - H) // 2
    img = img.crop((left, top, left + W, top + H)).filter(ImageFilter.GaussianBlur(2))
    dark = Image.new("RGB", (W, H), (0, 0, 0))
    return Image.blend(img, dark, 0.6)


def cover(bg, c):
    img = bg.copy()
    d = ImageDraw.Draw(img)
    center_text(d, 470, c["kicker"], fit(d, [c["kicker"]], 42, 960), YELLOW)
    size = fit(d, c["title"], 80, 980)
    y = 640
    for line in c["title"]:
        center_text(d, y, line, size, WHITE)
        y += int(size * 1.65)
    big = fit(d, [c["big"]], 116, 1000)
    center_text(d, max(y + 110, 1040), c["big"], big, YELLOW)
    center_text(d, 1320, c["sub"], fit(d, [c["sub"]], 46, 960, "medium"), WHITE, "medium")
    center_text(d, 1700, HANDLE, 40, GREY, "medium", shadow=False)
    return img


def pill(d, cy, text):
    f = font(44)
    w = d.textlength(text, font=f) + 80
    x0 = (W - w) / 2
    d.rounded_rectangle((x0, cy - 44, x0 + w, cy + 44), radius=44, fill=YELLOW)
    d.text((x0 + 40, cy - 30), text, font=f, fill=DARK)


def slide(bg, s):
    img = bg.copy()
    d = ImageDraw.Draw(img)
    pill(d, 290, s["label"])
    left, max_w = 186, W - 186 - 40
    y = 500
    for it in s["items"][:2]:
        cx, cy = 112, y + 42
        d.ellipse((cx - 38, cy - 38, cx + 38, cy + 38), fill=YELLOW)
        f = font(44)
        d.text((cx - d.textlength(it["mark"], font=f) / 2, cy - 31), it["mark"], font=f, fill=DARK)
        hs = fit(d, it["head"], 62, max_w)
        for line in it["head"]:
            d.text((left + 3, y + 3), line, font=font(hs), fill=(0, 0, 0))
            d.text((left, y), line, font=font(hs), fill=WHITE)
            y += int(hs * 1.3)
        y += 6
        bs = fit(d, it.get("body", []) or [" "], 44, max_w, "medium")
        for line in it.get("body", []):
            d.text((left, y), line, font=font(bs, "medium"), fill=SOFT)
            y += int(bs * 1.4)
        y += 110
    d.rectangle((66, 1560, W - 66, 1565), fill=YELLOW)
    center_text(d, 1610, s["footer"], fit(d, [s["footer"]], 50, 960), YELLOW)
    center_text(d, 1790, HANDLE, 40, GREY, "medium", shadow=False)
    return img


def end(bg, e):
    img = bg.copy()
    d = ImageDraw.Draw(img)
    size = fit(d, e["title"], 80, 980)
    y = 560
    for line in e["title"]:
        center_text(d, y, line, size, WHITE)
        y += int(size * 1.7)
    y += 90
    ls = fit(d, e["lines"], 48, 960, "medium")
    for line in e["lines"]:
        center_text(d, y, line, ls, WHITE, "medium")
        y += int(ls * 1.6)
    y += 90
    ns = fit(d, e["note"], 50, 960, "medium")
    for line in e["note"]:
        center_text(d, y, line, ns, WHITE, "medium")
        y += int(ns * 1.5)
    center_text(d, max(y + 90, 1540), e["cta"], fit(d, [e["cta"]], 46, 960), YELLOW)
    center_text(d, 1700, f"{HANDLE}  |  元遊び人の本音", 40, GREY, "medium", shadow=False)
    return img


def seconds_for(s):
    chars = sum(len(l) for it in s["items"] for l in it["head"] + it.get("body", []))
    return round(min(7.0, max(5.0, 2.5 + 0.06 * chars)), 2)


def render(spec, out_dir):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    bg = background(HERE / spec.get("bg", "bg/night_alley_1.jpg"))
    shots = [(cover(bg, spec["cover"]), 3.5)]
    shots += [(slide(bg, s), seconds_for(s)) for s in spec["slides"]]
    shots.append((end(bg, spec["end"]), 6.0))
    names = []
    for i, (img, _) in enumerate(shots):
        p = out / f"{spec['id']}_{i:02d}.png"
        img.save(p)
        names.append(p)
    shots[0][0].save(out / f"{spec['id']}.jpg", quality=92)

    fade = 0.3
    total = sum(s for _, s in shots) - fade * (len(shots) - 1)
    bgm = out / "bgm.wav"
    subprocess.run([sys.executable, str(HERE / "make_bgm.py"), str(bgm), f"{total + 2:.1f}"], check=True)

    cmd = ["ffmpeg", "-y", "-loglevel", "error"]
    for p, (_, sec) in zip(names, shots):
        cmd += ["-loop", "1", "-t", f"{sec}", "-framerate", "30", "-i", str(p)]
    cmd += ["-i", str(bgm)]
    chain, prev, offset = [], "[0:v]", 0.0
    for i in range(1, len(shots)):
        offset += shots[i - 1][1] - fade
        label = f"[v{i}]"
        chain.append(f"{prev}[{i}:v]xfade=transition=fade:duration={fade}:offset={offset:.2f}{label}")
        prev = label
    chain.append(f"{prev}format=yuv420p[v]")
    a = len(shots)
    chain.append(f"[{a}:a]atrim=0:{total:.2f},afade=t=in:d=0.5,afade=t=out:st={total - 1.5:.2f}:d=1.5,volume=0.8[a]")
    mp4 = out / f"{spec['id']}.mp4"
    cmd += ["-filter_complex", ";".join(chain), "-map", "[v]", "-map", "[a]", "-t", f"{total:.2f}",
            "-r", "30", "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-profile:v", "high",
            "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-movflags", "+faststart", str(mp4)]
    subprocess.run(cmd, check=True)
    (out / "caption.txt").write_text(spec.get("caption", ""), encoding="utf-8")
    for p in names:
        p.unlink()
    bgm.unlink()
    print(f"{mp4}  {total:.1f}秒  画面{len(shots)}枚  {mp4.stat().st_size // 1024}KB")
    return mp4


def find(queue_path, rid):
    q = json.loads(Path(queue_path).read_text(encoding="utf-8"))
    for r in q["reels"]:
        if r["id"] == rid:
            return r
    raise SystemExit(f"{rid} が {queue_path} に無い")


if __name__ == "__main__":
    spec = find(sys.argv[1], sys.argv[2])
    render(spec, sys.argv[3] if len(sys.argv) > 3 else HERE / "out" / spec["id"])
