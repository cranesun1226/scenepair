import copy
import tempfile
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from . import batching, media, pipeline, provider
from .errors import ReviewError
from .guidelines import check_coverage, materialize_audit, source_units


class BatchReviewTests(SimpleTestCase):
    @override_settings(VIDEO_REVIEW_MODEL="gpt-6-luna")
    def test_paid_cache_is_separated_by_model_and_reasoning_options(self):
        review = SimpleNamespace(id=uuid.uuid4())
        key = batching.fingerprint(review, "prompt", {}, [])
        with patch(
            "video_reviews.provider.request_options",
            return_value={"reasoning": {"effort": "medium"}},
        ):
            self.assertNotEqual(key, batching.fingerprint(review, "prompt", {}, []))
        with override_settings(VIDEO_REVIEW_MODEL="gpt-4.1"):
            self.assertNotEqual(key, batching.fingerprint(review, "prompt", {}, []))

    def combine(self, results, review, states=None, transform=None):
        def model(prompt, payload, schema):
            findings = {}
            for key, observations in payload["observations"].items():
                value = {k: v for k, v in observations[0].items() if k != "id"}
                value.update(
                    state=(states or {}).get(key, value["state"]),
                    observation_ids={r["id"]: True for r in observations},
                    frame_ids=sorted({i for r in observations for i in r["frame_ids"]}),
                    transcript_indices=sorted(
                        {i for r in observations for i in r["transcript_indices"]}
                    ),
                )
                if transform:
                    transform(key, value, observations)
                findings[key] = value
            return {"findings": findings}, {"request_id": "synthetic-synthesis"}

        return batching.combine_reports(results, review, model, {})[0]

    def test_batches_use_original_time_even_when_context_ids_were_appended(self):
        frames = [{"id": 0, "time": 20}, {"id": 1, "time": 30}, {"id": 99, "time": 0.1}]
        self.assertEqual([f["id"] for f in batching.image_batches(frames)[0]], [99, 0, 1])

    def test_positive_observations_survive_an_uncertain_final_decision(self):
        review, results = self.reports()
        results[1][0]["checklist"]["R1"]["assessment"] = "TM observed in one scene"
        final = provider.normalize_report(
            self.combine(results, review, {"R1": "uncertain"}), review
        )
        finding = final["checklist"][0]
        self.assertEqual(finding["state"], "uncertain")
        self.assertTrue(any("TM observed" in r["evidence"] for r in finding["observed_evidence"]))

    def test_synthesis_checkpoints_are_reused_without_another_model_request(self):
        review = SimpleNamespace(id=uuid.uuid4(), proposal={})
        schema = provider.obj(result=provider.TEXT)

        def save(row, key, raw, receipt):
            row.proposal.setdefault("batch_cache", {})[key] = {"raw": raw, "receipt": receipt}

        with (
            patch("video_reviews.pipeline.batch_save", side_effect=save),
            patch(
                "video_reviews.provider.structured",
                return_value=({"result": "decision"}, {"request_id": "saved"}),
            ) as model,
        ):
            pipeline.cached_response(review, "synthesis", "prompt", {"observations": [1]}, schema)
            pipeline.cached_response(review, "synthesis", "prompt", {"observations": [1]}, schema)
            self.assertEqual(model.call_count, 1)
            pipeline.cached_response(review, "synthesis", "prompt", {"observations": [2]}, schema)
            self.assertEqual(model.call_count, 2)

    def test_every_image_is_preserved_with_neighbors_across_more_than_64_images(self):
        frames = [{"id": i, "time": i / 4} for i in range(137)]
        groups = batching.image_batches(frames)
        self.assertEqual({f["id"] for g in groups for f in g}, set(range(137)))
        self.assertLessEqual(max(map(len, groups)), 50)
        self.assertTrue({47, 48} <= {f["id"] for f in groups[0]})
        self.assertTrue({47, 48} <= {f["id"] for f in groups[1]})

    def reports(self):
        review = SimpleNamespace(
            requirements=[{"id": "R1"}],
            transcript=[],
            segments=[{"start": 0, "end": 40}],
            duration=40,
            frames=[{"id": i, "time": i / 4, "scope": "ad"} for i in range(137)],
        )
        results = []
        for group in batching.image_batches(review.frames):
            item = {
                "state": "met",
                "assessment": "observed",
                "evidence_kind": "observed",
                "frame_ids": [group[0]["id"]],
                "transcript_indices": [],
                "suggestion": "",
            }
            raw = {
                "summary": "observed",
                "checklist": {"R1": copy.deepcopy(item)},
                "shots": {
                    f"F{f['id']}": {"state": "met", "observation": "observed", "suggestion": ""}
                    for f in group
                },
                "checks": {
                    k: {**copy.deepcopy(item), "source_ids": []}
                    for k in ["flow", "disclosure", "claims", "rights", "safety", "sector"]
                },
            }
            results.append((raw, group))
        return review, results

    def test_late_issue_and_uncertainty_survive_merge_and_all_shots_are_present(self):
        review, results = self.reports()
        results[-1][0]["checklist"]["R1"].update(
            state="issue",
            frame_ids=[120],
            assessment="late forbidden claim",
            suggestion="remove claim",
        )
        results[1][0]["checks"]["claims"].update(state="uncertain", suggestion="verify")
        merged = self.combine(results, review, {"R1": "issue", "claims": "uncertain"})
        self.assertEqual(len(merged["shots"]), 137)
        self.assertEqual(merged["checklist"]["R1"]["state"], "issue")
        self.assertIn(120, merged["checklist"]["R1"]["frame_ids"])
        self.assertEqual(merged["checks"]["claims"]["state"], "uncertain")
        provider.normalize_report(merged, review)

    def test_cross_batch_evidence_reference_is_rejected(self):
        review, results = self.reports()
        results[0][0]["checklist"]["R1"]["frame_ids"] = [120]
        with self.assertRaisesMessage(ReviewError, "INVALID_EVIDENCE_REFERENCE"):
            self.combine(results, review)

    def test_partial_not_found_cannot_become_a_full_video_absence_issue(self):
        review, results = self.reports()
        results[0][0]["checklist"]["R1"].update(
            state="issue", evidence_kind="not_found", frame_ids=[], suggestion="check other groups"
        )
        self.assertEqual(
            self.combine(results, review, {"R1": "uncertain"})["checklist"]["R1"]["state"],
            "uncertain",
        )

    def test_missing_shot_suggestion_is_rejected_not_rewritten_by_keywords(self):
        review, results = self.reports()
        results[0][0]["shots"]["F12"].update(
            state="uncertain", observation="same scene", suggestion=""
        )
        with self.assertRaisesMessage(ReviewError, "INVALID_AI_RESULT"):
            self.combine(results, review)

    def test_model_can_reconcile_presence_and_preserves_other_observations(self):
        review, results = self.reports()
        results[0][0]["checklist"]["R1"].update(
            state="uncertain",
            evidence_kind="not_found",
            frame_ids=[],
            suggestion="check other images",
        )

        def observed(key, value, observations):
            if key == "R1":
                value["evidence_kind"] = "observed"

        merged = self.combine(results, review, {"R1": "met"}, transform=observed)
        final = provider.normalize_report(merged, review)
        self.assertEqual(final["checklist"][0]["state"], "met")
        self.assertTrue(final["checklist"][0]["observed_evidence"])

    def test_synthesis_cannot_ignore_direct_issue_or_invent_evidence(self):
        review, results = self.reports()
        results[-1][0]["checklist"]["R1"].update(state="issue", suggestion="remove")

        def omit_issue(key, value, observations):
            if key == "R1":
                value["observation_ids"] = {
                    r["id"]: r["id"] == observations[0]["id"] for r in observations
                }

        with self.assertRaisesMessage(ReviewError, "INVALID_AI_RESULT"):
            self.combine(results, review, transform=omit_issue)

        def invent(key, value, observations):
            if key == "R1":
                value["frame_ids"] = [136]

        with self.assertRaises(ReviewError):
            self.combine(results, review, transform=invent)

    def test_synthesis_schema_restricts_each_findings_evidence(self):
        review, results = self.reports()
        results[0][0]["checks"]["claims"]["frame_ids"] = [1]

        def decide(prompt, payload, schema):
            properties = schema["properties"]["findings"]["properties"]
            claims = properties["claims"]["properties"]
            self.assertIn(1, claims["frame_ids"]["items"]["enum"])
            self.assertNotIn(0, claims["frame_ids"]["items"]["enum"])
            self.assertEqual(claims["transcript_indices"]["maxItems"], 0)
            raise RuntimeError("schema checked before any API call")

        with self.assertRaisesMessage(RuntimeError, "schema checked"):
            batching.combine_reports(results, review, decide, {})

    def test_unsupported_met_cannot_borrow_another_batchs_valid_evidence(self):
        review, results = self.reports()
        results[0][0]["checklist"]["R1"]["frame_ids"] = []
        self.assertEqual(self.combine(results, review)["checklist"]["R1"]["state"], "uncertain")

    def test_paid_batches_survive_later_failure_and_input_change_invalidates_cache(self):
        with (
            tempfile.TemporaryDirectory() as temp,
            override_settings(VIDEO_REVIEW_ROOT=temp, VIDEO_REVIEW_MODEL="gpt-4.1"),
        ):
            review = SimpleNamespace(id=uuid.uuid4(), proposal={})
            root = Path(temp) / str(review.id)
            root.mkdir()
            frames = [
                {"id": i, "time": i / 4, "scope": "overview", "file": f"{i}.jpg"}
                for i in range(137)
            ]
            for frame in frames:
                (root / frame["file"]).write_bytes(b"synthetic image fingerprint")

            def save(key, raw, receipt):
                review.proposal.setdefault("batch_cache", {})[key] = {
                    "raw": raw,
                    "receipt": receipt,
                }

            def respond(*args, **kwargs):
                return {
                    "requirements": [],
                    "segments": [],
                    "reason": "candidate",
                    "transcript_ad_indices": [],
                    "visual_observations": [
                        {"frame_id": f["id"], "related": False} for f in kwargs["frames"]
                    ],
                }, {"request_id": "synthetic"}

            count = 0

            def fail_later(*args, **kwargs):
                nonlocal count
                count += 1
                if count == 2:
                    raise ReviewError("AI_UNAVAILABLE")
                return respond(*args, **kwargs)

            def call():
                return batching.call_batches(
                    review, "plan", "prompt", {}, frames, lambda group: provider.PLAN, save
                )

            with patch("video_reviews.provider.structured", side_effect=fail_later):
                with self.assertRaisesMessage(ReviewError, "AI_UNAVAILABLE"):
                    call()
            self.assertEqual(len(review.proposal["batch_cache"]), 1)
            with patch("video_reviews.provider.structured", side_effect=respond) as model:
                results, _ = call()
                self.assertEqual(model.call_count, 2)
                self.assertEqual(len(batching.combine_plans(results)["visual_observations"]), 137)
                call()
                self.assertEqual(model.call_count, 2)
                (root / "0.jpg").write_bytes(b"changed actual input")
                call()
                self.assertEqual(model.call_count, 3)

    def test_duration_evidence_extension_reuses_paid_image_observations(self):
        review, originals = self.reports()
        review.id, review.proposal = uuid.uuid4(), {}
        with tempfile.TemporaryDirectory() as temp, override_settings(VIDEO_REVIEW_ROOT=temp):
            root = Path(temp) / str(review.id)
            root.mkdir()
            for frame in review.frames:
                frame["file"] = f"{frame['id']}.jpg"
                (root / frame["file"]).write_bytes(b"synthetic fingerprint")

            def schema(group, previous=False):
                value = provider.report_schema(
                    SimpleNamespace(frames=group, requirements=review.requirements, transcript=[])
                )
                if previous:
                    for category in ("checklist", "checks"):
                        for finding in value["properties"][category]["properties"].values():
                            finding["properties"]["evidence_kind"] = {
                                "type": "string",
                                "enum": ["observed", "not_found", "unverifiable"],
                            }
                return value

            def save(key, raw, receipt):
                review.proposal.setdefault("batch_cache", {})[key] = {
                    "raw": raw,
                    "receipt": receipt,
                }

            with patch(
                "video_reviews.provider.structured",
                side_effect=[(raw, {"request_id": str(i)}) for i, (raw, _) in enumerate(originals)],
            ):
                batching.call_batches(
                    review,
                    "review",
                    batching.REPORT_PROMPT_WITHOUT_DURATION,
                    {},
                    review.frames,
                    lambda group: schema(group, previous=True),
                    save,
                )
            with patch("video_reviews.provider.structured") as model:
                results, receipt = batching.call_batches(
                    review, "review", batching.REPORT_PROMPT, {}, review.frames, schema, save
                )
                model.assert_not_called()
                self.assertEqual(results, originals)
                self.assertTrue(all(r["schema_migrated"] for r in receipt["batches"]))

    def test_external_rights_uncertainty_cannot_become_a_violation_finding(self):
        review, results = self.reports()
        review.guideline_text = "제품명 표시"
        review.proposal = {}
        review.requirements = [
            {"id": "R1", "quote": review.guideline_text, "requirement": "제품명 표시"}
        ]
        results[0][0]["checks"]["rights"].update(
            state="issue", assessment="permission document missing", suggestion="verify license"
        )
        report = provider.normalize_report(self.combine(results, review), review)
        final = pipeline.validate_report(report, review)
        rights = next(r for r in final["checks"] if r["category"] == "rights")
        self.assertEqual(rights["state"], "uncertain")
        self.assertIn("확정할 수 없습니다", rights["evidence"])

    def test_required_image_keys_reuse_only_complete_legacy_batches(self):
        from .prompts import BATCH_PROMPT

        with (
            tempfile.TemporaryDirectory() as temp,
            override_settings(VIDEO_REVIEW_ROOT=temp, VIDEO_REVIEW_MODEL="gpt-4.1"),
        ):
            review = SimpleNamespace(id=uuid.uuid4(), proposal={"batch_cache": {}})
            root = Path(temp) / str(review.id)
            root.mkdir()
            frames = [
                {"id": i, "time": i / 4, "scope": "overview", "file": f"{i}.jpg"}
                for i in range(137)
            ]
            for f in frames:
                (root / f["file"]).write_bytes(b"synthetic fingerprint")
            groups = batching.image_batches(frames)
            for i, group in enumerate(groups):
                data = {"batch_index": i + 1, "batch_count": len(groups)}
                key = "plan:" + batching.fingerprint(review, "prompt" + BATCH_PROMPT, data, group)
                observations = [{"frame_id": f["id"], "related": False} for f in group]
                if i == 1:
                    observations.pop()  # Paid legacy output omitted an image; never invent its label.
                raw = {
                    "requirements": [],
                    "segments": [],
                    "reason": "candidate",
                    "transcript_ad_indices": [],
                    "visual_observations": observations,
                }
                review.proposal["batch_cache"][key] = {
                    "raw": raw,
                    "receipt": {"request_id": f"old-{i}"},
                }

            def save(key, raw, receipt):
                review.proposal["batch_cache"][key] = {"raw": raw, "receipt": receipt}

            def respond(*args, **kwargs):
                return {
                    "requirements": [],
                    "segments": [],
                    "reason": "candidate",
                    "transcript_ad_indices": [],
                    "visual_observations": {f"F{f['id']}": False for f in kwargs["frames"]},
                }, {"request_id": "new-complete"}

            with patch("video_reviews.provider.structured", side_effect=respond) as model:
                results, _ = batching.call_batches(
                    review, "plan", "prompt", {}, frames, provider.plan_schema, save
                )
                self.assertEqual(model.call_count, 1)
                self.assertEqual(len(batching.combine_plans(results)["visual_observations"]), 137)
                raw = copy.deepcopy(results[0][0])
                raw["visual_observations"].pop("F0")
                with self.assertRaises(ReviewError):
                    provider.validate(raw, provider.plan_schema(groups[0]))

    def test_semantic_roles_and_applicability_are_model_outputs_with_full_source_coverage(self):
        text = "Logo size:\nThe logo must be at least 24px tall.\nPrint minimum 3/8 inch."
        units, _ = source_units(text)
        groups = {
            "S1": {"requirements": [], "context": "section heading"},
            "S2": {
                "requirements": [
                    {
                        "requirement": "at least 24px tall",
                        "condition": "screen use",
                        "applicability": "applies",
                        "applicability_reason": "screen video",
                        "verification_scope": "all_occurrences",
                    }
                ],
                "context": "",
            },
            "S3": {
                "requirements": [
                    {
                        "requirement": "3/8 inch",
                        "condition": "print use",
                        "applicability": "not_applicable",
                        "applicability_reason": "video only",
                        "verification_scope": "all_occurrences",
                    }
                ],
                "context": "",
            },
        }
        rows, contexts = materialize_audit(groups, text, with_context=True)
        self.assertEqual([r["applicability"] for r in rows], ["applies", "not_applicable"])
        self.assertEqual(check_coverage(rows, text, contexts)["context_units"], 1)
        self.assertEqual(rows[1]["condition"], "print use")
        groups.pop("S3")
        with self.assertRaisesMessage(ReviewError, "INCOMPLETE_GUIDELINE"):
            materialize_audit(groups, text)
        with self.assertRaisesMessage(ReviewError, "UNGROUNDED_GUIDELINE"):
            check_coverage([], text, [{**units[2], "reason": ""}])

    def test_real_moving_video_over_64_images_extracts_without_thinning(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            media.ffmpeg(
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=320x180:rate=4:duration=60",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440:duration=60",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                root / "video.mp4",
            )
            review = SimpleNamespace(
                duration=60, video_suffix=".mp4", segments=[{"start": 0, "end": 60}]
            )
            preview = media.overview(review, root, root)
            frames = media.extract(review, root, root)
            self.assertGreater(len(preview), 64)
            self.assertGreater(len(frames), 64)
            self.assertTrue(all((root / f["file"]).is_file() for f in preview + frames))
            self.assertTrue(any(f["time"] >= 59.5 for f in frames))
