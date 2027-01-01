from django.urls import include, path
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.views.generic import RedirectView

from api.api import api as ninja_api
from tennis.well_known import apple_app_site_association, assetlinks_json

admin.autodiscover()

urlpatterns = [
    path('.well-known/assetlinks.json', assetlinks_json, name='well-known-assetlinks'),
    path(
        '.well-known/apple-app-site-association',
        apple_app_site_association,
        name='well-known-aasa',
    ),
    path('swagger', RedirectView.as_view(url='/v1/docs', permanent=False), name='api-swagger-redirect'),
    path('swagger/', RedirectView.as_view(url='/v1/docs', permanent=False), name='api-swagger-slash-redirect'),
    path('v1/', ninja_api.urls),
    path('', include('ladder.urls')),
    path('accounts/', include('django.contrib.auth.urls')),
    path(f'{settings.ADMIN_URL}/', admin.site.urls),
] + static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)

if settings.DEBUG:
    import debug_toolbar

    urlpatterns = [
        path('__debug__/', include(debug_toolbar.urls)),
    ] + urlpatterns
