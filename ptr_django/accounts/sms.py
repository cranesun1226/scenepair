"""SENS 단문 인증 발송. 제공자 응답·번호·코드는 로그에 기록하지 않는다."""

import base64
import hashlib
import hmac
import re
import time
from urllib.parse import quote

import requests
from django.conf import settings
from django.views.decorators.debug import sensitive_variables


def configured():
    return bool(
        settings.SMS_ENABLED
        and settings.SENS_ACCESS_KEY
        and settings.SENS_SECRET_KEY
        and settings.SENS_SERVICE_ID
        and re.fullmatch(r"\d{8,11}", settings.SENS_SENDER_NUMBER)
    )


@sensitive_variables()
def send_code(phone, code):
    if (
        not configured()
        or not re.fullmatch(r"\+8210\d{8}", phone)
        or not re.fullmatch(r"\d{6}", code)
    ):
        return False
    path = "/sms/v2/services/" + quote(settings.SENS_SERVICE_ID, safe=":") + "/messages"
    timestamp = str(int(time.time() * 1000))
    message = f"POST {path}\n{timestamp}\n{settings.SENS_ACCESS_KEY}"
    signature = base64.b64encode(
        hmac.new(settings.SENS_SECRET_KEY.encode(), message.encode(), hashlib.sha256).digest()
    ).decode()
    try:
        response = requests.post(
            "https://sens.apigw.ntruss.com" + path,
            headers={
                "x-ncp-apigw-timestamp": timestamp,
                "x-ncp-iam-access-key": settings.SENS_ACCESS_KEY,
                "x-ncp-apigw-signature-v2": signature,
            },
            json={
                "type": "SMS",
                "contentType": "COMM",
                "countryCode": "82",
                "from": settings.SENS_SENDER_NUMBER,
                "content": f"[포투런] 인증번호 {code} (5분 이내 입력)",
                "messages": [{"to": "0" + phone[3:]}],
            },
            timeout=10,
            allow_redirects=False,
        )
        result = response.json()
        return (
            response.status_code == 202
            and isinstance(result, dict)
            and result.get("statusCode") == "202"
            and bool(result.get("requestId"))
        )
    except (requests.RequestException, ValueError):
        return False
