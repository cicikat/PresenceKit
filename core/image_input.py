"""Inline user images at the model protocol boundary."""
import base64
import io
import re
import secrets


def enabled(client):
    mode = getattr(client, "image_input", "auto")
    if getattr(client, "api_protocol", "") == "systemone":
        return False
    if mode != "auto":
        return mode == "enabled"
    model = getattr(client, "model", "").lower().split("/")[-1]
    return bool(re.match(
        r"^(?:gpt-4o|gpt-4[.]1|gpt-5|claude-(?:3|sonnet-4|opus-4|haiku-4)|gemini-(?:1[.]5|2|3)|qwen[23](?:[.]5)?-vl)(?:[-.]|$)",
        model,
    ))


def parts(content, protocol):
    result = []
    for block in content:
        if block["type"] == "text":
            result.append({"text": block["text"]} if protocol == "gemini" else
                          {"type": "input_text" if protocol == "responses" else "text", "text": block["text"]})
            continue
        if block["type"] != "image_url":
            raise ValueError("Unsupported user content block")
        url = block["image_url"]["url"]
        header, _, data = url.partition(",")
        if not data or not re.fullmatch(r"data:image/(jpeg|png|webp|gif);base64", header):
            raise ValueError("Expected an inline image")
        mime = header[5:-7]
        if protocol == "responses":
            result.append({"type": "input_image", "image_url": url})
        elif protocol == "gemini":
            result.append({"inlineData": {"mimeType": mime, "data": data}})
        else:
            result.append({"type": "image", "source": {"type": "base64", "media_type": mime, "data": data}})
    return result


def probe():
    from PIL import Image, ImageDraw

    code = str(100000 + secrets.randbelow(900000))
    image = Image.new("RGB", (220, 54), "white")
    ImageDraw.Draw(image).text((8, 4), code, fill="black", font_size=38)
    buf = io.BytesIO()
    image.save(buf, "PNG")
    url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    return code, [{"role": "user", "content": [
        {"type": "text", "text": "Return only the digits in the image."},
        {"type": "image_url", "image_url": {"url": url}},
    ]}]
