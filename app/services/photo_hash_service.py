"""Pre- and Post-Rental Photo Hashing Pipeline for Condition Check (#11)."""
from __future__ import annotations

import hashlib
import io
from typing import Optional

from PIL import Image


def compute_photo_hashes(image_bytes: bytes) -> dict[str, str]:
    """Compute cryptographic SHA-256 and 64-bit perceptual difference hash (dHash)."""
    sha256_hex = hashlib.sha256(image_bytes).hexdigest()
    try:
        img = Image.open(io.BytesIO(image_bytes)).convert("L").resize((9, 8), Image.Resampling.LANCZOS)
        pixels = list(img.get_flattened_data()) if hasattr(img, "get_flattened_data") else list(img.getdata())
        bits = []
        for row in range(8):
            row_start = row * 9
            for col in range(8):
                bits.append("1" if pixels[row_start + col] > pixels[row_start + col + 1] else "0")
        phash_int = int("".join(bits), 2)
        phash_hex = f"{phash_int:016x}"
    except Exception:
        # Fallback for non-image payloads (e.g., text/mock uploads): derive deterministic 64-bit hash
        phash_hex = sha256_hex[:16]
    return {"sha256_hash": sha256_hex, "perceptual_hash": phash_hex}


def compare_perceptual_hashes(pre_hash: Optional[str], post_hash: Optional[str]) -> tuple[Optional[int], Optional[float]]:
    """Return (Hamming distance 0..64, similarity score 0..100%)."""
    if not pre_hash or not post_hash:
        return None, None
    try:
        xor_val = int(pre_hash, 16) ^ int(post_hash, 16)
        distance = xor_val.bit_count()
        similarity = round(max(0.0, (1.0 - distance / 64.0) * 100.0), 2)
        return distance, similarity
    except ValueError:
        return None, None
