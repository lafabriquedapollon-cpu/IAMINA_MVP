"""
URL configuration for the amina project.
"""
from django.conf import settings
from django.urls import path

from diabetes.api.main import api
from core.api.v1.d1_session import begin as d1_session_begin, finish as d1_session_finish

urlpatterns = [
    path('api/v1/d1/session/begin', d1_session_begin),
    path('api/v1/d1/session/finish', d1_session_finish),
    path('api/', api.urls),
]

if settings.ENABLE_DJANGO_ADMIN:
    from django.contrib import admin
    urlpatterns.insert(0, path('admin/', admin.site.urls))
