"""
WSGI config for backend project.
It exposes the WSGI callable as a module-level variable named ``application``.

:doc:`wsgi:index` (Web Server Gateway Interface) is a simple calling convention for web servers to forward requests to
python frameworks (in our case Django).

The configuration is read and the application is built once when this module is imported, not on every request.
Configuration values have to be set in ``/etc/integreat-cms.ini`` or in the environment of the server process.

For more information on this file, see :doc:`django:howto/deployment/wsgi/index`.
"""

from __future__ import annotations

import configparser
import os

from django.core.wsgi import get_wsgi_application
from django.urls import get_resolver

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "integreat_cms.core.settings")

# Read config from config file
config = configparser.ConfigParser(interpolation=None)
config.read("/etc/integreat-cms.ini")
for section in config.sections():
    for KEY, VALUE in config.items(section):
        os.environ.setdefault(f"INTEGREAT_CMS_{KEY.upper()}", VALUE)

application = get_wsgi_application()

# Load the URLconf now instead of on the first request, so a preloaded process is fully warm
_ = get_resolver().url_patterns
