import os
from django.core.wsgi import get_wsgi_application

# This package has no product settings or fallback, even with no markers.
os.environ["DJANGO_SETTINGS_MODULE"] = "amina.physical_lab_settings"
app = get_wsgi_application()
