"""QR-Code Based Attendance & Entrance Verification Generator (#36)."""
from __future__ import annotations

import base64
import io

import qrcode


def generate_qr_base64(payload: str) -> str:
    """Return a data-URI PNG base64 string for the given QR verification payload."""
    qr = qrcode.QRCode(version=1, box_size=8, border=2)
    qr.add_data(payload)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{b64}"
