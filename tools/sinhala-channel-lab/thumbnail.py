"""Generate a documentary cover from a reviewed frame of the exact video."""

import re
import subprocess
from io import BytesIO
from pathlib import Path


def image_details(path):
    from PIL import Image

    with Image.open(path) as image:
        if image.format not in ("JPEG", "PNG") or image.width * 9 != image.height * 16 or image.width < 1280:
            raise ValueError("Use a 16:9 JPEG or PNG thumbnail at least 1280 pixels wide")
        image.verify()
    if path.stat().st_size > 2 * 1024**2:
        raise ValueError("Use a thumbnail no larger than 2 MiB")


def make_cover(video, output, seconds, headline):
    from PIL import Image, ImageDraw, ImageFont, features

    if not isinstance(seconds, float) or not 0 <= seconds < 7200:
        raise ValueError("Use a nonnegative selected frame time in seconds")
    if not isinstance(headline, str) or not re.search(r"[\u0d85-\u0dc6]", headline) or len(headline) > 90:
        raise ValueError("Use a short Sinhala headline")
    if not features.check_feature("raqm"):
        raise RuntimeError("Pillow needs RAQM to render Sinhala correctly")
    font_file = subprocess.check_output(
        ["fc-match", "-f", "%{file}", "Noto Sans Sinhala:style=Bold"], text=True,
    ).strip()
    if "sinhala" not in font_file.casefold() or not Path(font_file).is_file():
        raise RuntimeError("Install Noto Sans Sinhala before generating a cover")
    raw = subprocess.check_output([
        "ffmpeg", "-nostdin", "-v", "error", "-ss", str(seconds), "-i", str(video),
        "-frames:v", "1", "-vf", "scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720",
        "-f", "image2pipe", "-vcodec", "png", "-threads", "1", "-",
    ])
    if not raw:
        raise ValueError("The selected thumbnail frame is outside the video")
    with Image.open(BytesIO(raw)) as source:
        cover = source.convert("RGBA")
    gradient = Image.new("RGBA", cover.size)
    draw = ImageDraw.Draw(gradient)
    for y in range(720):
        alpha = round(220 * max(0, (y - 245) / 475) ** 1.45)
        draw.line((0, y, 1280, y), fill=(18, 12, 11, alpha))
    cover = Image.alpha_composite(cover, gradient)
    draw = ImageDraw.Draw(cover)
    brand = ImageFont.truetype(font_file, 35, layout_engine=ImageFont.Layout.RAQM)
    for size in range(86, 41, -4):
        font = ImageFont.truetype(font_file, size, layout_engine=ImageFont.Layout.RAQM)
        lines = [""]
        for word in headline.split():
            phrase = (lines[-1] + " " + word).strip()
            if lines[-1] and draw.textlength(phrase, font=font, language="si") > 1130:
                lines.append(word)
            else:
                lines[-1] = phrase
        if len(lines) <= 2 and max(draw.textlength(line, font=font, language="si") for line in lines) <= 1130:
            break
    else:
        raise ValueError("The Sinhala headline is too long for a readable cover")
    draw.text((72, 683 - 44), "සාමා අමර කතා", font=brand, fill="#ffba85", anchor="ls", language="si")
    for i, line in enumerate(reversed(lines)):
        draw.text((72, 570 - i * (size + 15)), line, font=font,
                  fill="#fff7ed", anchor="ls", language="si", stroke_width=1, stroke_fill="#231715")
    with output.open("xb") as stream:
        cover.convert("RGB").save(stream, "JPEG", quality=91, optimize=True)
    image_details(output)
