import copy
import json
from types import SimpleNamespace
from unittest.mock import Mock

from django.test import SimpleTestCase, override_settings
from pydantic import ValidationError

from creative_agent.schemas import DestinationV1
from creative_agent.services.openai_client import OpenAICreativeProvider, ProviderError
from creative_agent.tests.test_pipeline import FakeProvider


@override_settings(OPENAI_API_KEY="test-key", AI_CREATIVE_PRICE_TABLE_VERSION="test")
class OpenAIRequestSchemaTests(SimpleTestCase):
    def provider(self, output):
        client = Mock()
        client.responses.create.return_value = SimpleNamespace(output_text=output)
        return OpenAICreativeProvider(client=client), client

    def assert_strict_contract(self, root):
        """외부 API가 요구하는 필수 필드와 루트 기준 참조를 검사한다."""
        def visit(node):
            if isinstance(node, list):
                for child in node:
                    visit(child)
            elif isinstance(node, dict):
                if node.get("type") == "object":
                    self.assertEqual(set(node.get("required", [])), set(node.get("properties", {})))
                    self.assertIs(node.get("additionalProperties"), False)
                if "$ref" in node:
                    resolved = root
                    for key in node["$ref"].removeprefix("#/").split("/"):
                        self.assertIn(key, resolved, node["$ref"])
                        resolved = resolved[key]
                self.assertNotEqual(node.get("format"), "uri")
                for child in node.values():
                    visit(child)
        visit(root)

    def test_analysis_request_meets_strict_schema_contract(self):
        result = self.analysis()
        result.update({"schema_version": 3, "provider_name": "예시 제공자",
                       "provider_name_source_ids": [], "support_evidence": [],
                       "competitive_profile": {"target_customer": "작은 팀", "problem": "업무 분산", "purchase_context": "업무 정리", "conversion_difficulty": "medium"},
                       "cohort_candidates": [], "comparison_evidence": [], "policy_flags": []})
        provider, client = self.provider(json.dumps(result))
        provider.analyze_seed(sources=[], manual_input={}, asset_ids=[], cohorts=[])
        self.assert_strict_contract(client.responses.create.call_args.kwargs["text"]["format"]["schema"])

    def test_plan_schema_resolves_references_from_response_root(self):
        provider, client = self.provider('{"creatives": []}')
        provider.plan(analysis={}, destination={}, count=1)
        schema = client.responses.create.call_args.kwargs["text"]["format"]["schema"]
        self.assert_strict_contract(schema)
        self.assertEqual(schema["properties"]["creatives"]["maxItems"], 1)

    def analysis(self):
        return FakeProvider().analyze(sources=[{"source_id": "source-1"}],
                                      manual_input={"product_name": "예시 제품", "description": "업무를 정리하는 서비스"}, asset_ids=[])

    def test_destination_still_rejects_invalid_url_after_schema_conversion(self):
        with self.assertRaises(ValidationError):
            DestinationV1.model_validate({"mode": "direct_product", "url": "not-a-url"})

    def test_invalid_claim_reference_is_repaired_once(self):
        valid = self.analysis()
        invalid = copy.deepcopy(valid)
        invalid["audience_hypotheses"][0]["basis_claim_ids"] = ["c999"]
        provider, client = self.provider("")
        client.responses.create.side_effect = [SimpleNamespace(output_text=json.dumps(value)) for value in (invalid, valid)]
        result = provider.analyze(sources=[], manual_input={}, asset_ids=[])
        self.assertEqual(result, valid)
        self.assertEqual(client.responses.create.call_count, 2)
        self.assertTrue(all(call.kwargs["timeout"] == 120 for call in client.responses.create.call_args_list))

    def test_repeated_invalid_output_stops_without_unbounded_calls(self):
        invalid = self.analysis()
        invalid["audience_hypotheses"][0]["basis_claim_ids"] = ["c999"]
        provider, client = self.provider(json.dumps(invalid))
        with self.assertRaisesMessage(ProviderError, "AI_OUTPUT_INVALID"):
            provider.analyze(sources=[], manual_input={}, asset_ids=[])
        self.assertEqual(client.responses.create.call_count, 2)
