"""공유 YouTube bucket에서 댓글에 실행 기회를 배분한다. 일일 한도를 가정하지 않는다."""

import time


class SourceScheduler:
    # uploads 한 단계가 보통 playlist/detail 2회를 사용한다. 실제 호출 수로 비율을 잡는다.
    COMMENT_SHARE = 3
    MAX_INTAKE_WAIT = 30

    def __init__(self, stats):
        self.last_comments = stats.get("youtube_comment_calls", 0)
        self.last_acquisition = stats.get("youtube_acquisition_calls", 0)
        self.debt = self.COMMENT_SHARE
        self.last_intake = time.monotonic()

    def acquisition_due(self, stats, *, sources_waiting, analysis_ready=False, blocked=False):
        comments = stats.get("youtube_comment_calls", 0)
        acquisition = stats.get("youtube_acquisition_calls", 0)
        self.debt += self.COMMENT_SHARE * (acquisition - self.last_acquisition)
        self.debt -= comments - self.last_comments
        self.last_comments, self.last_acquisition = comments, acquisition
        # 여유분을 무한히 쌓아 나중에 확보만 연속 실행하지 않는다.
        self.debt = max(0, self.debt)
        if blocked:
            return False
        due = (not analysis_ready and (not sources_waiting or self.debt == 0)) or (
            time.monotonic() - self.last_intake >= self.MAX_INTAKE_WAIT
        )
        if due:
            self.last_intake = time.monotonic()
        return due
