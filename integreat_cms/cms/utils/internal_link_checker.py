from __future__ import annotations

import logging
from typing import TYPE_CHECKING
from urllib.parse import unquote, urlsplit

from django.conf import settings
from django.contrib.staticfiles import finders
from django.core.exceptions import SuspiciousFileOperation
from django.core.files.storage import default_storage
from django.http import Http404
from django.utils import timezone
from django.utils.text import slugify
from django.utils.translation import gettext_lazy as _
from linkcheck.linkcheck_settings import MEDIA_PREFIX

from ..constants import region_status
from ..models import Contact, Region
from .internal_link_utils import PLACE_URL_INFIXES

if TYPE_CHECKING:
    from django.db.models.fields.related import RelatedManager
    from linkcheck.models import Url

    from ..models import Event, Language, Page, Place

logger = logging.getLogger(__name__)


def normalize_place_infix(path: str) -> str:
    """
    Return the path with the place infix normalized to ``locations``, so that links using
    either of :data:`PLACE_URL_INFIXES` compare equal.

    :param path: The url path, for example ``augsburg/de/places/test-ort``
    :return: The normalized path
    """
    parts = path.split("/")
    if len(parts) >= 2 and parts[-2] in PLACE_URL_INFIXES:
        parts[-2] = "locations"
    return "/".join(parts)


def mark_valid(url: Url) -> None:
    """
    :param url: The internal URL to mark as valid
    """
    url.reset_for_check()
    url.status = True
    url.status_code = 200
    url.last_checked = timezone.now()
    url.save()


def mark_invalid(url: Url, error_message: str = "") -> None:
    """
    :param url: The internal URL to mark as invalid
    :param error_message: The reason why this URL is invalid
    """
    url.reset_for_check()
    url.status = False
    url.error_message = error_message
    url.last_checked = timezone.now()
    url.save()


def check_file(url: Url) -> bool:
    """
    Check whether the file referenced by the given media URL exists in the media storage

    :param url: The file URL to check
    :returns: The validity status of the URL
    """
    path = unquote(urlsplit(url.internal_url).path).removeprefix(MEDIA_PREFIX)
    try:
        exists = bool(path) and default_storage.exists(path)
    except SuspiciousFileOperation:
        logger.debug("File path %r is outside of the media storage", path)
        exists = False
    if exists:
        mark_valid(url)
    else:
        logger.debug("File %r does not exist", path)
        mark_invalid(url, _("The file does not exist."))
    return url.status


def check_static_file(url: Url) -> bool:
    """
    Check whether the static file referenced by the given URL exists in the static files storage.
    This includes the icon images which can be inserted into the content via the editor.

    :param url: The URL to the static file
    :returns: The validity status of the URL
    """
    path = unquote(urlsplit(url.internal_url).path).removeprefix(settings.STATIC_URL)
    try:
        exists = bool(path) and bool(finders.find(path))
    except SuspiciousFileOperation:
        logger.debug("Static file path %r is invalid", path)
        exists = False
    if exists:
        mark_valid(url)
    else:
        logger.debug("Static file %r does not exist", path)
        mark_invalid(url, _("The file does not exist."))
    return url.status


def check_imprint(
    url: Url,
    path_components: list[str],
    region: Region,
    language: Language,
) -> bool:
    """
    Check whether the imprint exists in the given region and language

    :param url: The internal URL to check
    :param path_components: The path components
    :param region: The region
    :param language: The language
    :returns: The validity status of the URL
    """
    if (
        len(path_components) == 1
        and region.imprint
        and region.imprint.get_public_translation(language.slug)
    ):
        mark_valid(url)
    else:
        logger.debug(
            "Imprint of %r in %r does not exist or is not public",
            region,
            language,
        )
        mark_invalid(url, _("Imprint does not exist or is not public in this language"))
    return url.status


def check_news_link(
    url: Url,
    path_components: list[str],
    region: Region,
    language: Language,
) -> bool | None:
    """
    Check whether the news exists in the given region

    :param url: The internal URL to check
    :param path_components: The path components
    :param region: The region
    :param language: The language
    :returns: The validity status of the URL
    """
    match path_components:
        case ["news"]:
            mark_invalid(
                url,
                _("News links require a subcategory (either 'local' or 'tu-news')"),
            )
        case ["news", "tu-news"] if region.external_news_enabled:
            logger.debug("Link to tü-news list in %r is valid", region)
            mark_valid(url)
        case ["news", "tu-news", news_id] if region.external_news_enabled:
            logger.debug("Skipping check of tü-news with id %r", news_id)
        case ["news", "tu-news"] | ["news", "tu-news", _]:
            logger.debug("tü-news are disabled in %r", region)
            mark_invalid(url, _("tü-news are disabled in this region."))
        case ["news", "local"]:
            mark_valid(url)
        case ["news", "local", _]:
            logger.debug(
                "Local news links require the format 'local-<id>', got %r",
                path_components,
            )
            mark_invalid(url, _("News URL is invalid."))
        case ["news", news_slug] if news_slug.startswith("local-"):
            news_id = news_slug.removeprefix("local-")
            if region.push_notifications.filter(
                translations__id=news_id,
                sent_date__isnull=False,
                translations__language=language,
            ).exists():
                mark_valid(url)
            else:
                logger.debug(
                    "News with id %r does not exist in %r or was not sent in %r",
                    news_id,
                    language,
                    region,
                )
                mark_invalid(url, _("This news entry does not exist or was not sent."))
        case ["news", subcategory] | ["news", subcategory, _]:
            logger.debug("News subcategory %r does not exist", subcategory)
            mark_invalid(url, _("This news subcategory does not exist."))
        case _:
            logger.debug(
                "News model is not hierarchical, got multiple path components %r",
                path_components,
            )
            mark_invalid(url, _("News URL is invalid."))
    return url.status


def check_translation_link(
    content_object: Event | (Page | Place),
    url: Url,
    language: Language,
) -> bool:
    """
    Check whether the link of the given content object is valid

    :param content_object: The content object
    :param url: The internal URL to check
    :param language: The language
    """
    if content_object.archived:
        logger.debug("%r is archived", content_object)
        mark_invalid(url, _("The link target is archived."))
    elif translation := content_object.get_public_translation(language.slug):
        if normalize_place_infix(
            translation.get_absolute_url().strip("/"),
        ) != normalize_place_infix(unquote(url.internal_url).strip("/")):
            logger.debug(
                "%r has different URL (%r) than the checked URL (%r)",
                translation,
                translation.get_absolute_url(),
                url.internal_url,
            )
            mark_invalid(url, _("The URL is not up-to-date."))
        else:
            mark_valid(url)
    else:
        logger.debug(
            "%r is not public in %r",
            content_object,
            language,
        )
        mark_invalid(url, _("The link target is not public in this language."))
    return url.status


def check_object_link(
    content_type: str,
    manager: RelatedManager,
    path_components: list[str] | str,
    url: Url,
    region: Region,
    language: Language,
) -> bool:
    """
    Check whether the given content objects are valid

    :param content_type: The content type (``Page``, ``Event`` or ``Place``)
    :param manager: The object manager
    :param url: The internal URL to check
    :param path_components: Split up path components including slug of the translation
    :param region: The region
    :param language: The language
    """
    translation_slug = (
        path_components[-1] if content_type == "Page" else path_components
    )
    objects = manager.filter(
        translations__slug=slugify(translation_slug, allow_unicode=True),
        translations__language=language,
    ).distinct()
    if not objects and region.fallback_translations_enabled:
        objects = manager.filter(
            translations__slug=slugify(translation_slug, allow_unicode=True),
            translations__language=region.default_language,
        ).distinct()
    if not objects:
        logger.debug(
            "%s with slug %r does not exist in %r and %r",
            content_type,
            translation_slug,
            region,
            language,
        )
        mark_invalid(
            url,
            _("The link target does not exist in this region and language."),
        )
    elif len(objects) == 1:
        if content_type == "Page":
            ancestors = objects[0].get_cached_ancestors()
            for ancestor in ancestors:
                if not (
                    ancestor.get_public_translation(language.slug)
                    or ancestor.get_public_translation(region.default_language.slug)
                ):
                    logger.debug(
                        "The page ancestor %r of the page %r is not public",
                        ancestor,
                        objects[0],
                    )
                    mark_invalid(url, _("One of the page ancestors is not public"))
                    return url.status
        check_translation_link(objects[0], url, language)
    else:
        logger.warning(
            "%s slug %r is not unique in %r and %r (also returned %r)",
            content_type,
            translation_slug,
            region,
            language,
            objects,
        )
        mark_invalid(
            url,
            _("The link target is not unique in this region and language."),
        )
    return url.status


def check_event_or_place(
    content_type: str,
    manager: RelatedManager,
    url: Url,
    path_components: list[str],
    region: Region,
    language: Language,
) -> bool:
    """
    Check whether the event or place with that URL exists in the given region and language.
    Fallback translations are also checked when they are enabled in the specific region.

    :param content_type: The content type (``Event`` or ``Place``)
    :param manager: The object manager
    :param url: The internal URL to check
    :param path_components: The path components
    :param region: The region
    :param language: The language
    :returns: The validity status of the URL
    """
    match path_components:
        case [_]:
            logger.debug(
                "Link to %s list of %r in %r is valid",
                content_type,
                region,
                language,
            )
            mark_valid(url)
        case [_, slug]:
            check_object_link(
                content_type,
                manager,
                slug,
                url,
                region,
                language,
            )
        case _:
            logger.debug(
                "%s model is not hierarchical, got multiple path components %r",
                content_type,
                path_components,
            )
            mark_invalid(url, _("This link is invalid."))
    return url.status


def check_internal(url: Url) -> bool | None:
    """
    :param url: The internal URL to check
    :returns: The status of the URL
    """
    logger.debug(
        "Checking %r (type: %r, internal: %r)",
        url,
        url.type,
        url.internal_url,
    )

    if url.type == "empty" or url.internal_url == "/":
        logger.debug("Marking empty link as valid")
        mark_valid(url)
        return url.status

    if url.type == "file":
        check_file(url)
    elif url.type != "internal":
        logger.debug("Skipping type %r", url.type)
    elif url.internal_url.startswith(settings.STATIC_URL):
        # URLs of static files (e.g. the icons which can be inserted into the content via the
        # editor) are not content URLs and must not be interpreted as region links
        check_static_file(url)

    if url.type != "internal" or url.internal_url.startswith(settings.STATIC_URL):
        return url.status

    prepared_url = unquote(url.internal_url).strip("/")
    if "/" not in prepared_url:
        prepared_url += "/"
    region_slug, language_and_path = prepared_url.split("/", maxsplit=1)
    region = (
        Region.objects.filter(slug=region_slug)
        .exclude(status=region_status.ARCHIVED)
        .first()
    )
    if not region:
        logger.debug("Region with slug %r does not exist or is not active", region_slug)
        mark_invalid(url, _("This region does not exist or is not active."))
        return url.status

    if not language_and_path:
        logger.debug(
            "Link to category overview of %r in the default language is valid",
            region,
        )
        mark_valid(url)
        return url.status

    if "/" not in language_and_path:
        language_and_path += "/"
    language_slug, path = language_and_path.split("/", maxsplit=1)

    if language_slug == "contact":
        try:
            pk, _details = path.split("/", 1)
            if Contact.objects.filter(pk=pk).exists():
                logger.debug("Link to a contact is valid.")
                mark_valid(url)
                return url.status
        except ValueError:
            pass

    try:
        language = region.get_language_or_404(
            language_slug,
            only_active=True,
            only_visible=True,
        )
    except Http404:
        logger.debug(
            "Language with slug %r does not exist or is not active & visible",
            language_slug,
        )
        mark_invalid(
            url,
            _("This language does not exist or is not active and visible."),
        )
        return url.status

    if not path:
        logger.debug("Link to category overview of %r in %r is valid", region, language)
        mark_valid(url)
        return url.status

    path_components = path.split("/")
    content_type = path_components[0]
    if content_type == settings.IMPRINT_SLUG:
        return check_imprint(url, path_components, region, language)
    if content_type == "events":
        return check_event_or_place(
            "Event",
            region.events,
            url,
            path_components,
            region,
            language,
        )
    if content_type in PLACE_URL_INFIXES:
        return check_event_or_place(
            "Place",
            region.places,
            url,
            path_components,
            region,
            language,
        )
    if content_type == "news":
        return check_news_link(url, path_components, region, language)
    return check_object_link(
        "Page",
        region.pages,
        path_components,
        url,
        region,
        language,
    )
