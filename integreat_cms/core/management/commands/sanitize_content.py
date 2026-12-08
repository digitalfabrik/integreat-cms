from __future__ import annotations

import difflib
import logging
from typing import TYPE_CHECKING

from linkcheck.listeners import tasks_queue
from lxml.etree import LxmlError
from lxml.html import fromstring, tostring

from ....cms.models import (
    EventTranslation,
    ImprintPageTranslation,
    PageTranslation,
    PlaceTranslation,
)
from ....cms.utils.content_utils import sanitize_html_element
from ....cms.utils.link_utils import fix_content_link_encoding
from ...signals.hix_signals import disable_listeners as disable_hix_listeners
from ..log_command import LogCommand

if TYPE_CHECKING:
    from typing import Any, Final

    from django.core.management.base import CommandParser
    from lxml.html import HtmlElement

    from ....cms.models.abstract_content_translation import AbstractContentTranslation

logger = logging.getLogger(__name__)

#: The translation models whose content is rendered as HTML
MODELS: Final[list[type[AbstractContentTranslation]]] = [
    PageTranslation,
    ImprintPageTranslation,
    EventTranslation,
    PlaceTranslation,
]


def serialize(element: HtmlElement) -> str:
    """
    Serialize a content element in the same way as :func:`~integreat_cms.cms.utils.content_utils.clean_content`

    :param element: The content element
    :return: The serialized content
    """
    return fix_content_link_encoding(
        tostring(
            element,
            encoding="unicode",
            with_tail=False,
            pretty_print=True,
        ).strip(),
    )


def sanitize_content(content: str) -> tuple[str, str]:
    """
    Strip scripts and other active content from a stored content string

    :param content: The stored content
    :return: The normalized original content and the sanitized content (which are equal if there was no active content)
    """
    try:
        element = fromstring(content)
    except LxmlError:
        # The content is not guaranteed to be valid html, for example it may be empty
        return content, content
    original = serialize(element)
    sanitize_html_element(element)
    return original, serialize(element)


class Command(LogCommand):
    """
    Management command to strip scripts and other active content from all versions of the content
    """

    help = "Strip scripts and other active content from all versions of the content"

    def add_arguments(self, parser: CommandParser) -> None:
        """
        Define the arguments of this command

        :param parser: The argument parser
        """
        parser.add_argument(
            "--commit",
            action="store_true",
            help="Whether changes should be written to the database",
        )

    def handle(self, *args: Any, commit: bool, **options: Any) -> None:
        r"""
        Try to run the command

        :param \*args: The supplied arguments
        :param commit: Whether changes should be written to the database
        :param \**options: The supplied keyword options
        """
        self.set_logging_stream()

        num_sanitized = 0
        # The HIX score would not be saved anyway, so don't query the TextLab API for each translation
        with disable_hix_listeners():
            for model in MODELS:
                logger.info("Checking all versions of %s...", model.__name__)
                for translation in model.objects.iterator():
                    original, sanitized = sanitize_content(translation.content)
                    if sanitized == original:
                        continue
                    diff = "\n".join(
                        line
                        for line in difflib.ndiff(
                            original.splitlines(),
                            sanitized.splitlines(),
                        )
                        if line.startswith(("- ", "+ "))
                    )
                    logger.info(
                        "Unsanitized content in version %s of %r:\n%s",
                        translation.version,
                        translation,
                        diff,
                    )
                    num_sanitized += 1
                    if commit:
                        translation.content = sanitized
                        # Keep the modification date, since the actual content was not reviewed
                        translation.save(
                            update_fields=["content"],
                            update_timestamp=False,
                        )

        # Wait until all post-save signals have been processed
        tasks_queue.join()

        if commit:
            logger.success(  # type: ignore[attr-defined]
                "✔ Successfully sanitized %d translation version(s).",
                num_sanitized,
            )
        else:
            logger.info(
                "✔ Finished dry-run, %d translation version(s) would be sanitized.",
                num_sanitized,
            )
