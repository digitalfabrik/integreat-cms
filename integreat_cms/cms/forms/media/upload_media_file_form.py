from __future__ import annotations

import logging
import mimetypes
from os.path import splitext
from typing import Any, TYPE_CHECKING

import magic
from django import forms
from django.conf import settings
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from ...constants import allowed_media
from ...models import MediaFile
from ...utils.media_utils import generate_thumbnail, sanitize_svg
from ..custom_model_form import CustomModelForm

if TYPE_CHECKING:
    from django.http import QueryDict
    from django.utils.datastructures import MultiValueDict

logger = logging.getLogger(__name__)


class UploadMediaFileForm(CustomModelForm):
    """
    Form for uploading media file objects
    """

    class Meta:
        """
        This class contains additional meta configuration of the form class, see the :class:`django.forms.ModelForm`
        for more information.
        """

        #: The model of this :class:`django.forms.ModelForm`
        model = MediaFile
        #: The fields of the model which should be handled by this form
        fields = (
            "file",
            "name",
            "type",
            "parent_directory",
            "thumbnail",
            "file_size",
            "last_modified",
        )

    def __init__(
        self,
        data: QueryDict | None = None,
        files: MultiValueDict | None = None,
        instance: MediaFile | None = None,
    ) -> None:
        """
        Initialize UploadMediaFileForm form

        :param data: submitted POST data
        :param data: A dictionary-like object containing all given HTTP POST parameters
        :param files: A dictionary-like object containing all uploaded files
        :param instance: This form's instance
        """

        # instantiate ModelForm
        super().__init__(data=data, files=files, instance=instance)

        # Make fields not required because they're filled automatically
        self.fields["name"].required = False
        self.fields["type"].required = False
        self.fields["thumbnail"].required = False
        self.fields["file_size"].required = False
        self.fields["last_modified"].required = False

    def clean(self) -> dict:
        """
        Validate form fields which depend on each other, see :meth:`django.forms.Form.clean`:
        Don't allow multiple root nodes for one region:
        If the file type is invalid, add a :class:`~django.core.exceptions.ValidationError`.

        :return: The cleaned form data
        """
        cleaned_data = super().clean()

        self.process_file_metadata(cleaned_data)
        self.process_parent_dir(cleaned_data)
        self.process_file(cleaned_data)

        logger.debug(
            "UploadMediaFileForm validated [2] with cleaned data %r",
            cleaned_data,
        )
        return cleaned_data

    def process_file_metadata(self, cleaned_data: dict[str, Any]) -> None:
        # Only validate type if a file is uploaded - otherwise, the form throws an error anyways
        if not (file := cleaned_data.get("file")):
            return

        # Check magic bytes for actual file type - the content_type of the file can easily be forged
        cleaned_data["type"] = magic.from_buffer(file.read(), mime=True)
        if cleaned_data.get("type") not in dict(allowed_media.UPLOAD_CHOICES):
            self.add_error(
                "type",
                forms.ValidationError(
                    _("The file type {} is not allowed.").format(
                        cleaned_data.get("type"),
                    )
                    + " "
                    + _("Allowed file types")
                    + ": "
                    + ", ".join(
                        map(str, dict(allowed_media.UPLOAD_CHOICES).values()),
                    ),
                    code="invalid",
                ),
            )
        cleaned_data["name"] = file.name
        name, extension = splitext(file.name)
        # Replace file extension if it doesn't match it's mime type
        valid_extensions = mimetypes.guess_all_extensions(
            cleaned_data.get("type", ""),
        )
        if extension not in valid_extensions and valid_extensions:
            file.name = name + valid_extensions[0]

    def process_parent_dir(self, cleaned_data: dict[str, Any]) -> None:
        if (
            (parent_directory := cleaned_data.get("parent_directory"))
            and self.instance
            and parent_directory.region != self.instance.region
        ):
            self.add_error(
                "parent_directory",
                forms.ValidationError(
                    _("The file cannot be uploaded to a directory of another region."),
                    code="invalid",
                ),
            )

    def process_file(self, cleaned_data: dict[str, Any]) -> None:
        if not self.errors and cleaned_data.get("type") != allowed_media.SVG:
            # Only SVG files have to be sanitized
            self.instance.is_sanitized = True
        if (
            not self.errors
            and (img_type := cleaned_data.get("type"))
            and img_type.startswith("image")
        ):
            file = cleaned_data.get("file")
            if img_type == "image/svg+xml":
                # Remove scripts and external references, since SVG files are stored and served as they are
                file = cleaned_data["file"] = sanitize_svg(file)
                self.instance.is_sanitized = file is not None
            if file and (thumbnail := generate_thumbnail(file)):
                cleaned_data["thumbnail"] = thumbnail
                if img_type != "image/svg+xml":
                    # Generate an optimized image just large enough
                    # No need to cling onto the full resolution 1.8 billion pixel panorama from NASAs curiosity rover on mars
                    # if it is ever only going to be displayed on crappy 4K monitors, at best.
                    cleaned_data["file"] = generate_thumbnail(
                        file,
                        settings.MEDIA_OPTIMIZED_SIZE,
                        False,
                    )

            else:
                self.add_error(
                    "file",
                    forms.ValidationError(
                        _("This image file is corrupt."),
                        code="invalid",
                    ),
                )

        # Add the calculated file_size and the modification date to the form data
        if file := cleaned_data.get("file"):
            cleaned_data["file_size"] = file.size
        cleaned_data["last_modified"] = timezone.now()
