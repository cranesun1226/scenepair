"""운영 센터 경로와 경로에 의존하는 보안·분석 분기."""

ADMIN_PATH = "vhxnfjsqnwkehlwk!/"


def is_admin_path(path):
    prefix = "/" + ADMIN_PATH
    return path == prefix.rstrip("/") or path.startswith(prefix)
