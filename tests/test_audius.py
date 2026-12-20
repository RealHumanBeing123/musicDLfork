"""Offline tests for AudiusMusicClient (the Audius API is mocked)."""
import json
import tempfile
import unittest
from unittest import mock

import requests

from musicdl.modules.sources.audius import AudiusMusicClient
from musicdl.modules.utils import AudioLinkTester
from rich.progress import Progress


class FakeResp(requests.Response):
    """A real requests.Response carrying a canned Audius JSON body."""
    def __init__(self, data, url='https://api.audius.co/v1/x', status=200):
        super().__init__()
        self.status_code, self.url = status, url
        self._content = json.dumps({'data': data}).encode('utf-8')
        self.headers['Content-Type'] = 'application/json'


def track(i, **extra):
    t = {'id': f'T{i}', 'title': f'Song {i}', 'duration': 120, 'user': {'name': 'Artist', 'handle': 'artist'}, 'artwork': {'480x480': 'https://img/x.jpg'}}
    t.update(extra)
    return t


PLAYLIST = {'id': 'PL1', 'playlist_name': 'My Playlist', 'playlist_contents': []}
USER = {'id': 'U1', 'name': 'The Artist', 'handle': 'artist', 'follower_count': 3}


def fake_tester(self, url, request_overrides=None, renew_session=True):
    return {'ok': True, 'ctype': 'audio/mpeg', 'ext': 'mp3', 'download_url': url + '#cdn', 'file_size': '3 MB', 'file_size_bytes': 3 << 20, 'method': 'fake', 'status_code': 200, 'reason': [], 'original_download_url': url}


class AudiusTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.client = AudiusMusicClient(work_dir=self.tmp, disable_print=True)
        self.calls = []
        self.resolved_redirects = True
        p = mock.patch.object(AudioLinkTester, 'test', fake_tester)
        p.start()
        self.addCleanup(p.stop)

    def route(self, kind, shape_only=False):
        """Install a fake client.get that answers like the Audius API."""
        def fake_get(url, params=None, **kw):
            self.calls.append((url, dict(params or {})))
            if url.endswith('/v1/resolve'):
                base = 'https://api.audius.co/v1/' if not shape_only else 'https://api.audius.co/v1/resolve?'
                if kind == 'track': return FakeResp(track(1), base + ('tracks/T1' if not shape_only else ''))
                if kind == 'playlist': return FakeResp([PLAYLIST], base + ('playlists/PL1' if not shape_only else ''))
                if kind == 'user': return FakeResp(USER, base + ('users/U1' if not shape_only else ''))
                if kind == 'bad': return FakeResp({'foo': 'bar'}, base)
                if kind == 'http500': return FakeResp({}, base, status=500)
            if url.endswith('/playlists/PL1/tracks'):
                return FakeResp([track(1), track(2, access={'stream': False}), track(3, is_streamable=False), track(4)])
            if url.endswith('/users/U1/tracks'):
                off = params['offset']
                return FakeResp([track(1000 + off + i) for i in range(100 if off == 0 else 3)])
            raise AssertionError(f'unexpected url {url}')
        self.client.get = fake_get

    def test_single_track_link(self):
        self.route('track')
        infos = self.client.parseplaylist('https://audius.co/artist/song-1?utm=x#frag')
        self.assertEqual([i.identifier for i in infos], ['T1'])
        self.assertTrue(infos[0].with_valid_download_url)
        self.assertEqual(infos[0].ext, 'mp3')
        self.assertEqual(self.calls[0][1]['url'], 'https://audius.co/artist/song-1')  # query/fragment stripped

    def test_playlist_skips_locked_tracks(self):
        self.route('playlist')
        infos = self.client.parseplaylist('https://audius.co/artist/playlist/my-playlist')
        self.assertEqual(sorted(i.identifier for i in infos), ['T1', 'T4'])
        self.assertIn('My Playlist', infos[0].work_dir)

    def test_artist_link_pages_through_all_tracks(self):
        self.route('user')
        infos = self.client.parseplaylist('https://audius.co/artist')
        self.assertEqual(len(infos), 103)
        self.assertIn('The Artist', infos[0].work_dir)

    def test_kind_detected_from_response_shape_when_not_redirected(self):
        for kind, n in (('track', 1), ('playlist', 2), ('user', 103)):
            self.route(kind, shape_only=True)
            self.assertEqual(len(self.client.parseplaylist('https://audius.co/artist/x')), n, kind)

    def test_bad_links_return_empty_and_do_not_raise(self):
        for kind in ('bad', 'http500'):
            self.route(kind)
            self.assertEqual(self.client.parseplaylist('https://audius.co/artist/x'), [], kind)
        self.assertEqual(self.client.parseplaylist('https://example.com/not-audius'), [])
        self.assertEqual(self.client.parseplaylist(''), [])

    def test_empty_playlist_does_not_crash(self):
        self.route('playlist')
        orig = self.client.get
        self.client.get = lambda url, params=None, **kw: FakeResp([]) if url.endswith('/tracks') else orig(url, params, **kw)
        self.assertEqual(self.client.parseplaylist('https://audius.co/artist/playlist/empty'), [])

    def test_no_empty_authorization_header(self):
        for h in (self.client.default_search_headers, self.client.default_parse_headers):
            self.assertNotIn('authorization', h)

    def test_search_parses_results_and_skips_locked(self):
        def fake_get(url, **kw):
            return FakeResp([track(1), track(2, access={'stream': False})])
        self.client.get = fake_get
        url = self.client._constructsearchurls('lofi')[0]
        self.assertIn('query=lofi', url)
        with Progress() as progress:
            infos = self.client._search(keyword='lofi', search_url=url, song_infos=[], progress=progress)
        self.assertEqual([i.identifier for i in infos], ['T1'])


if __name__ == '__main__':
    unittest.main()
