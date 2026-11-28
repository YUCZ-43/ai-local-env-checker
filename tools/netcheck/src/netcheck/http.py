from __future__ import annotations

import requests

USER_AGENT = "netcheck/0.1 (read-only diagnostic)"


class HttpClient:
    """GET-only client. Environment proxy variables are ignored unless passed in."""

    def __init__(self, timeout: float = 5.0) -> None:
        self.timeout = timeout
        self._cache: dict[tuple[str, str], tuple[int, str]] = {}

    def get(
        self,
        url: str,
        *,
        proxies: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> tuple[int, str]:
        proxy_key = ""
        if proxies:
            proxy_key = proxies.get("https") or proxies.get("http") or ""
        cache_key = (url, proxy_key)
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached
        session = requests.Session()
        session.trust_env = False
        response = session.get(
            url,
            timeout=self.timeout if timeout is None else timeout,
            proxies=proxies or {},
            headers={"User-Agent": USER_AGENT, **(headers or {})},
            allow_redirects=True,
        )
        text = response.text[:20000]
        result = (response.status_code, text)
        if response.status_code == 200:
            self._cache[cache_key] = result
        return result
