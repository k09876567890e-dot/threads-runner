"""リールの動画を作る（音なし。音は持ち主がアプリで投稿するときに流行曲を付ける）。

使い方: python make_reel.py reels/R1.json
出力: out/R1/ に画面ごとの画像と R1.mp4（縦1080×1920・30fps）
型は 保管庫の Instagram設計.md / リール案.md：黒地・明朝体・白＋差し色、1画面1項目、表紙→7項目→最後に note への案内。
文頭に * を付けた行は差し色にする。
"""
import json
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).parent
W, H = 1080, 1920
BG = (10, 10, 12)
WHITE = (242, 240, 236)
ACCENT = (222, 92, 112)   # 差し色（ローズ）。似たアカウントの金色と分ける
FAINT = (120, 116, 124)
SERIF = "C:/Windows/Fonts/NotoSerifJP-VF.ttf"
FFMPEG = "ffmpeg"


def font(size, weight=700):
    f = ImageFont.truetype(SERIF, size)
    try:
        f.set_variation_by_axes([weight])
    except Exception:
        pass
    return f


def draw_lines(d, lines, size, top_y=None, gap=1.45, weight=700, center_y=H * 0.47):
    f = font(size, weight)
    line_h = int(size * gap)
    total = line_h * len(lines)
    y = top_y if top_y is not None else int(center_y - total / 2)
    for raw in lines:
        color = ACCENT if raw.startswith("*") else WHITE
        text = raw.lstrip("*")
        w = d.textlength(text, font=f)
        d.text(((W - w) / 2, y), text, font=f, fill=color)
        y += line_h
    return y


def fit_size(d, lines, start, min_size=56, max_w=W - 160, weight=700):
    size = start
    while size > min_size:
        f = font(size, weight)
        if max(d.textlength(l.lstrip("*"), font=f) for l in lines) <= max_w:
            break
        size -= 2
    return size


def frame(path, kind, lines, small=None, num=None, total=None):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    if kind == "cover":
        size = fit_size(d, lines, 104)
        draw_lines(d, lines, size, gap=1.5)
    elif kind == "item":
        if small:  # 途中から見た人にも何の話か分かるように、上に小さく題名
            f = font(40, 500)
            d.text(((W - d.textlength(small, font=f)) / 2, 330), small, font=f, fill=FAINT)
        size = fit_size(d, lines, 88)
        line_h = int(size * 1.5)
        block = line_h * len(lines) + 110
        top = int(H * 0.47 - block / 2)
        nf = font(56, 600)
        n = f"{num:02d}"
        d.text(((W - d.textlength(n, font=nf)) / 2, top), n, font=nf, fill=ACCENT)
        draw_lines(d, lines, size, top_y=top + 110, gap=1.5)
    else:  # end
        size = fit_size(d, lines, 96)
        y = draw_lines(d, lines, size, gap=1.5, center_y=H * 0.44)
        if small:
            f = font(46, 500)
            d.text(((W - d.textlength(small, font=f)) / 2, y + 40), small, font=f, fill=ACCENT)
        f = font(36, 500)
        handle = "@hidari_left_14"
        d.text(((W - d.textlength(handle, font=f)) / 2, y + 140), handle, font=f, fill=FAINT)
    img.save(path)


def seconds(lines):
    chars = sum(len(l.lstrip("*")) for l in lines)
    return max(1.8, min(2.6, 0.9 + 0.07 * chars))


def main(spec_path):
    spec = json.loads(Path(spec_path).read_text(encoding="utf-8"))
    out = HERE / "out" / spec["id"]
    out.mkdir(parents=True, exist_ok=True)
    shots = [("00_cover.png", 2.0)]
    frame(out / "00_cover.png", "cover", spec["cover"])
    items = spec["items"]
    for i, lines in enumerate(items, 1):
        name = f"{i:02d}_item.png"
        frame(out / name, "item", lines, small=spec.get("title_small"), num=i, total=len(items))
        shots.append((name, round(seconds(lines), 2)))
    frame(out / "99_end.png", "end", spec["end"], small=spec.get("end_small"))
    shots.append(("99_end.png", 2.5))

    lst = out / "list.txt"
    body = "".join(f"file '{n}'\nduration {s}\n" for n, s in shots) + f"file '{shots[-1][0]}'\n"
    lst.write_text(body, encoding="utf-8")
    mp4 = out / f"{spec['id']}.mp4"
    length = sum(s for _, s in shots)
    # 無音のリールは見られにくくなる（Instagram公式）ので、自作のBGMを必ず入れる。最後の1.5秒で消す
    bgm = (HERE / spec.get("bgm", "bgm/bgm_lofi.wav")).resolve()
    subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst),
                    "-i", str(bgm),
                    "-filter_complex", f"[0:v]fps=30,format=yuv420p[v];[1:a]atrim=0:{length},afade=t=out:st={length - 1.5}:d=1.5,volume=0.8[a]",
                    "-map", "[v]", "-map", "[a]", "-t", f"{length}",
                    "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-c:a", "aac", "-b:a", "160k",
                    "-movflags", "+faststart", str(mp4)], check=True, cwd=out)
    (out / "caption.txt").write_text(spec.get("caption", ""), encoding="utf-8")
    print(f"{mp4}  {sum(s for _, s in shots):.1f}秒  画面{len(shots)}枚")


if __name__ == "__main__":
    main(sys.argv[1])
