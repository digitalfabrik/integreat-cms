from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import migrations, models

if TYPE_CHECKING:
    from django.apps.registry import Apps
    from django.db.backends.base.schema import BaseDatabaseSchemaEditor


def mark_other_files_as_sanitized(
    apps: Apps,
    _schema_editor: BaseDatabaseSchemaEditor,
) -> None:
    """
    Mark all existing files which are not SVG as sanitized, since only SVG files have to be sanitized

    :param apps: The configuration of installed applications
    :param _schema_editor: The database abstraction layer that creates actual SQL code
    """
    MediaFile = apps.get_model("cms", "MediaFile")
    MediaFile.objects.exclude(type="image/svg+xml").update(is_sanitized=True)


class Migration(migrations.Migration):
    dependencies = [
        ("cms", "0168_user_mfa_hardening"),
    ]

    operations = [
        migrations.AddField(
            model_name="mediafile",
            name="is_sanitized",
            field=models.BooleanField(
                blank=True,
                default=None,
                help_text="Whether the last sanitization of the SVG file was successful (empty if it was not sanitized yet, always true for other file types)",
                null=True,
                verbose_name="sanitized",
            ),
        ),
        migrations.RunPython(
            mark_other_files_as_sanitized,
            migrations.RunPython.noop,
        ),
    ]
