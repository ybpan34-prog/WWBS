"""Use official release assets first and open fallback routes on demand."""

import http.client
import threading
import time
import urllib.request
from urllib.parse import urlsplit

from update_auth import open_update_request
from update_auth import is_github_api_url, update_request_headers


GITHUB_DOWNLOAD_HOSTS = {
    'github.com', 'api.github.com', 'release-assets.githubusercontent.com',
    'objects.githubusercontent.com',
}


class RangesUnavailable(RuntimeError):
    pass


def check_range(response, start, end, size):
    if (response.status != 206
            or response.headers.get('Content-Range') != f'bytes {start}-{end}/{size}'
            or response.headers.get('Content-Encoding', 'identity') != 'identity'):
        raise RangesUnavailable('服务器未正确响应分段范围')


def check_download_url(url):
    parsed = urlsplit(url)
    if (parsed.scheme != 'https' or parsed.hostname not in GITHUB_DOWNLOAD_HOSTS
            or parsed.username or parsed.password or parsed.port not in (None, 443)):
        raise ValueError('更新包下载地址不是 GitHub 官方地址')


class GitHubRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_download_url(newurl)
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        # urllib copies all request headers on redirect. The API token may only
        # go to api.github.com, never to the signed CDN URL it redirects to.
        if redirected is not None and not is_github_api_url(newurl):
            redirected.remove_header('Authorization')
        return redirected


github_open = urllib.request.build_opener(GitHubRedirectHandler()).open


def release_api_url(asset):
    url = str(asset.get('url') or '')
    parts = urlsplit(url)
    if parts.scheme == 'https' and parts.hostname == 'api.github.com':
        return url
    return None


def fresh_url(url):
    separator = '&' if '?' in url else '?'
    return f'{url}{separator}wwbs_update={time.time_ns()}'


class DownloadRoutes:
    def __init__(self, urls, headers, size, opener, cancelled, status, token=''):
        self.remaining = iter(urls)
        self.headers, self.size = headers, size
        self.opener, self.cancelled, self.status = opener, cancelled, status
        self.token = str(token or '').strip()
        self.current = None
        self.generation = 0
        self.lock = threading.Lock()

    def _probe(self, url):
        check_download_url(url)
        headers = update_request_headers(url, self.token, dict(self.headers, Range='bytes=0-0'))
        request = urllib.request.Request(url, headers=headers)
        with open_update_request(self.opener, request, timeout=8) as response:
            resolved = response.geturl()
            check_download_url(resolved)
            check_range(response, 0, 0, self.size)
        return resolved

    def _advance(self, *, switching):
        errors = []
        for url in self.remaining:
            if self.cancelled():
                raise InterruptedError('更新已取消，下载断点已保留')
            label = ('GitHub Releases 直连' if urlsplit(url).hostname == 'github.com'
                     else 'GitHub Releases 附件接口')
            self.status('正在连接'+label+'…')
            try:
                resolved = self._probe(url)
            except InterruptedError:
                raise
            except (OSError, ValueError, RangesUnavailable, http.client.HTTPException) as error:
                errors.append(error)
                continue
            self.current = resolved
            self.generation += 1
            self.status('使用'+label+('续传剩余分段' if switching else '下载'))
            return
        if not switching:
            # A regular official download can still work if Range is unsupported.
            raise next((error for error in errors if isinstance(error, RangesUnavailable)), errors[-1])

    def select(self):
        self._advance(switching=False)

    def route(self):
        with self.lock:
            return self.current, self.generation

    def switch(self, failed):
        with self.lock:
            if self.generation == failed:
                self._advance(switching=True)
            return self.generation != failed
