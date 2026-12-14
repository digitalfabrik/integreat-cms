from __future__ import annotations

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from integreat_cms.cms.utils.media_utils import sanitize_svg

MALICIOUS_SVG = b"""<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)">
  <script>alert(document.cookie)</script>
  <a href="javascript:alert(2)"><rect width="10" height="10" fill="red"/></a>
  <a href="https://evil.example/phishing"><circle r="5"/></a>
  <image href="https://tracker.example/pixel.png"/>
  <image href="data:image/png;base64,iVBORw0KGgo="/>
  <image href="data:text/html;base64,PHNjcmlwdD5hbGVydCgzKTwvc2NyaXB0Pg=="/>
  <foreignObject><iframe xmlns="http://www.w3.org/1999/xhtml" src="https://evil.example"/></foreignObject>
</svg>
"""

#: Content of :data:`MALICIOUS_SVG` which must be removed
HARMFUL_CONTENT = (
    b"<script",
    b"alert",
    b"onload",
    b"javascript:",
    b"evil.example",
    b"tracker.example",
    b"data:text/html",
    b"foreignObject",
    b"iframe",
)
#: Content of :data:`MALICIOUS_SVG` which must be kept, including embedded raster images
HARMLESS_CONTENT = (
    b'<rect fill="red" height="10" width="10"/>',
    b"data:image/png;base64,iVBORw0KGgo=",
)


@pytest.mark.unit
def test_sanitize_svg_removes_harmful_content() -> None:
    """
    Test whether :func:`~integreat_cms.cms.utils.media_utils.sanitize_svg` removes scripts,
    event handlers and references to other domains, but keeps the harmless content
    """
    sanitized_file = sanitize_svg(
        SimpleUploadedFile("evil.svg", MALICIOUS_SVG, content_type="image/svg+xml"),
    )
    assert sanitized_file is not None
    assert sanitized_file.name == "evil.svg"
    assert sanitized_file.content_type == "image/svg+xml"
    sanitized_svg = sanitized_file.read()
    assert sanitized_file.size == len(sanitized_svg)

    for harmful in HARMFUL_CONTENT:
        assert harmful not in sanitized_svg
    for harmless in HARMLESS_CONTENT:
        assert harmless in sanitized_svg


@pytest.mark.unit
def test_sanitize_svg_rejects_invalid_svg() -> None:
    """
    Test whether :func:`~integreat_cms.cms.utils.media_utils.sanitize_svg` returns ``None`` for invalid SVG files
    """
    assert (
        sanitize_svg(
            SimpleUploadedFile("broken.svg", b"<svg", content_type="image/svg+xml"),
        )
        is None
    )
