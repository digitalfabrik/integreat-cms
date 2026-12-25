from __future__ import annotations

from importlib import import_module
from io import BytesIO
from typing import TYPE_CHECKING

import pytest
from django.apps import apps
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from PIL import Image

from integreat_cms.cms.forms import ReplaceMediaFileForm, UploadMediaFileForm
from integreat_cms.cms.models import MediaFile, Region

if TYPE_CHECKING:
    from collections.abc import Callable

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
    assert form.instance.is_sanitized is True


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
    assert form.instance.is_sanitized is False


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
    assert form.instance.is_sanitized is True


def png_file() -> SimpleUploadedFile:
    """
    :return: An uploaded PNG file
    """
    buffer = BytesIO()
    Image.new("RGB", (10, 10)).save(buffer, format="PNG")
    return SimpleUploadedFile("image.png", buffer.getvalue(), content_type="image/png")


def pdf_file() -> SimpleUploadedFile:
    """
    :return: An uploaded PDF file
    """
    return SimpleUploadedFile(
        "document.pdf", b"%PDF-1.4\n%%EOF\n", content_type="application/pdf"
    )


@pytest.mark.django_db
@pytest.mark.parametrize("create_file", [png_file, pdf_file])
def test_forms_mark_other_files_as_sanitized(
    load_test_data: None,
    create_file: Callable[[], SimpleUploadedFile],
) -> None:
    """
    Test whether files which are not SVG are always marked as sanitized when they are uploaded or replaced
    """
    region = Region.objects.get(slug="augsburg")
    upload_form = UploadMediaFileForm(data={}, files={"file": create_file()})
    upload_form.instance.region = region
    assert upload_form.is_valid(), upload_form.errors
    assert upload_form.instance.is_sanitized is True

    media_file = MediaFile(
        file="regions/1/original",
        name="original",
        type=upload_form.cleaned_data["type"],
        region=region,
    )
    replace_form = ReplaceMediaFileForm(
        data={}, files={"file": create_file()}, instance=media_file
    )
    assert replace_form.is_valid(), replace_form.errors
    assert replace_form.instance.is_sanitized is True


@pytest.mark.django_db
def test_migration_marks_other_files_as_sanitized(load_test_data: None) -> None:
    """
    Test whether the migration marks existing files as sanitized unless they are SVG files
    """
    media_files = {
        file_type: MediaFile.objects.create(
            file=file_type,
            name=file_type,
            type=file_type,
            file_size=1,
            last_modified=timezone.now(),
        )
        for file_type in ("image/svg+xml", "image/png", "application/pdf")
    }
    migration = import_module(
        "integreat_cms.cms.migrations.0169_mediafile_is_sanitized"
    )
    migration.mark_other_files_as_sanitized(apps, None)
    for media_file in media_files.values():
        media_file.refresh_from_db()
    assert media_files["image/svg+xml"].is_sanitized is None
    assert media_files["image/png"].is_sanitized is True
    assert media_files["application/pdf"].is_sanitized is True
