from __future__ import annotations

import pytest
from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from linkcheck.models import Link, Url

from integreat_cms.cms.models import Contact, PageTranslation, Place, Region
from integreat_cms.cms.utils.linkcheck_utils import (
    filter_urls,
    get_link_query,
    get_urls_regions,
    replace_links,
)

#: The page translation of the test data which contains a contact card
PAGE_TRANSLATION_WITH_CONTACT_CARD_ID: int = 101

#: The url of the contact card of an existing contact (see test data)
EXISTING_CONTACT_URL: str = (
    "/augsburg/contact/5/?details=address,area_of_responsibility,name"
)

#: The url of a contact card whose contact does not exist (anymore)
NON_EXISTING_CONTACT_URL: str = "/augsburg/contact/99999/?details=name"

#: The url of a contact card which is rendered when the contact cannot be found at all
#: (see :func:`~integreat_cms.cms.utils.content_utils.render_contact_card`)
UNKNOWN_REGION_CONTACT_URL: str = "/None/contact/99999/?details=name"


@pytest.mark.unit
def test_empty_regions_have_no_links() -> None:
    """An empty region queryset returns a chainable, empty link queryset."""
    links = get_link_query(Region.objects.none())

    assert not links.filter(ignore=False).exists()


@pytest.mark.unit
@pytest.mark.parametrize("prefetch_links", [False, True])
@pytest.mark.parametrize("prefilter_urls", [False, True])
def test_empty_regions_have_no_urls(
    prefetch_links: bool,
    prefilter_urls: bool,
) -> None:
    """No URLs are returned for empty regions, including prefiltered URLs."""
    urls = get_urls_regions(
        Region.objects.none(),
        urls=Url.objects.all() if prefilter_urls else None,
        prefetch_links=prefetch_links,
    )

    assert list(urls) == []


def add_broken_contact_link(url: str) -> Url:
    """
    Add a broken link to a contact card to the page translation which already contains a contact card

    :param url: The url of the contact card
    :return: The newly created url object
    """
    url_object, _ = Url.objects.update_or_create(
        url=url,
        defaults={"status": False, "error_message": "Not found"},
    )
    Link.objects.create(
        content_type=ContentType.objects.get_for_model(PageTranslation),
        object_id=PAGE_TRANSLATION_WITH_CONTACT_CARD_ID,
        field="content",
        url=url_object,
        text="Contact",
        ignore=False,
    )
    return url_object


@pytest.mark.django_db
@pytest.mark.parametrize(
    "contact_url",
    [NON_EXISTING_CONTACT_URL, UNKNOWN_REGION_CONTACT_URL],
)
@pytest.mark.parametrize("region_slug", ["augsburg", None])
def test_broken_contact_links_are_excluded(
    load_test_data: None,
    contact_url: str,
    region_slug: str | None,
) -> None:
    """
    Test whether links to contact cards of non-existing contacts are excluded from the link lists,
    just like links to contact cards of existing contacts are.

    :param load_test_data: The fixture providing the test data (see :meth:`~tests.conftest.load_test_data`)
    :param contact_url: The url of the broken contact card link
    :param region_slug: The slug of the region to filter by (``None`` means all regions)
    """
    _, count_before = filter_urls(region_slug=region_slug)

    url_object = add_broken_contact_link(contact_url)

    urls, count_after = filter_urls(region_slug=region_slug)
    assert url_object not in urls
    assert count_after == count_before

    invalid_urls, _ = filter_urls(region_slug=region_slug, url_filter="invalid")
    assert url_object not in invalid_urls


@pytest.mark.django_db
@pytest.mark.parametrize("region_slug", ["augsburg", None])
def test_valid_contact_links_are_excluded(
    load_test_data: None,
    region_slug: str | None,
) -> None:
    """
    Test whether links to contact cards of existing contacts are excluded from the link lists

    :param load_test_data: The fixture providing the test data (see :meth:`~tests.conftest.load_test_data`)
    :param region_slug: The slug of the region to filter by (``None`` means all regions)
    """
    urls, _ = filter_urls(region_slug=region_slug)
    assert EXISTING_CONTACT_URL not in [url.url for url in urls]


@pytest.mark.django_db
@pytest.mark.parametrize("language_slug", ["de", "en"])
def test_place_links_in_contact_cards_are_excluded(
    load_test_data: None,
    language_slug: str,
) -> None:
    """
    Test whether links to the place of a contact are excluded from the link lists in all languages

    :param load_test_data: The fixture providing the test data (see :meth:`~tests.conftest.load_test_data`)
    :param language_slug: The slug of the language in which the place is linked
    """
    place = Place.objects.get(id=4)
    place.place_on_map = True
    place.save()
    Contact.objects.create(place=place, name="Test")
    url_object = add_broken_contact_link(place.get_map_url(language_slug))

    urls, _ = filter_urls(region_slug="augsburg")
    assert url_object not in urls


#: The url which is replaced in :func:`test_replace_links_keeps_last_updated` (see test data)
REPLACE_LINKS_SEARCH_URL: str = "https://integreat.app/augsburg/de/willkommen/"


@pytest.mark.django_db
def test_replace_links_keeps_last_updated(load_test_data: None) -> None:
    """
    Test whether replacing links creates a new version of the affected translations
    without changing their modification date, so outdated content is still marked as outdated.

    :param load_test_data: The fixture providing the test data (see :meth:`~tests.conftest.load_test_data`)
    """
    region = Region.objects.get(slug="augsburg")
    translations = {
        link.content_object
        for link in Link.objects.filter(url__url=REPLACE_LINKS_SEARCH_URL)
        if link.content_object.foreign_object.region == region
    }
    assert translations

    assert replace_links(
        REPLACE_LINKS_SEARCH_URL,
        "https://integreat.app/augsburg/de/replaced/",
        region=region,
    )

    for translation in translations:
        latest_version = translation.all_versions.order_by("-version").first()
        assert latest_version
        assert latest_version.version == translation.version + 1
        assert REPLACE_LINKS_SEARCH_URL not in latest_version.content
        assert latest_version.last_updated == translation.last_updated


def test_media_library_urls_are_files() -> None:
    """
    Media Library URLs should be identified as files.
    """
    media_url = f"{settings.BASE_URL}{settings.MEDIA_URL}regions/1/test-image.png"

    url = Url(url=media_url)

    assert url.type == "file"
