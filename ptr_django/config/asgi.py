"""ASGI 진입점. 협업 대화의 실시간 이벤트(SSE) 등 장기 연결을 처리한다."""

import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

application = get_asgi_application()
