from __future__ import annotations

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from integreat_cms.cms.forms import ReplaceMediaFileForm, UploadMediaFileForm
from integreat_cms.cms.models import MediaFile, Region

MALICIOUS_SVG = b"""<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10" onload="alert(1)">
  <script>alert(document.cookie)</script>
  <rect width="10" height="10" fill="red"/>
</svg>
"""

#: Content of :data:`MALICIOUS_SVG` which must be removed
HARMFUL_CONTENT = (b"<script", b"onload", b"alert")
#: Content of :data:`MALICIOUS_SVG` which must be kept
HARMLESS_CONTENT = (b"<rect",)


def malicious_svg_file(name: str = "evil.svg") -> SimpleUploadedFile:
    """
    :param name: The file name
    :return: An uploaded SVG file containing scripts
    """
    return SimpleUploadedFile(name, MALICIOUS_SVG, content_type="image/svg+xml")


def assert_sanitized(svg: bytes) -> None:
    """
    :param svg: The content of the SVG file
    """
    assert svg.lstrip().startswith((b"<?xml", b"<svg"))
    for harmful in HARMFUL_CONTENT:
        assert harmful not in svg
    for harmless in HARMLESS_CONTENT:
        assert harmless in svg


@pytest.mark.django_db
def test_upload_form_sanitizes_svg(load_test_data: None) -> None:
    """
    Test whether uploaded SVG files are sanitized before they are stored
    """
    form = UploadMediaFileForm(data={}, files={"file": malicious_svg_file()})
    form.instance.region = Region.objects.get(slug="augsburg")
    assert form.is_valid(), form.errors
    assert form.cleaned_data["type"] == "image/svg+xml"
    assert form.cleaned_data["thumbnail"]
    file = form.cleaned_data["file"]
    file.seek(0)
    svg = file.read()
    assert_sanitized(svg)
    assert form.cleaned_data["file_size"] == len(svg)


@pytest.mark.django_db
def test_upload_form_rejects_invalid_svg(load_test_data: None) -> None:
    """
    Test whether SVG files which cannot be sanitized are rejected
    """
    form = UploadMediaFileForm(
        data={},
        files={
            "file": SimpleUploadedFile(
                "broken.svg",
                b'<svg xmlns="http://www.w3.org/2000/svg"><rect></svg>',
                content_type="image/svg+xml",
            ),
        },
    )
    form.instance.region = Region.objects.get(slug="augsburg")
    assert not form.is_valid()
    assert "file" in form.errors


@pytest.mark.django_db
def test_replace_form_sanitizes_svg(load_test_data: None) -> None:
    """
    Test whether SVG files are sanitized when replacing an SVG file and are not converted to another format
    """
    media_file = MediaFile(
        file="regions/1/original.svg",
        name="original.svg",
        type="image/svg+xml",
        region=Region.objects.get(slug="augsburg"),
    )
    form = ReplaceMediaFileForm(
        data={},
        files={"file": malicious_svg_file("replaced.svg")},
        instance=media_file,
    )
    assert form.is_valid(), form.errors
    assert form.cleaned_data["thumbnail"]
    file = form.cleaned_data["file"]
    file.seek(0)
    assert_sanitized(file.read())
