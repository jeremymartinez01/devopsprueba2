from django.contrib import admin
from django.urls import include, path

from .health import live, ready

urlpatterns = [
    path('health/live/', live, name='health-live'),
    path('health/ready/', ready, name='health-ready'),
    path('admin/', admin.site.urls),
    path('api/', include('api.urls')),
]
