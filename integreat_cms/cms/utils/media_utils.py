"""
Utility functions for the media management. Most of the functions are used to transform media data to other data types.
"""

from __future__ import annotations

import logging
import shutil
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING

import cairosvg
from django.conf import settings
from django.core.files.uploadedfile import InMemoryUploadedFile
from PIL import Image, ImageOps
from py_svg_hush import filter_svg

if TYPE_CHECKING:
    from django.core.files.uploadedfile import UploadedFile

logger = logging.getLogger(__name__)


def generate_thumbnail(
    original_image: InMemoryUploadedFile,
    size: int = settings.MEDIA_THUMBNAIL_SIZE,
    crop: bool = settings.MEDIA_THUMBNAIL_CROP,
) -> InMemoryUploadedFile | None:
    """
    Creates a thumbnail for a given media_file.

    :param original_image: Original image for the thumbnail
    :param size: Desired size of the thumbnail (maximum for height and with), defaults to
                 :attr:`~integreat_cms.core.settings.MEDIA_THUMBNAIL_SIZE`
    :param crop: Whether the thumbnail should be cropped (resulting in a square regardless of the initial aspect ratio),
                 defaults to :attr:`~integreat_cms.core.settings.MEDIA_THUMBNAIL_CROP`
    :return: The created thumbnail in memory
    """
    logger.debug(
        "Generating thumbnail for %r with max size: %spx%s",
        original_image,
        size,
        " (cropped)" if crop else "",
    )
    try:
        if original_image.content_type == "image/svg+xml":
            original_image.seek(0)
            svg_bytes = original_image.read()
            png_bytes = cairosvg.svg2png(
                bytestring=svg_bytes, output_width=size, output_height=size
            )
            image = Image.open(BytesIO(png_bytes))
        else:
            image = Image.open(original_image)

        # Save format, as this information will be lost when resizing the image
        image_format = image.format
        if TYPE_CHECKING:
            assert image_format
        if crop:
            # Get minimum of original size of the image because ImageOps.fit would otherwise increase the image size
            size = min(image.width, image.height, size)
            # Resize and crop the image into a square of at most the specified size.
            image = ImageOps.fit(image, (size, size), method=Image.LANCZOS)  # type: ignore[attr-defined,assignment]
        else:
            # Resize the image so that the longer side is at most the specified size
            image.thumbnail((size, size), resample=Image.LANCZOS)  # type: ignore[attr-defined]
        # Write PIL image to BytesIO buffer
        buffer = BytesIO()
        # Use optimize option to reduce the image size. Higher quality parameter reduces compression
        image.save(buffer, format=image_format, optimize=True, quality=65)
        # Construct InMemoryUploadedFile from buffer
        thumbnail = InMemoryUploadedFile(
            file=buffer,
            field_name="thumbnail",
            name=original_image.name,
            content_type=Image.MIME[image_format],
            size=buffer.tell(),
            charset=None,
        )
        logger.debug("Successfully generated thumbnail %r", thumbnail)
    except OSError:
        logger.exception("Thumbnail generation for %r failed", original_image)
        return None
    else:
        return thumbnail


#: Mime types of data URLs which are kept when sanitizing SVG files (mapping of type to subtypes)
SVG_ALLOWED_DATA_URL_MIME_TYPES: dict[str, list[str]] = {
    "image": ["png", "jpeg", "gif", "webp"],
}


def sanitize_svg(svg_file: UploadedFile) -> InMemoryUploadedFile | None:
    """
    Remove potentially harmful content from an SVG file, see :func:`py_svg_hush.filter_svg`:
    scripts and event handlers, hyperlinks to other domains and references to cross-origin resources.
    Data URLs are only kept for the raster image types in :data:`SVG_ALLOWED_DATA_URL_MIME_TYPES`.

    :param svg_file: The uploaded SVG file
    :return: The sanitized SVG file in memory, or ``None`` if the file is not valid SVG
    """
    svg_file.seek(0)
    try:
        sanitized_svg = filter_svg(
            svg_file.read(),
            keep_data_url_mime_types=SVG_ALLOWED_DATA_URL_MIME_TYPES,
        )
    except ValueError:
        logger.exception("Sanitizing SVG file %r failed", svg_file)
        return None
    sanitized_file = InMemoryUploadedFile(
        file=BytesIO(sanitized_svg),
        field_name="file",
        name=svg_file.name,
        content_type="image/svg+xml",
        size=len(sanitized_svg),
        charset=None,
    )
    logger.debug("Successfully sanitized SVG file %r", sanitized_file)
    return sanitized_file


def get_region_media_directory(region_id: int) -> Path:
    """
    Get the file system directory which contains the media files of a region

    :param region_id: The id of the region
    :return: The path of the region's media directory
    """
    return Path(settings.MEDIA_ROOT) / "regions" / str(region_id)


def delete_region_media_directory(region_id: int) -> bool:
    """
    Delete the file system directory which contains the media files of a region

    :param region_id: The id of the region
    :return: Whether the directory does not exist anymore
    """
    media_directory = get_region_media_directory(region_id)
    if not media_directory.exists():
        logger.debug("Media directory %s does not exist", media_directory)
        return True
    try:
        shutil.rmtree(media_directory)
    except OSError:
        logger.exception("Deleting media directory %s failed", media_directory)
        return False
    logger.info("Deleted media directory %s", media_directory)
    return True
