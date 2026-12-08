from __future__ import annotations

import pytest

from integreat_cms.cms.models import PageTranslation

from ..utils import get_command_output

#: Content which was stored with markup injected after the sanitization
UNSANITIZED_CONTENT = '<p><a href="https://münchen.de/">Link</a> <a href="https://"><img src=x onerror=alert(1)>/">x</a></p>'


@pytest.mark.django_db
def test_sanitize_content_dry_run(load_test_data: None) -> None:
    """
    Ensure that dry run works as expected

    :param load_test_data: The fixture providing the test data (see :meth:`~tests.conftest.load_test_data`)
    """
    translation = PageTranslation.objects.first()
    PageTranslation.objects.filter(pk=translation.pk).update(
        content=UNSANITIZED_CONTENT,
    )
    out, err = get_command_output("sanitize_content")
    assert (
        f"Unsanitized content in version {translation.version} of {translation!r}"
        in out
    )
    assert "✔ Finished dry-run, 1 translation version(s) would be sanitized." in out
    assert not err
    content = PageTranslation.objects.get(pk=translation.pk).content
    assert content == UNSANITIZED_CONTENT, (
        "Content should not be changed during dry run"
    )


@pytest.mark.django_db
def test_sanitize_content_commit(load_test_data: None) -> None:
    """
    Ensure that committing changes to the database works as expected

    :param load_test_data: The fixture providing the test data (see :meth:`~tests.conftest.load_test_data`)
    """
    translation = PageTranslation.objects.first()
    PageTranslation.objects.filter(pk=translation.pk).update(
        content=UNSANITIZED_CONTENT,
    )
    num_translations = PageTranslation.objects.count()
    out, err = get_command_output("sanitize_content", "--commit")
    assert "✔ Successfully sanitized 1 translation version(s)." in out
    assert not err
    sanitized_translation = PageTranslation.objects.get(pk=translation.pk)
    assert "onerror" not in sanitized_translation.content
    assert 'href="https://münchen.de/"' in sanitized_translation.content, (
        "Domains with non-ASCII characters should not be percent-encoded"
    )
    assert sanitized_translation.last_updated == translation.last_updated, (
        "The modification date should not be changed"
    )
    assert PageTranslation.objects.count() == num_translations, (
        "The content should be sanitized in place without creating new versions"
    )
    out, err = get_command_output("sanitize_content")
    assert "✔ Finished dry-run, 0 translation version(s) would be sanitized." in out
