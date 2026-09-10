import io
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from creative_agent.models import CreativeAsset

from .assets import store_asset
from .storage import read_bytes

CANVAS = (1440, 1800)
THUMBNAIL = (360, 450)
FONT_CANDIDATES = [
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]


class RenderError(Exception):
    pass


def font(size):
    for candidate in FONT_CANDIDATES:
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size=size)
    return ImageFont.load_default(size=size)


def hex_color(value, fallback):
    if isinstance(value, str) and len(value) == 7 and value.startswith("#"):
        try:
            return tuple(int(value[index : index + 2], 16) for index in (1, 3, 5))
        except ValueError:
            pass
    return fallback


def cover(image, size):
    return ImageOps.fit(image.convert("RGB"), size, method=Image.Resampling.LANCZOS)


def fit_lines(draw, text, box_width, font_size, min_size, max_lines):
    for size in range(font_size, min_size - 1, -4):
        current_font = font(size)
        lines = []
        for paragraph in text.splitlines() or [""]:
            line = ""
            for character in paragraph:
                candidate = line + character
                if draw.textlength(candidate, font=current_font) <= box_width:
                    line = candidate
                else:
                    if line:
                        lines.append(line)
                    line = character
            if line:
                lines.append(line)
        if len(lines) <= max_lines:
            return lines, current_font
    raise RenderError("TEXT_OVERFLOW")


def render_card(project, payload, *, run=None, background_asset=None):
    palette = payload.get("visual", {}).get("palette") or ["#17332B", "#F6F4EC"]
    background_color = hex_color(palette[0], (23, 51, 43))
    foreground = hex_color(palette[1], (246, 244, 236))
    if background_asset:
        image = cover(Image.open(io.BytesIO(read_bytes(background_asset.storage_key))), CANVAS)
    else:
        image = Image.new("RGB", CANVAS, background_color)
    draw = ImageDraw.Draw(image, "RGBA")
    draw.rounded_rectangle((56, 80, 1384, 1720), radius=48, fill=(*background_color, 224))
    image_copy = payload["image_copy"]
    headline_lines, headline_font = fit_lines(draw, image_copy["headline"], 1280, 88, 64, 2)
    support_lines, support_font = fit_lines(draw, image_copy["supporting"], 1280, 48, 36, 3)
    draw.multiline_text((80, 160), "\n".join(headline_lines), font=headline_font, fill=foreground, spacing=18)
    draw.multiline_text((80, 1390), "\n".join(support_lines), font=support_font, fill=foreground, spacing=12)
    if badge := image_copy.get("badge"):
        badge_font = font(34)
        badge_width = draw.textlength(badge, font=badge_font)
        draw.rounded_rectangle((80, 110, 130 + badge_width, 166), radius=18, fill=(*foreground, 255))
        draw.text((104, 116), badge, font=badge_font, fill=background_color)
    cta = image_copy["cta_label"]
    draw.rounded_rectangle((80, 1590, 580, 1690), radius=24, fill=(*foreground, 255))
    draw.text((120, 1610), cta, font=font(40), fill=background_color)
    output = io.BytesIO()
    image.save(output, "PNG", optimize=True)
    data = output.getvalue()
    if len(data) > 10 * 1024 * 1024:
        raise RenderError("FILE_TOO_LARGE")
    final_asset = store_asset(
        project,
        data,
        kind=CreativeAsset.Kind.FINAL_CARD,
        run=run,
        usage=CreativeAsset.Usage.CREATIVE_ALLOWED,
        rights_basis=CreativeAsset.RightsBasis.GENERATED,
        width=CANVAS[0],
        height=CANVAS[1],
    )
    thumbnail_image = image.resize(THUMBNAIL, Image.Resampling.LANCZOS)
    thumbnail_output = io.BytesIO()
    thumbnail_image.save(thumbnail_output, "PNG", optimize=True)
    thumbnail = store_asset(
        project,
        thumbnail_output.getvalue(),
        kind=CreativeAsset.Kind.THUMBNAIL,
        run=run,
        usage=CreativeAsset.Usage.CREATIVE_ALLOWED,
        rights_basis=CreativeAsset.RightsBasis.GENERATED,
        parent_asset=final_asset,
        width=THUMBNAIL[0],
        height=THUMBNAIL[1],
    )
    manifest = {
        "template_version": payload.get("visual", {}).get("template", "service_panel_v1"),
        "font_version": "noto-sans-cjk-system",
        "canvas": list(CANVAS),
        "asset_hashes": [background_asset.sha256] if background_asset else [],
        "text": image_copy,
        "thumbnail_asset_id": str(thumbnail.id),
    }
    return final_asset, thumbnail, manifest
