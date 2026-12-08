"""
Test that fixing the encoding of domain names in links cannot be abused to inject markup
"""

from __future__ import annotations

import pytest

from integreat_cms.cms.utils.link_utils import fix_content_link_encoding

# These tests need neither the database nor the network
pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "content",
    [
        # Break out of the href attribute
        '<a href="https://%22%3E%3Cimg%20src%3Dx%20onerror%3Dalert(1)%3E/">x</a>',
        "<a href='https://%27%3E%3Csvg%20onload%3Dalert(1)%3E/'>x</a>",
        # Break out of the src attribute
        '<img src="https://%22%20onerror%3D%22alert(1)/x.png">',
        # Inject a tag into a quoted url in a text node
        '<p>"https://%3Cimg%20src%3Dx%20onerror%3Dalert(1)%3E"</p>',
        # Double encoding must not result in a payload when the content is fixed twice
        '<a href="https://%2522%253E%253Cimg%2520src%253Dx%2520onerror%253Dalert(1)%253E/">x</a>',
        # Overlong UTF-8 encoding of a quote
        '<a href="https://a%C0%A2b.de/">x</a>',
        # Invalid UTF-8
        '<a href="https://a%C3.de/">x</a>',
        # Invalid url
        '<p>"https://[x"</p>',
    ],
)
def test_fix_content_link_encoding_keeps_ascii_characters_encoded(
    content: str,
) -> None:
    """
    Ensure that percent-encoded ASCII characters in domains are not decoded

    :param content: The content which should not be changed
    """
    assert fix_content_link_encoding(content) == content
    assert fix_content_link_encoding(fix_content_link_encoding(content)) == content


@pytest.mark.parametrize(
    ("content", "fixed_content"),
    [
        (
            '<a href="https://m%C3%BCnchen.de/a%20b?q=%C3%A4">x</a>',
            '<a href="https://münchen.de/a%20b?q=%C3%A4">x</a>',
        ),
        (
            '<a href="https://%E4%BE%8B%E3%81%88.jp/">x</a>',
            '<a href="https://例え.jp/">x</a>',
        ),
        (
            '<a href="https://user:p%C3%A4ss@stra%C3%9Fe.de:8443/">x</a>',
            '<a href="https://user:päss@straße.de:8443/">x</a>',
        ),
    ],
)
def test_fix_content_link_encoding_decodes_non_ascii_domains(
    content: str,
    fixed_content: str,
) -> None:
    """
    Ensure that domains with non-ASCII characters are still decoded

    :param content: The content with encoded domains
    :param fixed_content: The content with decoded domains
    """
    assert fix_content_link_encoding(content) == fixed_content
