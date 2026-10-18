"""Bounded opt-in synthetic evaluation. Never writes or retries a user review."""

import copy
import hashlib
import json
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from video_reviews import media, pipeline, provider
from video_reviews.errors import ReviewError
from video_reviews.evaluation.fixtures import silent_overlay
from video_reviews.evaluation.scoring import score
from video_reviews.guidelines import materialize_requirements
from video_reviews.models import VideoReview
from video_reviews.prompts import GUIDELINE_AUDIT_PROMPT, PLAN_PROMPT, PROMPT_VERSION, REPORT_PROMPT
from video_reviews.storage import directory


def sampling_probe():
    # A brief, small visual element changes too little of the screen for scene=0.3.
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        media.ffmpeg(
            "-f",
            "lavfi",
            "-i",
            "color=c=black:s=320x180:r=10:d=12",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=12",
            "-vf",
            "drawbox=x=10:y=10:w=60:h=20:color=white:t=fill:enable='between(t,1,2)'",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            root / "video.mp4",
        )
        review = SimpleNamespace(
            video_suffix=".mp4", duration=12, segments=[{"start": 0, "end": 12}]
        )
        frames = media.extract(review, root, root)
        times = [row["time"] for row in frames if row["scope"] == "ad"]
        return {
            "id": "brief-visual-element",
            "passed": any(1 <= t <= 2 for t in times),
            "event": [1, 2],
            "sample_times": times,
        }


class Command(BaseCommand):
    help = "합성 정답 기준으로 검수 품질을 평가합니다. 기본은 외부 호출 없는 미디어 검증입니다."

    def add_arguments(self, parser):
        parser.add_argument(
            "--live", action="store_true", help="실제 OpenAI 호출에 명시적으로 동의"
        )
        parser.add_argument(
            "--base-review", help="본인 소유 합성 QA 검수 UUID; 결과는 변경하지 않음"
        )
        parser.add_argument(
            "--cases", default=str(Path(__file__).resolve().parents[2] / "evaluation/cases.json")
        )
        parser.add_argument("--max-calls", type=int, default=24)
        parser.add_argument("--output", required=True, help="새 파일에만 기록; 비공개 평가 결과")

    def handle(self, *args, **options):
        cases = json.loads(Path(options["cases"]).read_text())
        estimated_calls = sum(2 if case["stage"] == "plan" else 1 for case in cases)
        if not 1 <= options["max_calls"] <= 40 or estimated_calls > options["max_calls"]:
            raise CommandError(
                "명시한 호출 상한은 1~40이고 감사 단계를 포함한 예상 호출 수 이상이어야 합니다."
            )
        base = None
        if options["live"]:
            if not settings.VIDEO_REVIEW_OPENAI_API_KEY:
                raise CommandError("검수 전용 API 키가 필요합니다.")
            if not options["base_review"]:
                raise CommandError("실제 호출은 합성 QA 자료의 --base-review가 필요합니다.")
            base = VideoReview.objects.get(pk=options["base_review"])
            if not settings.DEBUG or not base.owner.username.startswith("qa-local-"):
                raise CommandError("실제 평가는 격리한 로컬 합성 QA 계정에서만 가능합니다.")
            if not base.frames or not base.transcript or not base.segments:
                raise CommandError("합성 QA 검수에 자막·확정 구간·프레임이 필요합니다.")
        # Exclusive creation protects prior receipts. Results can contain private input-derived text.
        output = Path(options["output"])
        try:
            fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError as exc:
            raise CommandError("기존 평가 결과를 덮어쓰지 않습니다.") from exc
        result = {
            "prompt_version": PROMPT_VERSION,
            "prompt_sha256": hashlib.sha256(
                (PLAN_PROMPT + GUIDELINE_AUDIT_PROMPT + REPORT_PROMPT).encode()
            ).hexdigest(),
            "prompt_hashes": {
                name: hashlib.sha256(prompt.encode()).hexdigest()
                for name, prompt in {
                    "plan": PLAN_PROMPT,
                    "audit": GUIDELINE_AUDIT_PROMPT,
                    "report": REPORT_PROMPT,
                }.items()
            },
            "cases_sha256": hashlib.sha256(Path(options["cases"]).read_bytes()).hexdigest(),
            "configured_model": settings.VIDEO_REVIEW_MODEL,
            "base_review": str(base.id) if base else None,
            "source_sha256": {
                name: hashlib.sha256(
                    (Path(__file__).resolve().parents[2] / name).read_bytes()
                ).hexdigest()
                for name in [
                    "pipeline.py",
                    "provider.py",
                    "media.py",
                    "guidelines.py",
                    "prompts.py",
                    "evaluation/fixtures.py",
                ]
            },
            "live": options["live"],
            "calls": 0,
            "cases": [],
        }
        with os.fdopen(fd, "w") as target:

            def save():
                target.seek(0)
                json.dump(result, target, ensure_ascii=False, indent=2)
                target.truncate()
                target.flush()
                os.fsync(target.fileno())

            save()
            try:
                result["media_probe"] = sampling_probe()
                save()
                if options["live"]:
                    for case in cases:
                        row = {"id": case["id"], "stage": case["stage"]}
                        # This command never retries a paid request.
                        result["cases"].append(row)
                        save()
                        try:
                            with tempfile.TemporaryDirectory(dir=directory(base.id)) as temp:
                                review = copy.copy(base)
                                review.guideline_text = case["input"]["guideline"]
                                if case.get("fixture") in {"silent-overlay", "no-ad"}:
                                    root = Path(temp)
                                    silent_overlay(root, product=case["fixture"] != "no-ad")
                                    review.duration = 8
                                    review.video_suffix = ".mp4"
                                    review.transcript = [
                                        {"start": 0, "end": 8, "text": "A daily vlog."}
                                    ]
                                    review.segments = [{"start": 2, "end": 6}]
                                    if case["stage"] == "plan":
                                        review.frames = media.overview(review, root, root)
                                    else:
                                        review.frames = media.extract(review, root, root)
                                    for frame in review.frames:
                                        frame["file"] = str(
                                            (root / frame["file"]).relative_to(directory(base.id))
                                        )
                                    row["sample_times"] = [frame["time"] for frame in review.frames]
                                elif case["stage"] in {"plan", "audit"}:
                                    review.duration = case["input"]["duration"]
                                    review.transcript = case["input"]["transcript"]
                                    review.frames = []
                                result["calls"] += 1
                                save()
                                if case["stage"] == "audit":

                                    def record_semantic(response, receipt):
                                        row.update(audit_observed=response, audit_receipt=receipt)
                                        save()

                                    observed = pipeline.audit_plan(
                                        {"requirements": [], "segments": []},
                                        review,
                                        record_semantic,
                                    )
                                    receipt = row["audit_receipt"]
                                elif case["stage"] == "plan":
                                    observed, receipt = provider.structured(
                                        PLAN_PROMPT,
                                        pipeline.plan_payload(review),
                                        provider.PLAN,
                                        review=review if review.frames else None,
                                    )
                                    row.update(observed=observed, receipt=receipt)
                                    save()
                                    observed = {
                                        **observed,
                                        "requirements": materialize_requirements(
                                            observed["requirements"], review.guideline_text
                                        ),
                                    }
                                    pipeline.validate_plan(observed, review, complete=False)
                                    observed = pipeline.ground_visual_plan(
                                        observed, review.frames, review.duration, review.transcript
                                    )
                                    # Persist the second dispatch before paying, just like the first.
                                    result["calls"] += 1
                                    save()

                                    def record_audit(response, receipt):
                                        row.update(audit_observed=response, audit_receipt=receipt)
                                        save()

                                    observed = pipeline.audit_plan(observed, review, record_audit)
                                else:
                                    review.requirements = case["input"]["requirements"]
                                    observed, receipt = provider.structured(
                                        REPORT_PROMPT,
                                        pipeline.report_payload(review),
                                        provider.report_schema(review),
                                        review=review,
                                    )
                                    row.update(observed=observed, receipt=receipt)
                                    save()
                                    observed = pipeline.validate_report(
                                        provider.normalize_report(observed, review), review
                                    )
                            row.update(score(case, observed), observed=observed, receipt=receipt)
                        except ReviewError as exc:
                            row.update(passed=False, error=exc.code)
                            if exc.code in {"AI_CONFIGURATION_ERROR", "AI_QUOTA_EXCEEDED"}:
                                raise
                        save()
                result["passed"] = (
                    bool(options["live"])
                    and result["media_probe"]["passed"]
                    and all(row.get("passed", False) for row in result["cases"])
                    and len(result["cases"]) == len(cases)
                )
            except Exception:
                result["passed"] = False
                save()
                raise
            save()
        for row in [result["media_probe"], *result["cases"]]:
            self.stdout.write(f"{row['id']}: {'PASS' if row.get('passed') else 'FAIL'}")
        self.stdout.write(f"Actual API calls: {result['calls']}; results saved privately.")
        if not result["passed"]:
            raise CommandError(
                "품질 기준 미충족 또는 모델 미평가: 일반 공개 배포 근거로 사용할 수 없습니다."
            )
