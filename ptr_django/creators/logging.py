"""개발 서버 접근 로그에서 OAuth 쿼리 문자열을 제거한다."""

import logging
import re


class RemoveQueryString(logging.Filter):
    def filter(self, record):
        if isinstance(record.args, tuple):
            record.args = tuple(
                re.sub(r"([A-Z]+ /[^\s?]*)\?[^\s]+", r"\1?[REDACTED]", value)
                if isinstance(value, str)
                else value
                for value in record.args
            )
        return True
