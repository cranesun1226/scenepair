"""개인 보관·복원. 방 잠금으로 보관과 새 수신의 순서를 보장한다."""

from django.core.exceptions import ValidationError
from django.db import transaction
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST

from config.performance import JsonResponse

from . import rooms
from .api import surface_api
from .chat_records import parent_for
from .collaboration_state import is_closed_offer
from .models import ChatArchive, InquiryThread


def archived(parent, user, side):
    return ChatArchive.objects.filter(**rooms.room_parent(parent), user=user, surface=side).exists()


def can_archive(parent):
    return (
        not rooms.room_open(parent)
        if isinstance(parent, InquiryThread)
        else is_closed_offer(parent)
    )


def archive_view(side):
    @surface_api(side)
    @require_POST
    @sensitive_post_parameters()
    @transaction.atomic
    def view(request):
        from .views import body, require_console_access

        require_console_access(request.user, side)
        data = body(request)
        if type(data.get("archived")) is not bool:
            raise ValidationError("보관 상태를 확인해 주세요.")
        parent = parent_for(request, side, data.get("thread", ""), lock=True)
        if data["archived"] and not can_archive(parent):
            raise ValidationError("종료된 대화만 목록에서 보관할 수 있습니다.")
        query = {**rooms.room_parent(parent), "user": request.user, "surface": side}
        if data["archived"]:
            ChatArchive.objects.get_or_create(**query)
        else:
            ChatArchive.objects.filter(**query).delete()
        return JsonResponse({"archived": data["archived"]})

    return view
