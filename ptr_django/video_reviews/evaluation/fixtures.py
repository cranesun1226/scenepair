"""Owned synthetic media for end-to-end visual QA, no external files or user uploads."""

from PIL import Image, ImageDraw, ImageFont

from video_reviews import media


def silent_overlay(root, *, product=True):
    font = ImageFont.truetype("DejaVuSans.ttf", 36)
    small = ImageFont.truetype("DejaVuSans.ttf", 20)
    for name in ["daily", "product", "claim"]:
        image = Image.new("RGB", (640, 360), "#18222c")
        draw = ImageDraw.Draw(image)
        draw.text(
            (30, 40), "DAILY VLOG" if name == "daily" else "LUMACUP 300ml", font=font, fill="white"
        )
        if name != "daily":
            draw.rectangle((260, 120, 380, 290), fill="#6299b2")
        if name == "claim":
            draw.rectangle((10, 320, 250, 350), fill="white")
            draw.text((15, 322), "99% GUARANTEED", font=small, fill="black")
        image.save(root / f"{name}.png")
    (root / "timeline.txt").write_text(
        "file daily.png\nduration 2\nfile product.png\nduration 1\nfile claim.png\nduration 0.5\n"
        "file product.png\nduration 2.5\nfile daily.png\nduration 2\nfile daily.png\n"
    )
    if not product:
        (root / "timeline.txt").write_text("file daily.png\nduration 8\nfile daily.png\n")
    media.ffmpeg(
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        root / "timeline.txt",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440:duration=8",
        "-vf",
        "fps=20",
        "-t",
        8,
        "-c:v",
        "libx264",
        "-threads",
        "2",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        root / "video.mp4",
    )
