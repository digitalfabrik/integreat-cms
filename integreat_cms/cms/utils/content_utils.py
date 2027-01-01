import logging
from collections.abc import Iterable
from html import unescape
from urllib.parse import unquote, urlparse

from django.conf import settings
from django.db.models import Q
from django.template import loader
from django.utils.html import escape
from django.utils.translation import gettext_lazy as _
from lxml.etree import LxmlError
from lxml.html import Element, fromstring, HtmlElement, tostring
from lxml.html.clean import Cleaner

from ..models import Contact, MediaFile
from ..utils import internal_link_utils
from ..utils.link_utils import fix_content_link_encoding

logger = logging.getLogger(__name__)

_xss_cleaner = Cleaner(scripts=True, javascript=True, safe_attrs_only=False)

#: Variant of the XSS cleaner which keeps tags that are unknown to lxml (e.g. ``<main>``) intact
_xss_element_cleaner = Cleaner(
    scripts=True,
    javascript=True,
    safe_attrs_only=False,
    remove_unknown_tags=False,
)


def clean_content(
    content: str, language_slug: str, region_id: int | None = None
) -> str:
    """
    This is the super function to clean content

    :param content: the body of content that should be cleaned
    :param language_slug: Slug of the current language
    """
    content = content.replace("\r\n", "\n").replace("\r", "\n")
    try:
        element = fromstring(content)
    except LxmlError:
        # The content is not guaranteed to be valid html, for example it may be empty
        return content

    # Since lxml 6, plain text without any markup is wrapped in a <span> instead
    # of a <p> - keep the previous block-level wrapping
    if element.tag == "span" and not content.lstrip().lower().startswith("<span"):
        element.tag = "p"
    content = element

    content = _xss_cleaner.clean_html(content)
    convert_heading(content)
    convert_monospaced_tags(content)
    update_links(content, language_slug)
    fix_alt_texts(content)
    fix_notranslate(content)
    hide_anchor_tag_around_image(content)
    update_contacts(content, region_id, language_slug)

    content_str = tostring(
        content,
        encoding="unicode",
        with_tail=False,
        pretty_print=True,  # pretty print to achieve a normalized string representation of the HTML
    ).strip()  # prevent misleading has_changed() just from Djangos TextField stripping trailing whitespace
    return fix_content_link_encoding(content_str)


def sanitize_html(content: str) -> str:
    """
    Strip scripts and other active content from a HTML string.

    In contrast to :func:`~integreat_cms.cms.utils.content_utils.clean_content`, this does not apply any of our
    content guidelines and can therefore also be used for content which does not originate from our own editor.

    :param content: The HTML which should be sanitized

    :return: The sanitized HTML, or the escaped input if it cannot be parsed as HTML
    """
    try:
        return _xss_cleaner.clean_html(content)
    except LxmlError:
        # The content is not guaranteed to be valid html, for example it may be empty
        return escape(content)


def sanitize_html_element(element: HtmlElement) -> None:
    """
    Strip scripts and other active content from a HTML element in place.

    In contrast to :func:`~integreat_cms.cms.utils.content_utils.sanitize_html`, the structure of the element is
    kept as it is, even if it contains tags which are unknown to lxml.

    :param element: The element which should be sanitized
    """
    _xss_element_cleaner(element)


def convert_heading(content: HtmlElement) -> None:
    """
    Converts every ``h1`` tag in the content to a ``h2`` for SEO purposes.

    :param content: the body of content of which every ``h1`` should be converted to an ``h2``.
    """
    for heading in content.iter("h1"):
        heading.tag = "h2"
        logger.debug(
            "Replaced heading 1 with heading 2: %r",
            tostring(heading, encoding="unicode"),
        )


def convert_monospaced_tags(content: HtmlElement) -> None:
    """
    Converts ``pre`` and ``code`` tags to ``p`` tags.

    :param content: the body of content of which every ``pre`` and ``code`` tag should be transformed
    """
    for monospaced in content.iter("pre", "code"):
        tag_type = monospaced.tag
        monospaced.tag = "p"
        logger.debug(
            "Replaced %r tag with p tag: %r",
            tag_type,
            tostring(monospaced, encoding="unicode"),
        )


def update_links(content: HtmlElement, language_slug: str) -> None:
    """
    Super method that gathers all methods related to updating links

    :param content: The content whose links should be updated
    :param language_slug: Slug of the current language
    """
    for link in content.iter("a"):
        mark_external_links(link)
        remove_target_attribute(link)
        update_internal_links(link, language_slug)


def mark_external_links(link: HtmlElement) -> None:
    """
    Set class ``link-external`` for links

    :param link: the link which classes should be adjusted.
    """
    if href := link.get("href"):
        is_external = not any(url in href for url in settings.INTERNAL_URLS)
        if "link-external" not in link.classes and is_external:
            link.classes.add("link-external")
            logger.debug(
                "Added class 'link-external' to %r",
                tostring(link, encoding="unicode"),
            )
        elif "link-external" in link.classes and not is_external:
            link.classes.remove("link-external")
            logger.debug(
                "Removed class 'link-external' from %r",
                tostring(link, encoding="unicode"),
            )


def remove_target_attribute(link: HtmlElement) -> None:
    """
    Removes the target attribute of links if these links are external links

    :param link: links whose targets should be removed
    """
    link.attrib.pop("target", None)
    logger.debug(
        "Removed target attribute from link: %r",
        tostring(link, encoding="unicode"),
    )


def update_internal_links(link: HtmlElement, language_slug: str) -> None:
    """
    Fixes broken internal links

    :param link: link which should be checked for an internal link and then be updated
    :param language_slug: Slug of the current language
    """
    if translation := internal_link_utils.update_link(link, language_slug):
        new_url, new_html = translation
        if new_url != unquote(link.get("href", "")):
            link.set("href", new_url)
            logger.debug("Updated link url from %s to %s", link.get("href"), new_url)

        if new_html is not None:
            logger.debug("Updated link text from %s to %s", link.text, new_html)
            for child in link:
                link.remove(child)
            if isinstance(new_html, str):
                link.text = unescape(new_html)
            else:
                link.text = ""
                link.append(new_html)


def render_contact_card(
    contact_id: int | str | None,
    wanted_details: Iterable[str],
    region_id: int | None = None,
    language_slug: str | None = None,
) -> HtmlElement:
    """
    Produces a rendered html element for the contact.

    Any validation of ``contact_id`` is left to djangos :meth:`~django.db.models.Model.objects.get` method,
    meaning that an input of ``None`` or ``"not a number"`` is just treated as a contact that cannot be found.

    :param contact_id: The id of the contact to render the card for
    :param wanted_details: list of details to be shown in the rendered card
    :param region_id: The id of the region to which the contact has to belong
    :param language_slug: The slug of the language in which the address should be linked (defaults to the region's default language)
    """
    template = loader.get_template("contacts/contact_card.html")
    try:
        if region_id is None:
            contact = Contact.objects.get(pk=contact_id)
        else:
            contact = Contact.objects.get(pk=contact_id, place__region_id=region_id)

        context = {
            "contact": contact,
            "wanted": wanted_details,
        }
        if language_slug:
            context["map_url"] = contact.place.get_map_url(language_slug)
    except Contact.DoesNotExist:
        if region_id is not None and Contact.objects.filter(pk=contact_id).exists():
            message = _(
                "This contact belongs to a different region and cannot be displayed."
            )
            logger.warning(
                "Contact with id=%r belongs to a different region",
                contact_id,
            )
        else:
            message = _("Oops! Error displaying contact data")
            logger.warning("Contact with id=%r does not exist!", contact_id)
        context = {
            "contact": {
                "name": message,
                "absolute_url": f"/{None}/contact/{contact_id}/",
                "pk": contact_id,
            },
            "wanted": ["name"],
        }

    raw_element = template.render(context)
    try:
        return fromstring(raw_element)
    except LxmlError as e:
        logger.debug(
            "Failed to parse rendered HTML for contact card: %r\n→ %s\nEOF",
            e,
            raw_element,
        )
        return Element("pre", raw_element)


def update_contacts(
    content: HtmlElement,
    region_id: int | None = None,
    language_slug: str | None = None,
) -> None:
    """
    Inject rendered contact html for given ID

    :param content: The content whose contacts should be updated
    :param region_id: The id of the region to which the contacts have to belong
    :param language_slug: The slug of the language of the content
    """
    contact_cards = content.xpath("//div[@data-contact-id]")
    contact_ids = [int(card.get("data-contact-id")) for card in contact_cards]
    contact_urls = [card.get("data-contact-url") for card in contact_cards]

    for contact_id, contact_url, contact_card in zip(
        contact_ids, contact_urls, contact_cards, strict=True
    ):
        try:
            wanted_details = contact_url.split("details=", 1)[1].split(",")
        except IndexError:
            wanted_details = []

        contact_card_new = (
            render_contact_card(contact_id, wanted_details, region_id, language_slug)
            if any(detail for detail in wanted_details)
            else fromstring("<div><p></p></div>")
        )
        # A card without a parent cannot be replaced, so reuse it as a wrapper for the new card
        if contact_card.getparent() is None:
            contact_card.clear()
            contact_card.extend(contact_card_new)
        else:
            contact_card.getparent().replace(contact_card, *contact_card_new)


def fix_alt_texts(content: HtmlElement) -> None:
    """
    This function processes images by scanning for media files and replacing alt texts.

    :param content: The body of content of which the images should be processed.
    """
    for image in content.iter("img"):
        if src := image.attrib.get("src"):
            logger.debug("Image tag found in content (src: %s)", src)
            # Remove host
            relative_url = urlparse(src).path
            # Remove media url prefix if exists
            relative_url = relative_url.removeprefix(settings.MEDIA_URL)
            # Check whether media file exists in database
            media_file = MediaFile.objects.filter(
                Q(file=relative_url) | Q(thumbnail=relative_url),
            ).first()
            # Replace alternative text
            if media_file and media_file.alt_text:
                logger.debug("Image alt text replaced: %r", media_file.alt_text)
                image.attrib["alt"] = media_file.alt_text
        else:
            logger.warning("Empty img tag was found.")


def fix_notranslate(content: HtmlElement) -> None:
    """
    This function normalizes every notranslate tag,
    assuring ``notranslate`` class, ``translate`` attribute and ``dir=ltr`` are set.

    :param content: The body of content of which the notranslate markers should be processed.
    """
    for span in content.iter("span"):
        if "notranslate" in span.classes or span.attrib.get("translate") == "no":
            logger.debug("Notranslate found in content")
            span.classes.add("notranslate")
            span.attrib.update(
                {
                    "translate": "no",
                    "dir": "ltr",
                },
            )


def hide_anchor_tag_around_image(content: HtmlElement) -> None:
    """
    This function checks whether an image tag wrapped by an anchor tag has an empty alt tag, if so it hides anchor tag from screen-reader and tab-key

    :param content: the content which has an anchor tag wrapped around an img tag
    """

    for anchor in content.iter("a"):
        children = list(anchor.iterchildren())

        # Check if the anchor tag has only img children and no other text content
        if (
            len(children) == 1
            and (img := children[0]).tag == "img"
            and not anchor.text_content().strip()
        ):
            if img.attrib.get("alt", ""):
                if "aria-hidden" in anchor.attrib:
                    del anchor.attrib["aria-hidden"]
                    logger.debug(
                        "Removed 'aria-hidden' from anchor: %r",
                        tostring(anchor, encoding="unicode"),
                    )
                if "tabindex" in anchor.attrib:
                    del anchor.attrib["tabindex"]
                    logger.debug(
                        "Removed 'tabindex' from anchor: %r",
                        tostring(anchor, encoding="unicode"),
                    )
            else:
                # Hide the anchor tag by setting aria-hidden attribute if the image alt text is empty
                anchor.set("aria-hidden", "true")
                logger.debug(
                    "Set 'aria-hidden' to true for anchor: %r",
                    tostring(anchor, encoding="unicode"),
                )
                # Unfocus the anchor tag from tab key
                anchor.set("tabindex", "-1")
                logger.debug(
                    "Set 'tabindex' to -1 for anchor: %r",
                    tostring(anchor, encoding="unicode"),
                )
