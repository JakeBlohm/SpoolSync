from __future__ import annotations

import urllib.parse

import qrcode
from qrcode.constants import ERROR_CORRECT_M


def app_link(url: str, token: str) -> str:
    return "spoolsync://connect?" + urllib.parse.urlencode({"url": url, "token": token})


def qr_matrix(text: str) -> list[list[int]]:
    code = qrcode.QRCode(border=4, error_correction=ERROR_CORRECT_M)
    code.add_data(text)
    code.make(fit=True)
    return [[1 if cell else 0 for cell in row] for row in code.get_matrix()]
