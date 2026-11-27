"""Small health endpoints for process and database availability checks."""

from django.db import DatabaseError, InterfaceError, connection
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe


@never_cache
@require_safe
def live(request):
    """Confirm the application can respond without depending on the database."""
    return JsonResponse({"status": "ok"})


@never_cache
@require_safe
def ready(request):
    """Check the configured database with a small, read-only query."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except (DatabaseError, InterfaceError):
        return JsonResponse({"status": "unavailable"}, status=503)
    return JsonResponse({"status": "ok"})
