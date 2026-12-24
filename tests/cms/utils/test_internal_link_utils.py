from __future__ import annotations

import pytest
from lxml.html import fragment_fromstring

from integreat_cms.cms.utils.internal_link_utils import keep_place_infix, update_link

UPDATE_PLACE_LINKS: list[tuple[str, str, str]] = [
    # A language change keeps the infix the link was written with
    (
        "https://integreat.app/augsburg/de/places/test-ort/",
        "en",
        "https://integreat.app/augsburg/en/places/test-location/",
    ),
    (
        "https://integreat.app/augsburg/de/locations/test-ort/",
        "en",
        "https://integreat.app/augsburg/en/locations/test-location/",
    ),
    # Without a language change, a places link is left as it is
    (
        "https://integreat.app/augsburg/de/places/test-ort/",
        "de",
        "https://integreat.app/augsburg/de/places/test-ort/",
    ),
]


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("current_url", "language_slug", "expected_url"),
    UPDATE_PLACE_LINKS,
)
def test_update_link_keeps_place_infix(
    load_test_data: None,
    current_url: str,
    language_slug: str,
    expected_url: str,
) -> None:
    """
    Ensure that updating a place link never swaps ``locations`` for ``places`` or vice versa

    :param load_test_data: The fixture providing the test data (see :meth:`~tests.conftest.load_test_data`)
    :param current_url: The url of the link
    :param language_slug: The language the link is updated to
    :param expected_url: The expected url after the update
    """
    link = fragment_fromstring(f'<a href="{current_url}">{current_url}</a>')
    assert update_link(link, language_slug) == (expected_url, expected_url)


@pytest.mark.parametrize(
    ("current_url", "new_url", "expected_url"),
    [
        (
            "https://integreat.app/augsburg/de/places/test-ort",
            "https://integreat.app/augsburg/en/locations/test-location/",
            "https://integreat.app/augsburg/en/places/test-location/",
        ),
        (
            "https://integreat.app/augsburg/de/locations/test-ort/",
            "https://integreat.app/augsburg/en/places/test-location/",
            "https://integreat.app/augsburg/en/locations/test-location/",
        ),
        # Only place links are touched
        (
            "https://integreat.app/augsburg/de/places/test-ort/",
            "https://integreat.app/augsburg/en/welcome/",
            "https://integreat.app/augsburg/en/welcome/",
        ),
        (
            "http://localhost:8000/s/p/94/",
            "https://integreat.app/augsburg/de/locations/test-ort/",
            "https://integreat.app/augsburg/de/locations/test-ort/",
        ),
    ],
)
def test_keep_place_infix(current_url: str, new_url: str, expected_url: str) -> None:
    """
    Ensure that only the place infix of place links is taken over from the current url

    :param current_url: The url of the existing link
    :param new_url: The url the link would be updated to
    :param expected_url: The expected result
    """
    assert keep_place_infix(current_url, new_url) == expected_url
