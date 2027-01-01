from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from integreat_cms.cms.constants import status
from integreat_cms.cms.models import Language, Page, Region
from tests.constants import AUTHOR, MANAGEMENT

if TYPE_CHECKING:
    from collections.abc import Callable

    from django.http import HttpResponse
    from django.test.client import Client

    from integreat_cms.cms.models import PageTranslation


@pytest.fixture
def page_with_pending_changes(
    client: Client,
    load_test_data: None,
    create_page: Callable[..., Page],
    create_page_translation: Callable[..., PageTranslation],
) -> Page:
    """
    Create a page with an up-to-date English translation, whose German version was changed by an author
    """
    page = create_page(region=Region.objects.get(slug="augsburg"))
    for slug in ["de", "en"]:
        create_page_translation(
            page=page,
            language=Language.objects.get(slug=slug),
            content="<p>Accepted</p>",
            version=1,
        )
    assert not is_english_translation_outdated(page)

    submit_page_form(client, AUTHOR, page, "<p>Changed</p>", status.REVIEW)
    assert page.translations.filter(language__slug="de").first().status == status.REVIEW
    return page


def is_english_translation_outdated(page: Page) -> bool:
    """
    Check the translation status with a new object to avoid cached properties
    """
    return Page.objects.get(id=page.id).get_translation("en").is_outdated


def get_url(view_name: str, page: Page) -> str:
    """
    Get the url of a view for the German version of the page
    """
    return reverse(
        view_name,
        kwargs={"region_slug": "augsburg", "language_slug": "de", "page_id": page.id},
    )


def submit_page_form(
    client: Client,
    role: str,
    page: Page,
    content: str,
    desired_status: str,
) -> HttpResponse:
    """
    Submit the page form for the German version of the page
    """
    client.force_login(get_user_model().objects.get(username=role.lower()))
    translation = page.translations.filter(language__slug="de").first()
    response = client.post(
        get_url("edit_page", page),
        data={
            "title": translation.title,
            "slug": translation.slug,
            "content": content,
            "status": desired_status,
            "mirrored_page_region": "",
            "treebeard_ref_node": 1,
            "treebeard_position": "right",
        },
    )
    assert response.status_code == 302
    return response


@pytest.mark.django_db
def test_pending_changes_do_not_outdate_translations(
    page_with_pending_changes: Page,
) -> None:
    """
    Translations stay up-to-date as long as the changes are not accepted
    """
    assert not is_english_translation_outdated(page_with_pending_changes)


@pytest.mark.django_db
def test_rejected_changes_do_not_outdate_translations(
    client: Client,
    page_with_pending_changes: Page,
) -> None:
    """
    Translations stay up-to-date when the changes are rejected
    """
    client.force_login(get_user_model().objects.get(username=MANAGEMENT.lower()))
    client.post(get_url("page_versions", page_with_pending_changes), data={})

    translation = page_with_pending_changes.translations.filter(
        language__slug="de"
    ).first()
    assert translation.version == 3
    assert translation.status == status.PUBLIC
    assert translation.content == "<p>Accepted</p>"
    assert not is_english_translation_outdated(page_with_pending_changes)


@pytest.mark.django_db
def test_changes_accepted_in_version_overview_outdate_translations(
    client: Client,
    page_with_pending_changes: Page,
) -> None:
    """
    Translations become outdated when the changes are accepted in the version overview
    """
    client.force_login(get_user_model().objects.get(username=MANAGEMENT.lower()))
    client.post(
        get_url("page_versions", page_with_pending_changes),
        data={"revision": 2, "status": status.PUBLIC},
    )
    assert is_english_translation_outdated(page_with_pending_changes)


@pytest.mark.django_db
@pytest.mark.parametrize("with_auto_save", [False, True])
def test_changes_accepted_in_page_form_outdate_translations(
    client: Client,
    page_with_pending_changes: Page,
    with_auto_save: bool,
) -> None:
    """
    Translations become outdated when the changes are published in the page form without further edits
    """
    content = (
        page_with_pending_changes.translations.filter(language__slug="de")
        .first()
        .content
    )
    if with_auto_save:
        auto_save = page_with_pending_changes.translations.filter(
            language__slug="de"
        ).first()
        auto_save.pk = None
        auto_save.version += 1
        auto_save.status = status.AUTO_SAVE
        auto_save.minor_edit = True
        auto_save.save()
    submit_page_form(
        client, MANAGEMENT, page_with_pending_changes, content, status.PUBLIC
    )
    assert is_english_translation_outdated(page_with_pending_changes)
