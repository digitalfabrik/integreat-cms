from __future__ import annotations

import re
from typing import TYPE_CHECKING
from urllib.parse import ParseResult, unquote, urlparse

from django.conf import settings

if TYPE_CHECKING:
    from typing import Final

#: Runs of percent-encoded non-ASCII bytes, which libxml2 escapes when serializing URI attributes
ENCODED_NON_ASCII_BYTES: Final[re.Pattern[str]] = re.compile(
    r"(?:%[89a-f][0-9a-f])+", re.IGNORECASE
)


def unquote_non_ascii(encoded_bytes: re.Match[str]) -> str:
    """
    Decode a run of percent-encoded non-ASCII bytes, or keep it encoded if it is not valid UTF-8

    :param encoded_bytes: The match of the encoded bytes
    :return: The decoded characters
    """
    try:
        return unquote(encoded_bytes.group(), errors="strict")
    except UnicodeDecodeError:
        return encoded_bytes.group()


def fix_domain_encoding(url: re.Match[str]) -> str:
    """
    Fix the encoding of punycode domains

    Since this is applied to already sanitized HTML, only non-ASCII characters may be decoded.
    Decoding e.g. ``%22`` (``"``) or ``%3C`` (``<``) would allow to inject arbitrary markup.

    :param url: The input url match
    :return: The fixed url
    """
    try:
        parsed_url: ParseResult = urlparse(url.group(1))
    except ValueError:
        # The url is invalid, e.g. because of an unclosed bracket like in "https://["
        return url.group(1)
    parsed_url = parsed_url._replace(
        netloc=ENCODED_NON_ASCII_BYTES.sub(unquote_non_ascii, parsed_url.netloc),
    )
    return parsed_url.geturl()


def fix_content_link_encoding(content: str) -> str:
    """
    Fix the encoding of punycode domains in an html content string

    :param content: The input content
    :return: The fixed content
    """
    return re.sub(r"(?<=[\"'])(https?://.+?)(?=[\"'])", fix_domain_encoding, content)


def format_phone_number(phone_number: str) -> str:
    """
    Format given phone number

    :param phone_number: The phone number to format
    :return: The formatted phone number
    """
    if not phone_number or re.fullmatch(r"^\+\d{1,3} \d*$", phone_number):
        return phone_number

    prefix = settings.DEFAULT_PHONE_NUMBER_COUNTRY_CODE
    if phone_number.startswith("00"):
        prefix = f"+{phone_number[2:4]}"
        phone_number = phone_number[4:]
        if phone_number.startswith(" "):
            phone_number = phone_number.lstrip()
    elif phone_number.startswith("0"):
        phone_number = phone_number[1:]
    elif phone_number.startswith("+"):
        prefix = phone_number[0:3]
        phone_number = phone_number[3:]

    return f"{prefix} {phone_number}"
