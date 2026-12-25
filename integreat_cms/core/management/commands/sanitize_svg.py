from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

from ....cms.constants import allowed_media
from ....cms.models import MediaFile
from ....cms.utils.media_utils import (
    get_removed_svg_components,
    replace_file_content,
    sanitize_svg,
)
from ..log_command import LogCommand

if TYPE_CHECKING:
    from typing import Any

    from django.core.management.base import CommandParser
    from django.db.models import QuerySet

logger = logging.getLogger(__name__)


def update_media_files(queryset: QuerySet[MediaFile], **fields: Any) -> int:
    r"""
    Update media files without overwriting unrelated fields, and invalidate the cache if it is enabled

    :param queryset: The media files to update
    :param \**fields: The new field values
    :return: The number of updated media files
    """
    # The default ordering joins the nullable region, but cacheops locks the rows with ``FOR UPDATE``, which PostgreSQL
    # does not support for outer joins
    queryset = queryset.order_by()
    if hasattr(queryset, "invalidated_update"):
        return queryset.invalidated_update(**fields)
    return queryset.update(**fields)


def sanitize_media_file(media_file: MediaFile) -> bool | None:
    """
    Sanitize the physical file of an SVG media file and store the result

    :param media_file: The media file
    :return: Whether the sanitization was successful, or ``None`` if the file was replaced or deleted in the meantime
    """
    # Don't touch the database entry if the file is replaced by a user while it is being processed
    queryset = MediaFile.objects.filter(pk=media_file.pk, file=media_file.file.name)
    removed: list[str] = []
    try:
        path = media_file.file.path
        with media_file.file.open("rb") as file:
            original = file.read()
            sanitized_file = sanitize_svg(file)
        if sanitized_file:
            sanitized = sanitized_file.read()
            if sanitized != original:
                removed = get_removed_svg_components(original, sanitized)
                replace_file_content(path, sanitized)
    except (OSError, ValueError) as e:
        logger.error("Could not process the file of %r: %s", media_file, e)  # noqa: TRY400
        sanitized_file = None

    if not sanitized_file:
        if not update_media_files(queryset, is_sanitized=False):
            return None
        logger.error("Could not sanitize %r", media_file)
        return False

    if not update_media_files(queryset, is_sanitized=True, file_size=len(sanitized)):
        # The old file might have been restored after it was deleted
        if not MediaFile.objects.filter(file=media_file.file.name).exists():
            Path(path).unlink(missing_ok=True)
        return None

    if removed:
        logger.warning(
            "Sanitized %r, removed or changed content:\n%s",
            media_file,
            "\n".join(f"- {component}" for component in removed),
        )
    else:
        logger.info("Sanitized %r, no content was removed", media_file)
    return True


class Command(LogCommand):
    """
    Management command to sanitize the SVG files in the media library
    """

    help = (
        "Remove scripts and external references from the SVG files in the media library"
    )

    def add_arguments(self, parser: CommandParser) -> None:
        """
        Define the arguments of this command

        :param parser: The argument parser
        """
        parser.add_argument(
            "--only-unsanitized",
            action="store_true",
            help="Only process SVG files which were not successfully sanitized the last time",
        )

    def handle(self, *args: Any, only_unsanitized: bool, **options: Any) -> None:
        r"""
        Try to run the command

        :param \*args: The supplied arguments
        :param only_unsanitized: Whether successfully sanitized files should be skipped
        :param \**options: The supplied keyword options
        """
        self.set_logging_stream()

        svg_files = MediaFile.objects.filter(type=allowed_media.SVG)
        if not only_unsanitized:
            # Reset the previous result so all SVG files are sent to sanitization
            update_media_files(svg_files, is_sanitized=None)

        num_sanitized = num_failed = 0
        # Exclude the successful ones instead of filtering for False to include files which were never processed
        for media_file in svg_files.exclude(is_sanitized=True).iterator():
            result = sanitize_media_file(media_file)
            if result:
                num_sanitized += 1
            elif result is None:
                logger.info(
                    "Skipped %r, it was replaced or deleted in the meantime", media_file
                )
            else:
                num_failed += 1

        if num_failed:
            logger.error(
                "%d SVG file(s) could not be sanitized and are still served unchanged.",
                num_failed,
            )
        logger.success(  # type: ignore[attr-defined]
            "✔ Successfully sanitized %d SVG file(s).",
            num_sanitized,
        )
