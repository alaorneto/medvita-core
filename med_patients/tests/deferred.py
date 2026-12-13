"""The page as ``site.js`` leaves it (#311): each deferred region replaced by what its route answers."""

from __future__ import annotations

import re
from html import unescape
from typing import Any

REGION = re.compile(r'<div class="deferred-region" data-deferred-url="([^"]+)".*?</template></div>', re.S)


def loaded(client: Any, html: str) -> str:
    """``html`` with every deferred region filled by its fragment, asked as ``site.js`` asks (with the header)."""

    def fill(match: re.Match[str]) -> str:
        response = client.get(unescape(match.group(1)), headers={"X-Skeleton-Fragment": "1"})
        assert response.status_code == 200, (match.group(1), response.status_code)
        assert response["X-Skeleton-Fragment"] == "1"
        return response.content.decode()

    return REGION.sub(fill, html)
