"""メールの送信（FR-PRT-17）。Azure Communication Services のメールを、ポータルのマネージド ID で
送る。

差出人は、Azure が管理するドメインのアドレス（`DoNotReply@<…>.azurecomm.net`）。
送れるのは、サブスクリプションごとに 1 分に 5 通、1 時間に 10 通まで（引き上げられない）。
送る間を空け、上限に当たったら、Azure が返す待ち時間だけ待って送り直す。
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass

import httpx

from alzkit.arm import AccessToken, TokenCredential
from alzportal.i18n import t

MAIL_SCOPE = "https://communication.azure.com/.default"
MAIL_API = "2025-09-01"
# 1 分に 5 通の上限に当たらないよう、1 通ごとに空ける時間（秒）。
INTERVAL = 13.0
# 上限に当たったときに、Azure が待ち時間を返さなかったら待つ時間（秒）。
DEFAULT_WAIT = 60.0


class MailError(Exception):
    pass


@dataclass(frozen=True)
class Message:
    to: str
    subject: str
    text: str
    html: str


class Mail:
    def __init__(
        self,
        endpoint: str,
        sender: str,
        credential: TokenCredential,
        *,
        transport: httpx.BaseTransport | None = None,
        interval: float = INTERVAL,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.sender = sender
        self._credential = credential
        self._http = httpx.Client(base_url=endpoint, transport=transport, timeout=30)
        self._interval = interval
        self._sleep = sleep
        self._clock = clock
        self._last: float | None = None
        self._token: AccessToken | None = None

    def send(self, message: Message, *, deadline: float | None = None) -> str:
        """1 通送る。Azure が受け付けた番号を返す。

        `deadline`（`clock` の値）までに送れなければ、`MailError`。
        """
        # 送り直しても 2 通にならないよう、同じ番号で送る。
        operation = str(uuid.uuid4())
        body = {
            "senderAddress": self.sender,
            "recipients": {"to": [{"address": message.to}]},
            "content": {
                "subject": message.subject,
                "plainText": message.text,
                "html": message.html,
            },
            # 開封の記録は取らない。
            "userEngagementTrackingDisabled": True,
        }
        wait = 0.0 if self._last is None else self._interval - (self._clock() - self._last)
        while True:
            if wait > 0:
                if deadline is not None and self._clock() + wait > deadline:
                    raise MailError(
                        t(
                            "送れる数の上限に達しました。時間をおいて送ってください。",
                            "The limit on the number of emails was reached. Send later.",
                        )
                    )
                self._sleep(wait)
            response = self._http.post(
                "/emails:send",
                params={"api-version": MAIL_API},
                headers={"Authorization": f"Bearer {self._bearer()}", "Operation-Id": operation},
                json=body,
            )
            self._last = self._clock()
            if response.status_code == 202:
                return str(response.json().get("id", operation))
            if response.status_code != 429:
                raise MailError(_reason(response))
            wait = float(response.headers.get("retry-after", DEFAULT_WAIT))

    def _bearer(self) -> str:
        # 期限の 5 分前に取り直す。
        if self._token is None or self._token.expires_on - time.time() < 300:
            self._token = self._credential.get_token(MAIL_SCOPE)
        return self._token.token


def _reason(response: httpx.Response) -> str:
    """失敗の理由。宛先や本文は入れない。"""
    try:
        code = response.json()["error"]["code"]
    except (ValueError, KeyError, TypeError):
        code = ""
    return t(
        f"メールを送れませんでした（{response.status_code} {code}）".replace(" ）", "）"),
        f"Could not send the email ({response.status_code} {code})".replace(" )", ")"),
    )
