"""
Utility functions for the media management. Most of the functions are used to transform media data to other data types.
"""

from __future__ import annotations

import contextlib
import logging
import os
import shutil
import tempfile
from collections import Counter
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING

import cairosvg
from django.conf import settings
from django.core.files.uploadedfile import InMemoryUploadedFile
from lxml import etree
from PIL import Image, ImageOps
from py_svg_hush import filter_svg

if TYPE_CHECKING:
    from django.core.files import File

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


def sanitize_svg(svg_file: File) -> InMemoryUploadedFile | None:
    """
    Remove potentially harmful content from an SVG file, see :func:`py_svg_hush.filter_svg`:
    scripts and event handlers, hyperlinks to other domains and references to cross-origin resources.
    Data URLs are only kept for the raster image types in :data:`SVG_ALLOWED_DATA_URL_MIME_TYPES`.

    :param svg_file: The SVG file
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


def get_svg_components(svg: bytes) -> Counter[str]:
    """
    List the elements, attributes and stylesheets of an SVG file, regardless of its formatting and namespace prefixes

    :param svg: The content of the SVG file
    :return: The descriptions of all components and how often they occur
    """
    parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=True)
    components: Counter[str] = Counter()
    try:
        root = etree.fromstring(svg, parser)
    except etree.XMLSyntaxError:
        return components
    if root is None:
        return components
    # Passing "*" skips comments and processing instructions
    for element in root.iter("*"):
        tag = etree.QName(element).localname
        components[f"<{tag}>"] += 1
        for name, value in element.attrib.items():
            components[f"<{tag} {etree.QName(name).localname}={value[:200]!r}>"] += 1
        if tag == "style" and (css := (element.text or "").strip()):
            components[f"<style> with content {css[:200]!r}"] += 1
    return components


def get_removed_svg_components(original: bytes, sanitized: bytes) -> list[str]:
    """
    Describe which parts of an SVG file were removed or changed by :func:`sanitize_svg`.
    This does not only contain harmful content, but e.g. also metadata of graphics editors.

    :param original: The content of the original SVG file
    :param sanitized: The content of the sanitized SVG file
    :return: The descriptions of all components which only exist in the original file
    """
    return list(get_svg_components(original) - get_svg_components(sanitized))


def replace_file_content(path: str, content: bytes) -> None:
    """
    Atomically replace the content of an existing file, so that it can be served at any time.
    The permissions of the file are kept.

    :param path: The path of the file
    :param content: The new content
    :raises OSError: If the file does not exist or cannot be replaced
    """
    file_stat = os.stat(path)
    # The temporary file has to be on the same file system to be able to replace the original file atomically
    file_descriptor, tmp_path = tempfile.mkstemp(
        dir=os.path.dirname(path), prefix=".tmp_", suffix=".svg"
    )
    try:
        with os.fdopen(file_descriptor, "wb") as tmp_file:
            tmp_file.write(content)
            tmp_file.flush()
            os.fsync(tmp_file.fileno())
        # Only privileged users can keep the owner if the file belongs to someone else
        with contextlib.suppress(PermissionError):
            os.chown(tmp_path, file_stat.st_uid, file_stat.st_gid)
        shutil.copymode(path, tmp_path)
        os.replace(tmp_path, path)
    except BaseException:
        os.unlink(tmp_path)
        raise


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
