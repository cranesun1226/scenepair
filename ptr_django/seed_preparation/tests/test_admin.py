from html.parser import HTMLParser

from django.contrib.auth.models import Group, User
from django.test import Client
from django.urls import reverse

from seed_enrollment.tests.test_flow import SeedEnrollmentTestCase
from seed_preparation.models import SeedCohort, SeedReview


class DecisionFormParser(HTMLParser):
    depth = 0
    nested = False
    action = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "form":
            self.depth += 1
            self.nested = self.nested or self.depth > 1
        if tag == "input" and attrs.get("value") == "결정 저장":
            self.action = attrs.get("formaction")

    def handle_endtag(self, tag):
        if tag == "form":
            self.depth -= 1


class SeedReviewAdminTests(SeedEnrollmentTestCase):
    def test_decision_button_submits_review_with_csrf(self):
        operator = User.objects.create_user("seed-admin-operator", is_staff=True)
        operator.groups.add(Group.objects.get_or_create(name="seed_reviewer")[0])
        client = Client(enforce_csrf_checks=True)
        client.force_login(operator)
        review = SeedReview.objects.get(kind="product", status="pending", preparation__advertiser=self.advertiser)
        page = client.get(reverse("admin:seed_preparation_seedreview_change", args=[review.id]))
        parser = DecisionFormParser()
        parser.feed(page.content.decode())
        self.assertFalse(parser.nested)
        self.assertEqual(parser.action, reverse("admin:seed-review-decision", args=[review.id]))
        cohort = SeedCohort.objects.get(slug="solo-content-demo")
        response = client.post(parser.action, {
            "csrfmiddlewaretoken": client.cookies["csrftoken"].value,
            "expected_lock_version": review.preparation.lock_version,
            "subject_hash": review.subject_hash, "decision": "approve",
            "checklist": '{"landing":true,"category":true,"evidence":true,"comparability":true}',
            "cohort": cohort.id, "cohort_version": cohort.version,
            "public_reason": "제품 정보와 고객 및 비교 기준을 확인했습니다.",
        })
        self.assertEqual(response.status_code, 302)
        review.refresh_from_db()
        self.assertEqual(review.status, "approved")
