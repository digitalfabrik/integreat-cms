import pytest
from django.test.client import Client
from django.utils import translation
from lxml.html import tostring

from integreat_cms.cms.utils.content_utils import clean_content, render_contact_card
from tests.constants import EDITOR, MANAGEMENT, PRIV_STAFF_ROLES


@pytest.mark.parametrize(
    "login_role_user",
    [*PRIV_STAFF_ROLES, MANAGEMENT, EDITOR],
    indirect=True,
)
@pytest.mark.django_db
def test_clean_content(
    load_test_data: None,
    login_role_user: tuple[Client, str],
) -> None:
    raw_content = '<h1>Das ist eine H1</h1><pre>Das ist vordefinierter Text</pre><code>Das ist vordefinierter Code</code><a href="https://www.integreat-app.de"></a><a href="http://localhost:8000/augsburg/pages/de/5" class="link-external"></a>'
    cleaned_content = clean_content(raw_content, "de", 1)

    # Test convert_heading works
    assert "<h1>Das ist eine H1</h1>" not in cleaned_content
    assert "<h2>Das ist eine H1</h2>" in cleaned_content

    # Test convert_monospaced_tags works
    assert "<pre>Das ist vordefinierter Text</pre>" not in cleaned_content
    assert "<code>Das ist vordefinierter Code</code>" not in cleaned_content
    assert "<p>Das ist vordefinierter Text</p>" in cleaned_content
    assert "<p>Das ist vordefinierter Code</p>" in cleaned_content

    # Test update_links works
    assert (
        'a href="https://www.integreat-app.de" class="link-external"' in cleaned_content
    )
    assert (
        '<a href="http://localhost:8000/augsburg/pages/de/5" class="link-external">'
        not in cleaned_content
    )
    assert '<a href="http://localhost:8000/augsburg/pages/de/5"></a>' in cleaned_content


def test_clean_content_strips_script_tag() -> None:
    result = clean_content("<p>Hello <script>alert('XSS')</script> world</p>", "de")
    assert "<script>" not in result
    assert "alert(" not in result


def test_clean_content_strips_event_handler() -> None:
    result = clean_content("<p><a onclick='alert(1)'>click me</a></p>", "de")
    assert "onclick" not in result


@pytest.mark.parametrize(
    "content",
    [
        '<p><a href="https://%22%3E%3Cimg%20src%3Dx%20onerror%3Dalert(1)%3E/">x</a></p>',
        '<p>"https://%3Cimg%20src%3Dx%20onerror%3Dalert(1)%3E"</p>',
        '<p><a href="https://%2522%253E%253Cimg%2520src%253Dx%2520onerror%253Dalert(1)%253E/">x</a></p>',
    ],
)
def test_clean_content_does_not_decode_markup_in_domains(content: str) -> None:
    """
    Ensure that encoded markup in domains is not decoded after the content was sanitized,
    even if the content is cleaned twice (e.g. during the import of external calendars)

    :param content: The content with encoded markup
    """
    cleaned_content = clean_content(content, "de")
    assert "<img" not in cleaned_content
    assert "<img" not in clean_content(cleaned_content, "de")


def test_clean_content_keeps_non_ascii_domains() -> None:
    """
    Ensure that domains with non-ASCII characters are not percent-encoded
    """
    result = clean_content('<p><a href="https://münchen.de/">x</a></p>', "de")
    assert 'href="https://münchen.de/"' in result


@pytest.mark.django_db
def test_clean_content_contact_card_without_parent(load_test_data: None) -> None:
    raw_content = '<div data-contact-id="3" data-contact-url="/augsburg/contact/3/?details=name"></div>'
    assert (
        clean_content(raw_content, "de")
        == tostring(
            render_contact_card(3, ["name"]),
            encoding="unicode",
            with_tail=False,
            pretty_print=True,
        ).strip()
    )


@pytest.mark.django_db
def test_render_contact_card_same_region(load_test_data: None) -> None:
    """
    Test that render_contact_card renders the contact card when region matches
    """
    # Contact 3 belongs to region 1 (augsburg)
    result = tostring(render_contact_card(3, ["name"], region_id=1), encoding="unicode")
    assert "Mariana Musterfrau" in result


@pytest.mark.django_db
def test_render_contact_card_cross_region(load_test_data: None) -> None:
    """
    Test that render_contact_card returns None when the contact belongs to a different region
    """
    # Contact 3 belongs to region 1 (augsburg), not region 8 (berlin)
    message = "This contact belongs to a different region and cannot be displayed."
    with translation.override("en"):
        assert message in tostring(
            render_contact_card(3, ["name"], region_id=8)
        ).decode("utf-8")
