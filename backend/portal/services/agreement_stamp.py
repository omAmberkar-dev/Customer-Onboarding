"""Stamps the customer's e-signature into the agreement PDF issued by LAS (read from SAP DMS), and appends a signing certificate page.

Ported from DSA-SSP (backend/app/agreements/pdf_signing.py). LAS issues a finished PDF with an empty reserved area
(`signature_blocks.customer`, PDF points, origin bottom-left, 1-based page). This module

  * draws the signature image and a two-line caption inside that rectangle (every other page object is untouched),
  * appends a "Certificate of Electronic Signing" page (who, how, when, from where, the OTP evidence and the SHA-256 of
    the agreement as issued),
  * puts the signature on the certificate page instead when SAP holds no usable block, so signing never fails on a
    template problem.

Everything happens in memory: the portal keeps no copy (the signed PDF goes to SAP, see api/customer/agreements.py).
"""

from __future__ import annotations

import base64
import binascii
import io
import re
from dataclasses import dataclass
from typing import Any
from xml.sax.saxutils import escape

from PIL import Image
from pypdf import PdfReader, PdfWriter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas as pdf_canvas
from reportlab.platypus import Image as FlowImage
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

MAX_SIGNATURE_BYTES = 600 * 1024
CAPTION_FONT, CAPTION_SIZE = "Helvetica", 6.5
NAVY, GREY, RULE = colors.HexColor("#102a4c"), colors.HexColor("#59728f"), colors.HexColor("#c9d6e6")
SIGNATURE_METHODS = {"draw": "Drawn signature", "type": "Typed signature", "upload": "Uploaded signature image"}
_DATA_URL = re.compile(r"^data:image/(?:png|jpeg|jpg);base64,([A-Za-z0-9+/=\s]+)$")


@dataclass(frozen=True)
class SignatureBlock:
    page: int
    x: float
    y: float
    width: float
    height: float


def parse_signature_blocks(raw: Any) -> dict[str, dict[str, float]] | None:
    """The valid `customer` rectangle of Central's signature_blocks, or None. Never raises: a bad block
    must not stop the agreement from arriving, it only costs the signature its reserved spot."""
    if not isinstance(raw, dict):
        return None
    kept: dict[str, dict[str, float]] = {}
    for party in ("customer",):
        block = raw.get(party)
        if not isinstance(block, dict):
            continue
        values = [block.get(key) for key in ("page", "x", "y", "width", "height")]
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in values):
            continue
        page, x, y, width, height = values
        if int(page) != page or page < 1 or x < 0 or y < 0 or width <= 0 or height <= 0:
            continue
        kept[party] = {"page": int(page), "x": float(x), "y": float(y), "width": float(width), "height": float(height)}
    return kept or None


def block_from(data: Any) -> SignatureBlock | None:
    parsed = parse_signature_blocks({"customer": data}) if isinstance(data, dict) else None
    return SignatureBlock(**parsed["customer"]) if parsed else None


def usable_block(block: SignatureBlock, page_width: float, page_height: float) -> SignatureBlock | None:
    """The rectangle to stamp on a page of this size, or None to fall back to the certificate page.

    A block that does not sit inside the page (template drift, a different page size) is refused.
    """
    if block.x + block.width > page_width or block.y + block.height > page_height:
        return None
    return block


def decode_signature(value: Any) -> bytes:
    """A PNG/JPEG data URL as a clean transparent PNG. ValueError carries a message fit for the signer."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Add your signature")
    match = _DATA_URL.match(value.strip())
    if not match:
        raise ValueError("The signature must be a PNG or JPEG image")
    try:
        raw = base64.b64decode(re.sub(r"\s+", "", match.group(1)), validate=True)
    except (binascii.Error, ValueError) as err:
        raise ValueError("The signature is not a valid image") from err
    return normalise_signature(raw)


def normalise_signature(data: bytes) -> bytes:
    """A signature image as a transparent PNG cropped to the ink and no larger than 600 x 200."""
    if not data or len(data) > MAX_SIGNATURE_BYTES:
        raise ValueError("The signature image is missing or too large")
    try:
        image = Image.open(io.BytesIO(data))
        image.load()
    except Exception as err:  # Pillow raises several types for bad files
        raise ValueError("The signature is not a valid image") from err
    image = image.convert("RGBA")
    pixels = image.load()
    width, height = image.size
    # A photo or JPEG of a signature has a white background: make near-white transparent so only the ink remains.
    transparent = any(pixels[x, y][3] < 250 for x in range(0, width, max(1, width // 40)) for y in range(0, height, max(1, height // 40)))
    if not transparent:
        for x in range(width):
            for y in range(height):
                r, g, b, _a = pixels[x, y]
                if r > 235 and g > 235 and b > 235:
                    pixels[x, y] = (r, g, b, 0)
    bbox = image.getchannel("A").point(lambda value: 255 if value > 20 else 0).getbbox()
    if bbox is None:
        raise ValueError("The signature is empty")
    image = image.crop(bbox)
    image.thumbnail((600, 200))
    out = io.BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


@dataclass(frozen=True)
class Certificate:
    """What the certificate page records. Every value is computed by the server, none comes from the browser."""

    reference: str
    version: int
    organisation: str
    signer_name: str
    signer_designation: str
    method: str
    signed_at_text: str
    ip: str
    user_agent: str
    otp_text: str
    confirmed_text: str
    issued_sha256: str


@dataclass(frozen=True)
class SignedPdf:
    content: bytes
    block_applied: bool


class AgreementPdfSigner:
    def sign(self, issued_pdf: bytes, *, block: SignatureBlock | None, signature_png: bytes,
             caption: tuple[str, str], certificate: Certificate | None) -> SignedPdf:
        """Signed PDF bytes. `certificate=None` is the preview: stamped, no certificate page."""
        reader = PdfReader(io.BytesIO(issued_pdf))
        if reader.is_encrypted:
            raise ValueError("The agreement PDF is encrypted")
        writer = PdfWriter(clone_from=reader)
        applied = self._stamp(writer, block, signature_png, caption)
        if certificate is not None:
            cert_pdf = self._certificate_page(certificate, None if applied else signature_png, applied_page=block.page if applied and block else None)
            for page in PdfReader(io.BytesIO(cert_pdf)).pages:
                writer.add_page(page)
        out = io.BytesIO()
        writer.write(out)
        return SignedPdf(out.getvalue(), applied)

    def _stamp(self, writer: PdfWriter, block: SignatureBlock | None, png: bytes, caption: tuple[str, str]) -> bool:
        if block is None or block.page > len(writer.pages):
            return False
        page = writer.pages[block.page - 1]
        if int(page.get("/Rotate", 0) or 0) % 360:
            return False  # a rotated page has a rotated coordinate space; fall back rather than misplace the signature
        box = page.mediabox
        left, bottom = float(box.left), float(box.bottom)
        width, height = float(box.width), float(box.height)
        fitted = usable_block(block, width, height)
        if fitted is None:
            return False
        buffer = io.BytesIO()
        overlay = pdf_canvas.Canvas(buffer, pagesize=(left + width, bottom + height))
        strip = min(18.0, fitted.height * 0.3)
        x, y = left + fitted.x, bottom + fitted.y
        image = ImageReader(io.BytesIO(png))
        iw, ih = image.getSize()
        scale = min(fitted.width / iw, (fitted.height - strip) / ih)
        overlay.drawImage(image, x, y + strip, width=iw * scale, height=ih * scale, mask="auto")
        overlay.setFont(CAPTION_FONT, CAPTION_SIZE)
        overlay.setFillColor(NAVY)
        line_gap = CAPTION_SIZE + 1.5
        overlay.drawString(x, y + strip - line_gap, caption[0][:90])
        overlay.drawString(x, y + strip - 2 * line_gap, caption[1][:90])
        overlay.save()
        page.merge_page(PdfReader(io.BytesIO(buffer.getvalue())).pages[0])
        return True

    def _certificate_page(self, cert: Certificate, fallback_signature: bytes | None, applied_page: int | None) -> bytes:
        base = ParagraphStyle("base", fontName="Helvetica", fontSize=9.2, leading=12.4, textColor=NAVY)
        title = ParagraphStyle("title", parent=base, fontName="Helvetica-Bold", fontSize=16, leading=20, spaceAfter=3)
        sub = ParagraphStyle("sub", parent=base, fontSize=9, textColor=GREY, spaceAfter=10)
        rows = [
            ("Agreement", f"{cert.reference} (version {cert.version})"),
            ("Signed on behalf of", cert.organisation),
            ("Signed by", cert.signer_name),
            ("Designation", cert.signer_designation),
            ("Signature method", SIGNATURE_METHODS.get(cert.method, cert.method)),
            ("Signed at", cert.signed_at_text),
            ("IP address", cert.ip or "Not recorded"),
            ("Device", cert.user_agent or "Not recorded"),
            ("Mobile verified", cert.otp_text),
            ("Details confirmed", cert.confirmed_text),
            ("Signature placed", f"On page {applied_page} of the agreement" if applied_page else "On this page (no signature area on the agreement)"),
            ("Fingerprint of the agreement as issued (SHA-256)", cert.issued_sha256),
        ]
        table = Table([[Paragraph(f"<b>{escape(label)}</b>", base), Paragraph(escape(str(value)), base)] for label, value in rows],
                      colWidths=[52 * mm, 118 * mm])
        table.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, -1), 0.4, RULE),
            ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f4f8fc")),
            ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        story: list[Any] = [Paragraph("Certificate of Electronic Signing", title),
                            Paragraph("This page records how the agreement before it was signed electronically.", sub), table]
        if fallback_signature:
            reader = ImageReader(io.BytesIO(fallback_signature))
            iw, ih = reader.getSize()
            scale = min(62 * mm / iw, 22 * mm / ih)
            story += [Spacer(1, 14), Paragraph("<b>Signature</b>", base), Spacer(1, 4),
                      FlowImage(io.BytesIO(fallback_signature), width=iw * scale, height=ih * scale, hAlign="LEFT")]
        story += [Spacer(1, 10), Paragraph(
            "The fingerprint is computed from the exact agreement that was issued to the signer. Any change to the "
            "document changes the fingerprint, so a copy can be checked against it.", ParagraphStyle("small", parent=base, fontSize=8.4, textColor=GREY))]
        buffer = io.BytesIO()
        SimpleDocTemplate(buffer, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=18 * mm, bottomMargin=18 * mm,
                          title="Certificate of Electronic Signing").build(story)
        return buffer.getvalue()
