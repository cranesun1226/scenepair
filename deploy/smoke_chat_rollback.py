"""Synthetic new reply followed by actual predecessor account withdrawal."""

import os

from accounts.models import WithdrawalRecord
from accounts.services import withdraw_user
from creators.models import Channel
from django.contrib.auth import get_user_model
from django.db import connection
from django.utils import timezone
from matching.models import CompanyDirectoryEntry, InquiryThread, Message

assert os.environ.get("SMOKE_PROJECT", "").startswith("porturun-smoke-")
stage = os.environ["SMOKE_CHAT_ROLLBACK_STAGE"]
User = get_user_model()
if stage == "seed":
    from matching.models import ChatSession, ChatSessionMember, RoomFile

    author = User.objects.create(username="smoke-chat-rollback-author")
    peer = User.objects.create(username="smoke-chat-rollback-peer")
    channel = Channel.objects.create(
        user=author,
        youtube_id="smoke-chat-rollback-channel",
        next_sync_at=timezone.now(),
    )
    company = CompanyDirectoryEntry.objects.create(
        name="Synthetic rollback chat", status="HIDDEN"
    )
    inquiry = InquiryThread.objects.create(
        channel=channel, advertiser=company, status="CLOSED"
    )
    first, second = sorted([author.pk, peer.pk])
    session = ChatSession.objects.create(first_id=first, second_id=second)
    for user in (author, peer):
        ChatSessionMember.objects.create(session=session, user=user)
    inquiry.chat_session = session
    inquiry.save(update_fields=["chat_session"])
    original = Message.objects.create(
        inquiry=inquiry,
        session=session,
        author=author,
        side="creator",
        kind="TEXT",
        text="synthetic original",
    )
    Message.objects.create(
        inquiry=inquiry,
        session=session,
        author=peer,
        side="business",
        kind="TEXT",
        text="synthetic reply",
        reply_to=original,
    )
    direct = Message.objects.create(
        session=session,
        author=author,
        side="creator",
        kind="TEXT",
        text="synthetic session original",
    )
    Message.objects.create(
        session=session,
        author=peer,
        side="business",
        kind="TEXT",
        text="synthetic session reply",
        reply_to=direct,
    )
    RoomFile.objects.create(
        session=session,
        message=direct,
        uploader=author,
        filename="session.txt",
        content=b"synthetic session attachment",
        content_type="text/plain",
        size=28,
    )
elif stage == "withdraw":
    author = User.objects.get(username="smoke-chat-rollback-author")
    withdraw_user(author.pk)
    author.refresh_from_db()
    assert not author.is_active
    assert WithdrawalRecord.objects.filter(user=author).exists()
    assert not Message.objects.filter(author=author, kind="TEXT").exists()
    # The predecessor model cannot access reply_to; inspect the new column only.
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT reply_to_id FROM matching_message WHERE author_id=%s AND text=%s",
            [
                User.objects.get(username="smoke-chat-rollback-peer").pk,
                "synthetic reply",
            ],
        )
        assert cursor.fetchall() == [(None,)]
    # An actual predecessor still writes only the workflow FK after the new migration.
    Message.objects.create(
        inquiry=InquiryThread.objects.get(channel__user=author),
        author=User.objects.get(username="smoke-chat-rollback-peer"),
        side="business",
        kind="TEXT",
        text="synthetic old slot session write",
    )
elif stage == "check":
    from matching.chat_sessions import adopt_legacy_writes
    from matching.models import ChatSession, RoomFile

    reply = Message.objects.get(
        text="synthetic reply", author__username="smoke-chat-rollback-peer"
    )
    assert reply.reply_to_id is None
    assert not User.objects.get(username="smoke-chat-rollback-author").is_active
    session = ChatSession.objects.get(first__username="smoke-chat-rollback-author")
    adopt_legacy_writes(session)
    assert session.messages.get(text="synthetic session reply").reply_to_id is None
    assert session.messages.filter(text="synthetic old slot session write").exists()
    assert not RoomFile.objects.filter(session=session).exists()
    # Remove only this disposable fixture using the current ORM so the original
    # preservation fingerprint remains unchanged. Withdrawal audit stays intact.
    Channel.objects.filter(user__username="smoke-chat-rollback-author").delete()
    CompanyDirectoryEntry.objects.filter(name="Synthetic rollback chat").delete()
    User.objects.filter(
        username__in=["smoke-chat-rollback-author", "smoke-chat-rollback-peer"]
    ).delete()
else:
    raise AssertionError("Unknown synthetic rollback stage")
print("chat-reply-predecessor-withdrawal-" + stage + "-ok")
