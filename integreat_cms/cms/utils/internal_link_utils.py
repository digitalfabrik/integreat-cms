"""
This file contains utility functions for recognizing and modifying internal links
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING
from urllib.parse import unquote, urlparse

from django.conf import settings
from django.db.models import Exists, OuterRef

from ..constants import status
from ..models import (
    EventTranslation,
    ImprintPageTranslation,
    PageTranslation,
    PlaceTranslation,
)

if TYPE_CHECKING:
    from lxml.html import Element

    from ..models.abstract_content_translation import AbstractContentTranslation

logger = logging.getLogger(__name__)


def update_link(
    link: Element,
    target_language_slug: str,
) -> tuple[str, Element | str] | None:
    """
    Fixes the internal link, if it is broken.
    This includes:

    - Changing the link language to `target_language_slug`
    - Fixing the link path if any part of it points to an outdated version of a content translation

    Returns a tuple of the translated url and (potentially) modified title.
    For example, with current_link = 'https://integreat.app/augsburg/de/willkommen/' and language_slug = 'en'
    a possible return value could be ('https://integreat.app/augsburg/en/welcome/, 'Welcome').
    Note that the resulting link might refer to a fallback language and not the actual target language.

    :param link: The link to be updated
    :param target_language_slug: The language slug for the target translation
    :returns: a tuple of (url, innerHtml) of the target translation, or None
    """
    if not (current_url := link.get("href")):
        return None

    if not (source_translation := get_public_translation_for_link(current_url)):
        return None

    try:
        target_translation = source_translation.foreign_object.get_public_translation(
            target_language_slug
        )
    except KeyError:
        logger.exception(
            "Could not resolve link translation due to missing language %s.",
            target_language_slug,
        )
        return (
            keep_place_infix(current_url, source_translation.full_url),
            source_translation.link_title,
        )
    if target_translation:
        # Always use the full url, even if the url was previously a short url
        fixed_link = keep_place_infix(current_url, target_translation.full_url)

        # Update the title if it was previously the url, otherwise use the new title
        link_html = None
        if len(link) == 0 and link.text and current_url.strip() == link.text.strip():
            link_html = fixed_link
        elif link.get("data-integreat-auto-update") == "true":
            link_html = target_translation.link_title

        return fixed_link, link_html

    return None


WEBAPP_NETLOC: str = urlparse(settings.WEBAPP_URL).netloc
SHORT_LINKS_NETLOC: str = urlparse(settings.SHORT_LINKS_URL).netloc

#: The infixes a place link can use. The CMS generates place urls with ``locations``, but the
#: web app also understands ``places``. Both are valid, so a link keeps the infix it was written with.
PLACE_URL_INFIXES = ("locations", "places")


def get_place_infix(url: str) -> str | None:
    """
    Return the place infix of a web app url, for example ``places`` for
    ``https://integreat.app/augsburg/de/places/test-ort/``.

    :param url: The url
    :returns: One of :data:`PLACE_URL_INFIXES`, or ``None`` if the url is no place link of the web app
    """
    parsed_url = urlparse(url)
    if parsed_url.netloc != WEBAPP_NETLOC:
        return None
    parts = unquote(parsed_url.path).strip("/").split("/")
    if len(parts) >= 3 and parts[2] in PLACE_URL_INFIXES:
        return parts[2]
    return None


def keep_place_infix(current_url: str, new_url: str) -> str:
    """
    Return ``new_url`` with the place infix of ``current_url``, so that updating a place link
    (e.g. because of a language change) never swaps ``locations`` for ``places`` or vice versa.

    :param current_url: The url of the existing link
    :param new_url: The url the link would be updated to
    :returns: ``new_url``, using the place infix of ``current_url`` if both are place links
    """
    current_infix = get_place_infix(current_url)
    new_infix = get_place_infix(new_url)
    if current_infix is None or new_infix is None or current_infix == new_infix:
        return new_url
    parsed_url = urlparse(new_url)
    path = parsed_url.path
    stripped_path = path.lstrip("/")
    # The infix follows the region and language: [region, language, infix, ...]
    parts = stripped_path.split("/")
    parts[2] = current_infix
    new_path = path[: len(path) - len(stripped_path)] + "/".join(parts)
    return parsed_url._replace(path=new_path).geturl()


def get_public_translation_for_link(url: str) -> AbstractContentTranslation | None:
    """
    This function gets the public content translation object corresponding to the path of an internal url.
    If the url does not refer to any object, this function will return None.
    This function handles webapp links and short urls.
    If the language of the url is the same as `current_language_slug`, this function will return None.

    :param url: The url
    :returns: The latest corresponding content translation
    """
    parsed_url = urlparse(url)
    if parsed_url.netloc == WEBAPP_NETLOC:
        return get_public_translation_for_webapp_link(parsed_url.path)
    if parsed_url.netloc == SHORT_LINKS_NETLOC:
        return get_public_translation_for_short_link(parsed_url.path)
    return None


def get_public_translation_for_webapp_link(
    path: str,
) -> AbstractContentTranslation | None:
    """
    Calculates the content object that corresponds to the webapp url path and returns its latest public translation.

    :param path: The url path, for example given the url 'https://integreat.app/augsburg/de/willkommen/' it would be '/augsburg/de/willkommen/'
    :returns: The latest corresponding content translation
    """
    parts: list[str] = unquote(path).strip("/").split("/")
    if len(parts) < 3:
        # Not a relevant internal url
        return None

    region_slug, language_slug, *path_parts = parts

    return get_public_translation_for_webapp_link_parts(
        region_slug,
        language_slug,
        path_parts,
    )


def get_public_translation_for_webapp_link_parts(
    region_slug: str,
    language_slug: str,
    path_parts: list[str],
) -> AbstractContentTranslation | None:
    """
    Calculates the content translation that corresponds to the given path, region slug and language slug.

    :param region_slug: The slug of the region of the translation
    :param language_slug: The slug of the language of the translation
    :param path_parts: A list of the path parts of the translations url. For example ['events', 'test-event']
    """
    path = path_parts[0]
    object_slug = path_parts[-1]

    object_type, foreign_object = {
        "events": (EventTranslation, "event"),
        "locations": (PlaceTranslation, "place"),
        "places": (PlaceTranslation, "place"),
        "disclaimer": (ImprintPageTranslation, "page"),
    }.get(path, (PageTranslation, "page"))
    filter_args = {
        f"{foreign_object}__region__slug": region_slug,
        "language__slug": language_slug,
        "status": status.PUBLIC,
    }
    if object_type != ImprintPageTranslation:
        filter_args["slug"] = object_slug

    newer_public_version = object_type.objects.filter(
        **{
            foreign_object: OuterRef(foreign_object),
            "language": OuterRef("language"),
            "status": status.PUBLIC,
            "version__gt": OuterRef("version"),
        }
    )

    # old/renamed slugs are intentionally excluded
    instances = (
        object_type.objects.filter(**filter_args)
        .exclude(Exists(newer_public_version))
        .select_related("language", f"{foreign_object}__region")
        .order_by("-version")
    )

    return instances.first()


def get_public_translation_for_short_link(
    path: str,
) -> AbstractContentTranslation | None:
    """
    Calculates the content object that corresponds to the short url path and returns its latest public translation.

    :param path: The url path, for example given the url 'http://localhost:8000/s/p/124/' it would be '/s/p/124/'
    :returns: The latest corresponding content translation
    """
    parts: list[str] = unquote(path).strip("/").split("/")
    if len(parts) != 3 or parts[0] != "s":
        # Not a relevant internal url
        return None

    if parts[1] == "p":
        object_type = PageTranslation
    elif parts[1] == "i":
        object_type = ImprintPageTranslation
    else:
        return None

    try:
        object_id = int(parts[2])
    except ValueError:
        return None

    if not (instance := object_type.objects.get(id=object_id)):
        return None

    return instance.public_version
