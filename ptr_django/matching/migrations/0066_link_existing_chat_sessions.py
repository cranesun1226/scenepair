from django.db import migrations
from django.db.models import Q


def link(apps, schema_editor):
    Session = apps.get_model("matching", "ChatSession")
    Member = apps.get_model("matching", "ChatSessionMember")
    Message = apps.get_model("matching", "Message")
    File = apps.get_model("matching", "RoomFile")
    Archive = apps.get_model("matching", "ChatArchive")
    alias = schema_editor.connection.alias
    for name, field in (("MatchOffer", "offer"), ("InquiryThread", "inquiry")):
        Model = apps.get_model("matching", name)
        query = Model.objects.using(alias)
        if name == "MatchOffer":
            query = query.filter(
                Q(
                    share_consented_at__isnull=False,
                    status__in=[
                        "APPLIED",
                        "INTERESTED",
                        "SELECTED",
                        "CONFIRMED",
                        "DECLINED",
                        "WITHDRAWN",
                        "EXPIRED",
                    ],
                )
                | Q(source="BUSINESS_SOURCED", status__in=["SENT", "COUNTER"])
            )
        rows = query.filter(advertiser__linked_business__isnull=False).values_list(
            "pk", "channel__user_id", "advertiser__linked_business__user_id"
        )
        for pk, creator, business in rows.iterator(chunk_size=500):
            if creator == business:
                continue
            first, second = sorted([creator, business])
            session, _ = Session.objects.using(alias).get_or_create(
                first_id=first, second_id=second
            )
            Model.objects.using(alias).filter(pk=pk).update(chat_session_id=session.pk)
            Message.objects.using(alias).filter(**{f"{field}_id": pk}).update(session_id=session.pk)
            File.objects.using(alias).filter(**{f"{field}_id": pk}).update(session_id=session.pk)
            for user_id in (first, second):
                Member.objects.using(alias).get_or_create(session_id=session.pk, user_id=user_id)
    Offer = apps.get_model("matching", "MatchOffer")
    Inquiry = apps.get_model("matching", "InquiryThread")
    for member in Member.objects.using(alias).all().iterator(chunk_size=500):
        offers = Offer.objects.using(alias).filter(chat_session_id=member.session_id)
        inquiries = (
            Inquiry.objects.using(alias)
            .filter(chat_session_id=member.session_id)
            .exclude(status="LINKED")
        )
        # The legacy flags remain intact. A session is hidden only if all contexts were hidden.
        count = offers.count() + inquiries.count()
        saved = (
            Archive.objects.using(alias)
            .filter(user_id=member.user_id)
            .filter(offer_id__in=offers.values("pk"))
            .count()
        )
        saved += (
            Archive.objects.using(alias)
            .filter(user_id=member.user_id, inquiry_id__in=inquiries.values("pk"))
            .count()
        )
        if count and saved == count:
            Member.objects.using(alias).filter(pk=member.pk).update(archived=True)


class Migration(migrations.Migration):
    dependencies = [("matching", "0065_persistent_chat_sessions")]
    operations = [migrations.RunPython(link, migrations.RunPython.noop)]
