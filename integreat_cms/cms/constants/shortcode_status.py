"""
This module contains the possible status of the objects which are referenced by shortcodes,
see :class:`~integreat_cms.cms.models.shortcodes.shortcode_target.ShortcodeTarget`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.utils.translation import gettext_lazy as _

if TYPE_CHECKING:
    from typing import Final

    from django.utils.functional import Promise


#: The referenced object was not resolved yet
UNRESOLVED: Final = "UNRESOLVED"
#: The referenced object is public in the requested language
RESOLVES: Final = "RESOLVES"
#: The referenced object is not public in the requested language, but in the default language of its region
FALLS_BACK: Final = "FALLS_BACK"
#: The referenced object does not exist
MISSING: Final = "MISSING"
#: The referenced object or one of its ancestors is archived
ARCHIVED: Final = "ARCHIVED"
#: The referenced object is neither public in the requested language nor in the default language of its region
NOT_PUBLIC: Final = "NOT_PUBLIC"
#: Resolving the referenced object raised an exception
ERROR: Final = "ERROR"

#: Choices to use these constants in a database field
CHOICES: Final[list[tuple[str, Promise]]] = [
    (UNRESOLVED, _("Not resolved yet")),
    (RESOLVES, _("Resolves")),
    (FALLS_BACK, _("Falls back to the default language")),
    (MISSING, _("Missing")),
    (ARCHIVED, _("Archived")),
    (NOT_PUBLIC, _("Not public")),
    (ERROR, _("Error")),
]

#: The status which mean that the shortcodes referencing an object are broken
BROKEN: Final[tuple[str, ...]] = (MISSING, ARCHIVED, NOT_PUBLIC, ERROR)
