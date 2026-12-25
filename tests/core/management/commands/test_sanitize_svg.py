from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest
from django.utils import timezone

from integreat_cms.cms.models import MediaFile, Region
from integreat_cms.cms.utils.media_utils import sanitize_svg

from ..utils import get_command_output

if TYPE_CHECKING:
    from collections.abc import Callable

    from pytest_django.fixtures import Settings

MALICIOUS_SVG = b"""<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10" onload="alert(1)">
  <script>alert(document.cookie)</script>
  <a href="https://evil.example/"><rect width="10" height="10" fill="red"/></a>
</svg>
"""
#: Content of :data:`MALICIOUS_SVG` which must be removed
HARMFUL_CONTENT = (b"<script", b"onload", b"alert", b"evil.example")
#: Content of :data:`MALICIOUS_SVG` which must be kept
HARMLESS_CONTENT = b"<rect"
INVALID_SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><rect></svg>'

#: The function which is patched to simulate events while a file is being processed
SANITIZE_FUNCTION = "integreat_cms.core.management.commands.sanitize_svg.sanitize_svg"


@pytest.fixture(name="create_media_file")
def fixture_create_media_file(
    load_test_data: None,
    settings: Settings,
    tmp_path: Path,
) -> Callable[..., MediaFile]:
    """
    Provide a function to create media files in a temporary media directory, bypassing the sanitization of the forms

    :param load_test_data: The fixture providing the test data
    :param settings: The Django settings
    :param tmp_path: A temporary directory
    :return: The function to create media files
    """
    settings.MEDIA_ROOT = str(tmp_path)
    # Make sure that only the files of the tests are processed
    MediaFile.objects.filter(type="image/svg+xml").delete()

    def create_media_file(
        name: str,
        content: bytes | None = MALICIOUS_SVG,
        file_type: str = "image/svg+xml",
        is_sanitized: bool | None = None,
    ) -> MediaFile:
        if content is not None:
            (tmp_path / name).write_bytes(content)
        return MediaFile.objects.create(
            file=name,
            name=name,
            type=file_type,
            file_size=len(content or b""),
            last_modified=timezone.now(),
            region=Region.objects.get(slug="augsburg"),
            is_sanitized=is_sanitized,
        )

    return create_media_file


def read(media_file: MediaFile) -> bytes:
    """
    :param media_file: The media file
    :return: The current content of the physical file
    """
    return Path(media_file.file.path).read_bytes()


@pytest.mark.django_db
def test_sanitize_svg(create_media_file: Callable[..., MediaFile]) -> None:
    """
    Ensure that harmful content is removed and logged, and that the result is stored
    """
    media_file = create_media_file("evil.svg")
    os.chmod(media_file.file.path, 0o644)
    last_modified = media_file.last_modified

    out, err = get_command_output("sanitize_svg")

    svg = read(media_file)
    for harmful in HARMFUL_CONTENT:
        assert harmful not in svg
    assert HARMLESS_CONTENT in svg
    media_file.refresh_from_db()
    assert media_file.is_sanitized is True
    assert media_file.file_size == len(svg)
    assert media_file.last_modified == last_modified
    assert os.stat(media_file.file.path).st_mode & 0o777 == 0o644
    assert os.listdir(Path(media_file.file.path).parent) == ["evil.svg"], (
        "No temporary files should be left behind"
    )
    output = out + err
    for finding in ("<script>", "<svg onload=", "<a href='https://evil.example/'>"):
        assert finding in output
    assert "<rect" not in output
    assert "Successfully sanitized 1 SVG file(s)." in output


@pytest.mark.django_db
def test_sanitize_svg_failures(create_media_file: Callable[..., MediaFile]) -> None:
    """
    Ensure that files which cannot be sanitized are marked and don't prevent other files from being processed
    """
    invalid = create_media_file("a_invalid.svg", INVALID_SVG, is_sanitized=True)
    missing = create_media_file("b_missing.svg", None)
    valid = create_media_file("c_valid.svg")

    out, err = get_command_output("sanitize_svg")

    for media_file in (invalid, missing, valid):
        media_file.refresh_from_db()
    assert invalid.is_sanitized is False
    assert read(invalid) == INVALID_SVG
    assert missing.is_sanitized is False
    assert valid.is_sanitized is True
    assert "2 SVG file(s) could not be sanitized" in err
    assert "Successfully sanitized 1 SVG file(s)." in out


@pytest.mark.django_db
def test_sanitize_svg_ignores_other_types(
    create_media_file: Callable[..., MediaFile],
) -> None:
    """
    Ensure that other media files are not touched
    """
    content = b"png"
    media_file = create_media_file("image.png", content, file_type="image/png")
    get_command_output("sanitize_svg")
    media_file.refresh_from_db()
    assert media_file.is_sanitized is None
    assert read(media_file) == content


@pytest.mark.django_db
@pytest.mark.parametrize("only_unsanitized", [False, True])
def test_sanitize_svg_only_unsanitized(
    create_media_file: Callable[..., MediaFile],
    only_unsanitized: bool,
) -> None:
    """
    Ensure that successfully sanitized files are only skipped if the flag is given
    """
    sanitized = create_media_file("sanitized.svg", is_sanitized=True)
    failed = create_media_file("failed.svg", is_sanitized=False)
    unprocessed = create_media_file("unprocessed.svg", is_sanitized=None)

    get_command_output("sanitize_svg", *["--only-unsanitized"] * only_unsanitized)

    assert (read(sanitized) == MALICIOUS_SVG) is only_unsanitized
    for media_file in (failed, unprocessed):
        assert HARMFUL_CONTENT[0] not in read(media_file)
    for media_file in (sanitized, failed, unprocessed):
        media_file.refresh_from_db()
        assert media_file.is_sanitized is True


@pytest.mark.django_db
def test_sanitize_svg_continue_after_interruption(
    create_media_file: Callable[..., MediaFile],
) -> None:
    """
    Ensure that an interrupted run can be continued, even if the files were sanitized by a previous run
    """
    media_files = [create_media_file(f"{i}.svg", is_sanitized=True) for i in range(2)]
    with (
        patch(SANITIZE_FUNCTION, side_effect=KeyboardInterrupt),
        pytest.raises(KeyboardInterrupt),
    ):
        get_command_output("sanitize_svg")
    get_command_output("sanitize_svg", "--only-unsanitized")
    for media_file in media_files:
        assert HARMFUL_CONTENT[0] not in read(media_file)


@pytest.mark.django_db
def test_sanitize_svg_does_not_rewrite_unchanged_files(
    create_media_file: Callable[..., MediaFile],
) -> None:
    """
    Ensure that files are not written again if they are already sanitized
    """
    media_file = create_media_file("evil.svg")
    get_command_output("sanitize_svg")
    inode = os.stat(media_file.file.path).st_ino
    out, _ = get_command_output("sanitize_svg")
    assert os.stat(media_file.file.path).st_ino == inode
    assert "no content was removed" in out


@pytest.mark.django_db
def test_sanitize_svg_write_error(
    create_media_file: Callable[..., MediaFile],
) -> None:
    """
    Ensure that the original file is kept if the sanitized file cannot be written
    """
    media_file = create_media_file("evil.svg")
    with patch(
        "integreat_cms.cms.utils.media_utils.os.replace",
        side_effect=PermissionError("denied"),
    ):
        _, err = get_command_output("sanitize_svg")
    media_file.refresh_from_db()
    assert media_file.is_sanitized is False
    assert "denied" in err
    assert read(media_file) == MALICIOUS_SVG
    assert os.listdir(Path(media_file.file.path).parent) == ["evil.svg"]


@pytest.mark.django_db
def test_sanitize_svg_concurrent_replacement(
    create_media_file: Callable[..., MediaFile],
) -> None:
    """
    Ensure that the result is not stored if the file is replaced by a user while it is being processed
    """
    media_file = create_media_file("old.svg")
    old_path = Path(media_file.file.path)
    new_path = old_path.with_name("new.svg")
    new_content = b"new"

    def replace_and_sanitize(file: object) -> object:
        new_path.write_bytes(new_content)
        MediaFile.objects.filter(pk=media_file.pk).update(
            file="new.svg", file_size=len(new_content)
        )
        return sanitize_svg(file)

    with patch(SANITIZE_FUNCTION, side_effect=replace_and_sanitize):
        out, _ = get_command_output("sanitize_svg")
    media_file.refresh_from_db()
    assert media_file.is_sanitized is None
    assert media_file.file_size == len(new_content)
    assert new_path.read_bytes() == new_content
    assert not old_path.exists()
    assert "replaced or deleted in the meantime" in out
