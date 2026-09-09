from django.utils import timezone

from accounts.models import ConsentAcceptance, ConsentDocument


def current_consent_documents():
    now = timezone.now()
    documents = []
    for key in ConsentDocument.Key.values:
        document = (
            ConsentDocument.objects.filter(key=key, effective_at__lte=now)
            .order_by("-effective_at", "-created_at")
            .first()
        )
        if document:
            documents.append(document)
    return documents


def has_current_consents(user):
    required_ids = [document.id for document in current_consent_documents() if document.requires_acceptance]
    if not required_ids:
        return False
    accepted = ConsentAcceptance.objects.filter(
        user=user, document_id__in=required_ids
    ).values_list("document_id", flat=True)
    return set(accepted) == set(required_ids)
