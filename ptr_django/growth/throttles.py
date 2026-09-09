from rest_framework.throttling import AnonRateThrottle


class PublicThrottle(AnonRateThrottle):
    scope = "public"


class SubmissionThrottle(PublicThrottle):
    scope = "submission"
