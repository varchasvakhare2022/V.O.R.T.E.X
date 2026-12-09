import os
import sys

from django.apps import AppConfig
from django.conf import settings


class AssistantApiConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "assistant_api"

    def ready(self) -> None:
        # Warm up camera guardian once at runserver startup so live preview is ready immediately
        is_worker = "--noreload" in sys.argv or os.environ.get("RUN_MAIN") == "true"
        if "runserver" not in sys.argv or not is_worker:
            return
        if not getattr(settings, "VORTEX_SECURITY_ENABLED", True):
            return
        try:
            from .security import get_security_guardian

            get_security_guardian().start()
        except Exception:
            pass
