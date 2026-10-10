"""Synthetic new reply followed by actual predecessor account withdrawal."""

import os

from django.contrib.auth import get_user_model
from django.db import connection
from django.utils import timezone

from accounts.models import WithdrawalRecord
from accounts.services import withdraw_user
from creators.models import Channel
from matching.models import CompanyDirectoryEntry, InquiryThread, Message

assert os.environ.get("SMOKE_PROJECT", "").startswith("porturun-smoke-")
stage = os.environ["SMOKE_CHAT_ROLLBACK_STAGE"]
User = get_user_model()
if stage == "seed":
    author = User.objects.create(username="smoke-chat-rollback-author")
    peer = User.objects.create(username="smoke-chat-rollback-peer")
    channel = Channel.objects.create(
        user=author, youtube_id="smoke-chat-rollback-channel", next_sync_at=timezone.now()
    )
    company = CompanyDirectoryEntry.objects.create(name="Synthetic rollback chat", status="HIDDEN")
    inquiry = InquiryThread.objects.create(channel=channel, advertiser=company, status="CLOSED")
    original = Message.objects.create(
        inquiry=inquiry, author=author, side="creator", kind="TEXT", text="synthetic original"
    )
    Message.objects.create(
        inquiry=inquiry,
        author=peer,
        side="business",
        kind="TEXT",
        text="synthetic reply",
        reply_to=original,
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
            [User.objects.get(username="smoke-chat-rollback-peer").pk, "synthetic reply"],
        )
        assert cursor.fetchall() == [(None,)]
elif stage == "check":
    reply = Message.objects.get(text="synthetic reply", author__username="smoke-chat-rollback-peer")
    assert reply.reply_to_id is None
    assert not User.objects.get(username="smoke-chat-rollback-author").is_active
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
