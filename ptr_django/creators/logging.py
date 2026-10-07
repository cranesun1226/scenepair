"""Django 쿼리와 ASGI 접근 로그의 요청 원문을 보호한다."""

import logging
import re

from config.admin_route import is_admin_path


class RemoveQueryString(logging.Filter):
    def filter(self, record):
        if record.name == "uvicorn.access":
            arguments = record.args
            if (
                isinstance(arguments, tuple)
                and len(arguments) == 5
                and type(arguments[4]) is int
                and 100 <= arguments[4] <= 599
            ):
                method = arguments[1] if isinstance(arguments[1], str) else "OTHER"
                if method not in {
                    "GET",
                    "POST",
                    "PUT",
                    "PATCH",
                    "DELETE",
                    "HEAD",
                    "OPTIONS",
                    "TRACE",
                    "CONNECT",
                }:
                    method = "OTHER"
                record.msg = "%s %d"
                record.args = (method, arguments[4])
            else:
                record.msg = "ASGI request"
                record.args = ()
            record.exc_info = None
            record.exc_text = None
            return True
        request = getattr(record, "request", None)
        if request is not None and is_admin_path(getattr(request, "path", "")):
            record.msg = "Admin request failed"
            record.args = ()
            record.exc_info = None
            record.exc_text = None
        if isinstance(record.args, tuple):
            record.args = tuple(
                re.sub(r"([A-Z]+ /[^\s?]*)\?[^\s]+", r"\1?[REDACTED]", value)
                if isinstance(value, str)
                else value
                for value in record.args
            )
        return True
