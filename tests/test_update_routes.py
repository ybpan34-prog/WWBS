from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock
from urllib.request import Request

from test_update_transfer import DATA, Server, asset
from update_routes import DownloadRoutes, GitHubRedirectHandler
from update_transfer import download_ranges


DIRECT = asset()['browser_download_url']
API = 'https://api.github.com/repos/ybpan34-prog/WWBS/releases/assets/123'


class RouteTests(unittest.TestCase):
    def test_direct_goes_first_and_api_is_only_opened_once_on_failure(self):
        opener = Mock(side_effect=Server())
        routes = DownloadRoutes([DIRECT, API], {}, len(DATA), opener, lambda: False, Mock())
        routes.select()
        self.assertEqual([call.args[0].full_url for call in opener.call_args_list], [DIRECT])
        _, generation = routes.route()
        self.assertTrue(routes.switch(generation))
        self.assertTrue(routes.switch(generation))
        self.assertFalse(routes.switch(routes.route()[1]))
        self.assertEqual([call.args[0].full_url for call in opener.call_args_list], [DIRECT, API])

    def test_netlify_redirect_is_blocked_before_following(self):
        with self.assertRaisesRegex(ValueError, 'GitHub 官方地址'):
            GitHubRedirectHandler().redirect_request(Request(DIRECT), None, 302, '', {},
                'https://wwbs-seed-library.netlify.app/.netlify/functions/update-download')

    def test_bad_redirect_during_probe_is_never_accepted(self):
        routes = DownloadRoutes(['https://github.com/test'], {}, len(DATA),
                                Server(redirect='https://untrusted.example/file'), lambda: False, Mock())
        with self.assertRaises(ValueError):
            routes.select()

    def test_large_parts_use_bounded_chunks_and_keep_full_checksum(self):
        data = DATA*3
        server = Server(data)
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)/'out.zip'
            self.assertTrue(download_ranges(asset(data), target, version='1.5.6', progress=Mock(),
                cancelled=lambda: False, opener=server, cache_dir=Path(directory)/'cache', status=Mock()))
            self.assertEqual(target.read_bytes(), data)
        for value in server.requests:
            start, end = map(int, value.removeprefix('bytes=').split('-'))
            self.assertLessEqual(end-start+1, 4*1024*1024)

    def test_failed_connection_switches_route_and_resumes_written_bytes(self):
        server = Server()
        direct = 'https://release-assets.githubusercontent.com/direct'
        fallback = 'https://release-assets.githubusercontent.com/fallback'
        requests = []
        def opener(request, timeout):
            requests.append((request.full_url, request.get_header('Range')))
            response = server(request, timeout)
            response.geturl = lambda: fallback if request.full_url.startswith(API) else (
                direct if request.full_url.startswith(DIRECT) else request.full_url)
            if request.full_url == direct:
                original = response.read1
                reads = [0]
                def interrupted(size):
                    reads[0] += 1
                    if reads[0] > 1:
                        raise OSError('connection stalled')
                    return original(size)
                response.read1 = interrupted
            return response
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)/'out.zip'
            self.assertTrue(download_ranges(dict(asset(), url=API), target, version='1.5.6',
                progress=Mock(), cancelled=lambda: False, opener=opener,
                cache_dir=Path(directory)/'cache', status=Mock(), sleep=Mock()))
            self.assertEqual(target.read_bytes(), DATA)
        boundaries = {len(DATA)*i//4 for i in range(4)}
        self.assertTrue(any(url == fallback and int(value.split('=')[1].split('-')[0]) not in boundaries
                            for url, value in requests))
