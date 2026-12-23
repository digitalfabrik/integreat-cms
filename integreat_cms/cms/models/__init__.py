"""
This package contains all data models of the Integreat CMS.
Please refer to :mod:`django.db.models` for general information about Django models.
"""

from __future__ import annotations

from integreat_cms.cms.models.firebase.firebase_statistic import FirebaseStatistic

from .chat.chat_message import ChatMessage
from .chat.user_chat import ABTester, UserChat
from .contact.contact import Contact
from .events.event import Event
from .events.event_translation import EventTranslation
from .events.recurrence_rule import RecurrenceRule
from .external_calendars.external_calendar import ExternalCalendar
from .feedback.event_feedback import EventFeedback
from .feedback.event_list_feedback import EventListFeedback
from .feedback.feedback import Feedback
from .feedback.imprint_page_feedback import ImprintPageFeedback
from .feedback.map_feedback import MapFeedback
from .feedback.offer_feedback import OfferFeedback
from .feedback.offer_list_feedback import OfferListFeedback
from .feedback.page_feedback import PageFeedback
from .feedback.place_feedback import PlaceFeedback
from .feedback.region_feedback import RegionFeedback
from .feedback.search_result_feedback import SearchResultFeedback
from .languages.language import Language
from .languages.language_tree_node import LanguageTreeNode
from .machine_translations.machine_translation_report import MachineTranslationReport
from .media.directory import Directory
from .media.media_file import MediaFile
from .offers.offer_template import OfferTemplate
from .pages.imprint_page import ImprintPage
from .pages.imprint_page_translation import ImprintPageTranslation
from .pages.page import Page
from .pages.page_translation import PageTranslation
from .place_categories.place_category import PlaceCategory
from .place_categories.place_category_translation import PlaceCategoryTranslation
from .places.place import Place
from .places.place_translation import PlaceTranslation
from .push_notifications.push_notification import PushNotification
from .push_notifications.push_notification_translation import (
    PushNotificationTranslation,
)
from .regions.region import Region
from .regions.region_condition import RegionCondition
from .shortcodes.shortcode_occurrence import ShortcodeOccurrence
from .shortcodes.shortcode_target import ShortcodeTarget
from .statistics.page_accesses import PageAccesses
from .users.api_token import ApiToken
from .users.organization import Organization
from .users.role import Role
from .users.user import User
from .users.user_fido_key import FidoKey
