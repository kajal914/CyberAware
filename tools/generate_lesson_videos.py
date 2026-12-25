#!/usr/bin/env python3
"""
Renders the video lessons defined in media_content.py into real video files.

Each "scene" (title / content / end) is drawn as a 1280x720 frame with
Pillow, following a tiny manual animation (fade + slide), then the frame
sequence is encoded to MP4 (H.264) and WebM (VP9) with ffmpeg, plus a JPEG
poster frame. Output goes to static/videos/.

Usage:
    python3 tools/generate_lesson_videos.py            # all lessons
    python3 tools/generate_lesson_videos.py --slug phishing-in-60
    python3 tools/generate_lesson_videos.py --fps 24 --quick   # faster draft

No network access and no external video assets are used — everything is
drawn from scratch, so this is safe to re-run any time the lesson content
changes.
"""

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from media_content import _VIDEO_LESSONS_SOURCE  # noqa: E402

W, H = 1280, 720
OUT_DIR = Path(__file__).resolve().parent.parent / "static" / "videos"
FONT_DIR = "/usr/share/fonts/truetype/dejavu"

# Palette matches static/css/style.css --ink-950/900/800, --amber-500, --cyan-400
INK_950 = (11, 15, 20)
INK_900 = (16, 22, 29)
INK_800 = (22, 30, 39)
INK_LINE = (42, 55, 66)
AMBER = (242, 163, 62)
CYAN = (79, 209, 197)
TEXT_PRIMARY = (233, 237, 241)
TEXT_SECONDARY = (154, 167, 178)
RED = (224, 90, 90)
GREEN = (92, 201, 138)


def font(name, size):
    path = {
        "bold": f"{FONT_DIR}/DejaVuSans-Bold.ttf",
        "regular": f"{FONT_DIR}/DejaVuSans.ttf",
        "mono": f"{FONT_DIR}/DejaVuSansMono-Bold.ttf",
    }[name]
    return ImageFont.truetype(path, size)


F_TITLE = font("bold", 64)
F_SUBTITLE = font("regular", 30)
F_HEAD = font("bold", 46)
F_BODY = font("regular", 32)
F_LABEL = font("mono", 22)
F_SMALL = font("regular", 22)


def ease_out(t):
    return 1 - (1 - t) ** 3


def lerp(a, b, t):
    return a + (b - a) * t


def lerp_color(c1, c2, t):
    return tuple(int(lerp(a, b, t)) for a, b in zip(c1, c2))


def draw_bg(draw):
    for y in range(H):
        t = y / H
        draw.line([(0, y), (W, y)], fill=lerp_color(INK_950, INK_900, t))
    draw.rectangle([0, 0, W, 6], fill=AMBER)


def wrap_text(text, fnt, max_width, draw):
    words = text.split()
    lines, cur = [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if draw.textlength(trial, font=fnt) <= max_width:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


ICONS = {
    "envelope": "\u2709",
    "magnifier": "\U0001F50D",
    "lock": "\U0001F512",
    "shield": "\U0001F6E1",
    "key": "\U0001F511",
    "phone": "\U0001F4F1",
}


def draw_icon_badge(im, draw, cx, cy, r, icon_key, alpha=1.0):
    ring = lerp_color(INK_800, CYAN, min(alpha, 1))
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=INK_800, outline=CYAN, width=3)
    glyph = ICONS.get(icon_key, "\u25CF")
    try:
        gf = ImageFont.truetype(f"{FONT_DIR}/DejaVuSans.ttf", int(r * 1.1))
        bbox = draw.textbbox((0, 0), glyph, font=gf)
        gw, gh = bbox[2] - bbox[0], bbox[3] - bbox[1]
        draw.text((cx - gw / 2 - bbox[0], cy - gh / 2 - bbox[1]), glyph, font=gf, fill=AMBER)
    except Exception:
        pass


def frame_title(progress, scene):
    im = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(im)
    draw_bg(d)
    t = ease_out(min(progress / 0.5, 1.0))
    y_off = int((1 - t) * 40)
    alpha_txt = t

    d.text((W // 2, H // 2 - 110), "// CYBERAWARE", font=F_LABEL,
           fill=lerp_color(INK_900, CYAN, alpha_txt), anchor="mm")

    title = scene["title"]
    bbox = d.textbbox((0, 0), title, font=F_TITLE)
    tw = bbox[2] - bbox[0]
    d.text((W // 2, H // 2 - 20 + y_off), title, font=F_TITLE,
           fill=lerp_color(INK_950, TEXT_PRIMARY, alpha_txt), anchor="mm")

    sub = scene.get("subtitle", "")
    if sub:
        d.text((W // 2, H // 2 + 50 + y_off), sub, font=F_SUBTITLE,
                fill=lerp_color(INK_950, AMBER, alpha_txt), anchor="mm")

    bar_w = 220
    d.rectangle([W // 2 - bar_w // 2, H // 2 + 100, W // 2 - bar_w // 2 + int(bar_w * t), H // 2 + 104],
                fill=CYAN)
    return im


def frame_end(progress, scene):
    im = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(im)
    draw_bg(d)
    t = ease_out(min(progress / 0.4, 1.0))
    r = int(70 * t)
    d.ellipse([W // 2 - r, H // 2 - 130 - r, W // 2 + r, H // 2 - 130 + r],
              outline=GREEN, width=6)
    if t > 0.5:
        ct = (t - 0.5) / 0.5
        d.line([(W // 2 - 26, H // 2 - 130), (W // 2 - 8, H // 2 - 108)],
               fill=GREEN, width=7, joint="curve")
        d.line([(W // 2 - 8, H // 2 - 108), (W // 2 + 30, H // 2 - 158)],
               fill=GREEN, width=7, joint="curve")
    d.text((W // 2, H // 2 - 20), scene["title"], font=F_TITLE, fill=TEXT_PRIMARY, anchor="mm")
    if scene.get("subtitle"):
        d.text((W // 2, H // 2 + 40), scene["subtitle"], font=F_SUBTITLE, fill=TEXT_SECONDARY, anchor="mm")
    return im


def frame_content(progress, scene, scene_no, total_scenes, checkpoint_flash):
    im = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(im)
    draw_bg(d)

    # header row
    head_t = ease_out(min(progress / 0.35, 1.0))
    draw_icon_badge(im, d, 90, 100, 46, scene.get("icon", "shield"), head_t)
    d.text((160, 70), f"{scene_no:02d} / {total_scenes:02d}", font=F_LABEL,
           fill=lerp_color(INK_900, TEXT_SECONDARY, head_t))
    d.text((160, 96), scene["title"], font=F_HEAD,
           fill=lerp_color(INK_950, TEXT_PRIMARY, head_t))
    d.line([(70, 170), (W - 70, 170)], fill=INK_LINE, width=2)

    bullets = scene.get("bullets", [])
    y = 220
    for i, b in enumerate(bullets):
        b_start = 0.35 + i * 0.12
        bt = ease_out(max(0.0, min((progress - b_start) / 0.25, 1.0)))
        if bt <= 0:
            continue
        x_off = int((1 - bt) * 30)
        lines = wrap_text(b, F_BODY, W - 220, d)
        dot_y = y + 20
        d.ellipse([70 + x_off, dot_y - 7, 84 + x_off, dot_y + 7],
                  fill=lerp_color(INK_900, AMBER, bt))
        for li, line in enumerate(lines):
            d.text((104 + x_off, y + li * 40), line, font=F_BODY,
                   fill=lerp_color(INK_950, TEXT_PRIMARY, bt))
        y += 40 * len(lines) + 26

    # progress bar across full width, bottom
    prog_w = int(W * min(progress, 1.0))
    d.rectangle([0, H - 8, W, H], fill=INK_800)
    d.rectangle([0, H - 8, prog_w, H], fill=CYAN)

    if checkpoint_flash and scene.get("checkpoint"):
        band_h = 74
        d.rectangle([0, H - 8 - band_h, W, H - 8], fill=(20, 26, 20))
        d.rectangle([0, H - 8 - band_h, W, H - 8 - band_h + 4], fill=AMBER)
        d.text((W // 2, H - 8 - band_h // 2), "\u23F8  Question coming up", font=F_SMALL,
               fill=AMBER, anchor="mm")

    return im


def render_scene_frames(scene, scene_no, total_scenes, fps):
    n = max(1, int(round(scene["duration"] * fps)))
    frames = []
    flash_start = n - int(fps * 0.9) if scene.get("checkpoint") else None
    for i in range(n):
        progress = i / max(n - 1, 1)
        flash = flash_start is not None and i >= flash_start
        if scene["kind"] == "title":
            frames.append(frame_title(progress, scene))
        elif scene["kind"] == "end":
            frames.append(frame_end(progress, scene))
        else:
            frames.append(frame_content(progress, scene, scene_no, total_scenes, flash))
    return frames


def encode(frames_dir, out_mp4, out_webm, out_jpg, fps):
    common = ["-y", "-framerate", str(fps), "-i", str(frames_dir / "f%05d.png")]
    subprocess.run(
        ["ffmpeg", *common, "-c:v", "libx264", "-pix_fmt", "yuv420p",
         "-preset", "veryfast", "-crf", "23", str(out_mp4)],
        check=True, capture_output=True,
    )
    subprocess.run(
        ["ffmpeg", *common, "-c:v", "libvpx-vp9", "-b:v", "0", "-crf", "34",
         "-pix_fmt", "yuv420p", str(out_webm)],
        check=True, capture_output=True,
    )
    frames = sorted(frames_dir.glob("f*.png"))
    poster_idx = min(int(len(frames) * 0.08), len(frames) - 1)
    Image.open(frames[poster_idx]).convert("RGB").save(out_jpg, quality=88)


def build_lesson(lesson, fps, tmp_root):
    slug = lesson["slug"]
    print(f"-- {slug}")
    scenes = lesson["scenes"]
    content_scenes = [s for s in scenes if s["kind"] == "content"]
    frames_dir = tmp_root / slug
    frames_dir.mkdir(parents=True, exist_ok=True)
    idx = 0
    content_no = 0
    for scene in scenes:
        if scene["kind"] == "content":
            content_no += 1
        frames = render_scene_frames(scene, content_no, len(content_scenes), fps)
        for fr in frames:
            fr.save(frames_dir / f"f{idx:05d}.png")
            idx += 1
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    encode(
        frames_dir,
        OUT_DIR / f"{slug}.mp4",
        OUT_DIR / f"{slug}.webm",
        OUT_DIR / f"{slug}.jpg",
        fps,
    )
    print(f"   {idx} frames -> {slug}.mp4 / .webm / .jpg")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--slug", help="Only render this lesson slug")
    ap.add_argument("--fps", type=int, default=18)
    ap.add_argument("--quick", action="store_true", help="Lower fps draft render")
    args = ap.parse_args()
    fps = 10 if args.quick else args.fps

    lessons = _VIDEO_LESSONS_SOURCE
    if args.slug:
        lessons = [l for l in lessons if l["slug"] == args.slug]
        if not lessons:
            print(f"No lesson with slug {args.slug!r}")
            sys.exit(1)

    tmp_root = Path("/tmp/lesson_frames")
    if tmp_root.exists():
        shutil.rmtree(tmp_root)
    tmp_root.mkdir(parents=True)

    for lesson in lessons:
        build_lesson(lesson, fps, tmp_root)

    shutil.rmtree(tmp_root, ignore_errors=True)
    print("Done.")


if __name__ == "__main__":
    main()
