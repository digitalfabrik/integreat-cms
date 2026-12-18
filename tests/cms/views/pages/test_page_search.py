from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from django.contrib.auth import get_user_model
from django.test.client import Client
from django.urls import reverse
from django.utils.html import escape

from integreat_cms.cms.models import Region
from tests.constants import (
    ANONYMOUS,
    AUTHOR,
    EDITOR,
    MANAGEMENT,
    OBSERVER,
    STAFF_ROLES,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from integreat_cms.cms.models import Page, PageTranslation

REGION_SLUG = "augsburg"
LANGUAGE_SLUG = "de"

# Pages in Augsburg test data (German):
# "Willkommen in Augsburg" (page 2)
# "Wissenswertes über Augsburg" (page 4)

AUTHORIZED_ROLES = [*STAFF_ROLES, MANAGEMENT, EDITOR, AUTHOR, OBSERVER]


@pytest.mark.django_db
def test_page_tree_search_filters_results(
    load_test_data: None,
    login_role_user: tuple[Client, str],
) -> None:
    """
    Test that searching the page tree filters by title and only shows matching pages.
    Regression test: after the search form switched from POST to GET, views that still
    read from request.POST returned unfiltered results.
    """
    client, role = login_role_user

    url = reverse(
        "pages",
        kwargs={"region_slug": REGION_SLUG, "language_slug": LANGUAGE_SLUG},
    )
    response = client.get(url, {"search_query": "Willkommen"})

    if role == ANONYMOUS:
        assert response.status_code == 302
        return

    if role not in AUTHORIZED_ROLES:
        assert response.status_code in (302, 403)
        return

    assert response.status_code == 200
    content = response.content.decode("utf-8")
    assert "Willkommen" in content
    assert "Wissenswertes" not in content


@pytest.mark.django_db
@pytest.mark.parametrize("is_link_suggestion", [False, True])
def test_page_search_suggestion_title_is_not_html_escaped(
    load_test_data: None,
    create_page: Callable[..., Page],
    create_page_translation: Callable[..., PageTranslation],
    is_link_suggestion: bool,
) -> None:
    """
    The plain text ``title`` of a page search suggestion must not be HTML-escaped,
    otherwise e.g. quotation marks show up as ``&quot;`` and searching for the
    suggestion yields no results (see #4335).
    The ``html_title`` used by the link dialog must stay escaped.
    """
    region = Region.objects.get(slug=REGION_SLUG)
    title = '"Quoted" & <Tagged> Page\'s Title'
    create_page_translation(
        create_page(region),
        language=region.get_language_or_404(LANGUAGE_SLUG),
        title=title,
    )

    client = Client()
    client.force_login(get_user_model().objects.get(username="root"))
    response = client.post(
        reverse(
            "search_content_ajax",
            kwargs={"region_slug": REGION_SLUG, "language_slug": LANGUAGE_SLUG},
        ),
        data=json.dumps(
            {
                "query_string": "Quoted",
                "object_types": ["page"],
                "archived": False,
                "is_link_suggestion": is_link_suggestion,
            },
        ),
        content_type="application/json",
    )

    assert response.status_code == 200
    suggestions = response.json()["data"]
    assert len(suggestions) == 1
    assert suggestions[0]["title"] == title
    assert suggestions[0]["html_title"] == escape(title)
