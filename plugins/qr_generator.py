"""
Cyber QR & Barcode Generator Plugin for SHAVIS.
Encodes URLs, text, Wi-Fi credentials, or clipboard data into high-contrast QR images.
"""

import os
import sys
import subprocess
from pathlib import Path

PLUGIN = {
    "name": "qr_generator",
    "description": (
        "Generates a QR code image from text, URL, Wi-Fi password, or clipboard content. "
        "Trigger when user asks to 'generate qr code', 'make qr code for this link', "
        "'create wifi qr code', or 'qr code for clipboard'."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "content": {
                "type": "STRING",
                "description": "The text, URL, or data to encode into the QR code",
            },
            "filename": {
                "type": "STRING",
                "description": "Optional output image filename (default: 'shavis_qr.png')",
            }
        },
        "required": ["content"],
    },
}

def _generate_qr(data: str, out_path: Path) -> bool:
    # Try using qrcode library
    try:
        import qrcode
        qr = qrcode.QRCode(
            version=1,
            box_size=10,
            border=3,
        )
        qr.add_data(data)
        qr.make(fit=True)
        img = qr.make_image(fill_color="black", back_color="white")
        img.save(str(out_path))
        return True
    except ImportError:
        pass

    # Fallback to public QR generator API (works 100% with no pip packages)
    try:
        import urllib.parse
        import urllib.request
        encoded = urllib.parse.quote(data)
        api_url = f"https://api.qrserver.com/v1/create-qr-code/?size=350x350&data={encoded}"
        urllib.request.urlretrieve(api_url, str(out_path))
        return True
    except Exception:
        pass

    return False

def run(parameters: dict, player=None, session_memory=None) -> str:
    content = parameters.get("content", "").strip()
    if not content:
        return "Sir, please provide the text or URL you want to generate a QR code for."

    dest_dir = Path(os.environ.get("USERPROFILE", "")) / "Downloads"
    if not dest_dir.exists():
        dest_dir = Path(__file__).resolve().parent

    fname = parameters.get("filename", "shavis_qr.png").strip()
    if not fname.endswith(".png"):
        fname += ".png"

    out_file = dest_dir / fname

    if player:
        player.write_log(f"QR: Generating matrix barcode for '{content[:40]}...'")

    success = _generate_qr(content, out_file)
    if success:
        # Open image viewer on Windows
        if os.name == 'nt':
            try:
                os.startfile(str(out_file))
            except Exception:
                pass
        msg = f"QR code generated and saved to: {out_file.name}. Displaying preview."
    else:
        msg = "Failed to generate QR code."

    if player:
        player.write_log(f"SHAVIS: {msg}")

    return msg
