'''
Function:
    Implementation of AudiusMusicClient: https://audius.co/
Author:
    Zhenchao Jin
WeChat Official Account (微信公众号):
    Charles的皮卡丘
'''
import os
import copy
from typing_extensions import Unpack
from pathvalidate import sanitize_filepath
from ..utils.hosts import AUDIUS_MUSIC_HOSTS
from urllib.parse import urlencode, urlparse, parse_qs
from .base import BaseMusicClient, BaseMusicClientKwargs
from rich.progress import Progress, TextColumn, BarColumn, TimeRemainingColumn, MofNCompleteColumn
from ..utils import legalizestring, usesearchheaderscookies, resp2json, safeextractfromdict, useparseheaderscookies, hostmatchessuffix, obtainhostname, IOUtils, SongInfo, AudioLinkTester, SongInfoUtils


'''AudiusMusicClient'''
class AudiusMusicClient(BaseMusicClient):
    source = 'AudiusMusicClient'
    def __init__(self, **kwargs: Unpack[BaseMusicClientKwargs]):
        super(AudiusMusicClient, self).__init__(**kwargs)
        self.default_search_headers = {"accept": "application/json", "referer": "https://audius.co/", "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/145.0.0.0 Safari/537.36"}
        self.default_parse_headers = {"accept": "application/json", "referer": "https://audius.co/", "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/145.0.0.0 Safari/537.36"}
        self.default_download_headers = {"referer": "https://audius.co/", "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/145.0.0.0 Safari/537.36"}
        self.default_headers = self.default_search_headers
        self._initsession()
    '''_constructsearchurls'''
    def _constructsearchurls(self, keyword: str, rule: dict = None, request_overrides: dict = None):
        # init
        rule, request_overrides = rule or {}, request_overrides or {}
        (default_rule := {'query': keyword, 'limit': self.search_size_per_page, 'offset': 0, 'app_name': 'musicdl'}).update(rule)
        # construct search urls
        search_urls, count, base_url, page_size = [], 0, 'https://api.audius.co/v1/tracks/search?', self.search_size_per_page
        while self.search_size_per_source > count:
            (page_rule := copy.deepcopy(default_rule))['offset'] = count
            page_rule['limit'] = page_size
            search_urls.append(base_url + urlencode(page_rule))
            count += page_size
        # return
        return search_urls
    '''_parsewithofficialapiv1'''
    def _parsewithofficialapiv1(self, search_result: dict, song_info_flac: SongInfo = None, lossless_quality_is_sufficient: bool = True, lossless_quality_definitions: set | list | tuple = {'flac'}, request_overrides: dict = None) -> "SongInfo":
        # init
        request_overrides, song_info, song_info_flac = request_overrides or {}, SongInfo(source=self.source), song_info_flac or SongInfo(source=self.source)
        if (not isinstance(search_result, dict)) or (not (song_id := search_result.get('id'))): return song_info
        # skip tracks that cannot be streamed (e.g., gated behind a purchase or follow)
        access = search_result.get('access') if isinstance(search_result.get('access'), dict) else {}
        if search_result.get('is_streamable') is False or access.get('stream') is False: return song_info
        # parse download url based on arguments
        if lossless_quality_is_sufficient and song_info_flac.with_valid_download_url and (song_info_flac.ext in lossless_quality_definitions): song_info = song_info_flac
        else:
            download_url_status: dict = self.audio_link_tester.test(url=(download_url := f'https://api.audius.co/v1/tracks/{song_id}/stream?app_name=musicdl'), request_overrides=request_overrides, renew_session=True)
            duration_in_secs, artwork = int(float(search_result.get('duration') or 0)), search_result.get('artwork') or {}
            song_info = SongInfo(
                raw_data={'search': search_result, 'download': {'url': download_url}, 'lyric': {}}, source=self.source, song_name=legalizestring(search_result.get('title')), singers=legalizestring(safeextractfromdict(search_result, ['user', 'name'], None) or safeextractfromdict(search_result, ['user', 'handle'], None)), album=legalizestring(search_result.get('album_name') or search_result.get('playlist_name')), ext=download_url_status['ext'], 
                file_size_bytes=download_url_status['file_size_bytes'], file_size=download_url_status['file_size'], identifier=str(song_id), duration_s=duration_in_secs, duration=SongInfoUtils.seconds2hms(duration_in_secs), lyric='NULL', cover_url=artwork.get('1000x1000') or artwork.get('480x480') or artwork.get('150x150'), download_url=download_url_status['download_url'], download_url_status=download_url_status,
            )
        # return
        return song_info
    '''_search'''
    @usesearchheaderscookies
    def _search(self, keyword: str = '', search_url: str = '', request_overrides: dict = None, song_infos: list = [], progress: Progress = None):
        # init
        request_overrides, search_result_idx, page_size = request_overrides or {}, -1, int(float(parse_qs(urlparse(url=search_url).query, keep_blank_values=True).get('limit', [self.search_size_per_page])[0]))
        page_no = int(float(parse_qs(urlparse(url=search_url).query, keep_blank_values=True).get('offset', [0])[0]) / page_size) + 1
        task_id = progress.add_task(f"{self.source}._search >>> Start to process the 0th search result on page {page_no}", total=None, completed=0)
        # successful
        try:
            # --search results
            (resp := self.get(search_url, **request_overrides)).raise_for_status()
            for search_result_idx, search_result in enumerate(resp2json(resp=resp).get('data', [])):
                # --update progress
                progress.update(task_id, description=f'{self.source}._search >>> Start to process the {search_result_idx+1}th search result on page {page_no}', completed=search_result_idx+1, total=search_result_idx+1)
                # --init song info
                song_info = SongInfo(source=self.source, raw_data={'search': search_result, 'download': {}, 'lyric': {}})
                # --parse with official apis
                try: song_info = self._parsewithofficialapiv1(search_result=search_result, song_info_flac=None, lossless_quality_is_sufficient=False, request_overrides=request_overrides)
                except Exception as err: self.logger_handle.warning(f'{self.source}._search >>> fail to parse track {search_result.get("id")} (Error: {err})', disable_print=self.disable_print)
                # --append to song_infos
                if song_info.with_valid_download_url and song_info.ext in AudioLinkTester.VALID_AUDIO_EXTS: song_infos.append(song_info)
                # --judgement for search_size
                if self.strict_limit_search_size_per_page and len(song_infos) >= self.search_size_per_page: break
            # --update progress
            progress.update(task_id, description=f'{self.source}._search >>> {search_result_idx+1} search results processed on page {page_no}')
        # failure
        except Exception as err:
            progress.update(task_id, description=f'{self.source}._search >>> {keyword} on page {page_no} (Error: {err})')
            self.logger_handle.error(f'{self.source}._search >>> {keyword} on page {page_no} (Error: {err})', disable_print=self.disable_print)
        # return
        return song_infos
    '''_normalizeurl'''
    @staticmethod
    def _normalizeurl(url: str) -> str:
        url = (url or '').strip()
        if url and '://' not in url: url = 'https://' + url.lstrip('/')
        return urlparse(url)._replace(query='', fragment='').geturl()
    '''_kindfromresolvedurl'''
    @staticmethod
    def _kindfromresolvedurl(resolved_url: str) -> str | None:
        # /resolve redirects to the API resource the link points to, e.g., /v1/tracks/<id>
        path = urlparse(str(resolved_url)).path
        for segment, kind in (('/tracks/', 'track'), ('/playlists/', 'playlist'), ('/users/', 'user')):
            if segment in path: return kind
        return None
    '''_kindfromresource'''
    @staticmethod
    def _kindfromresource(resource: dict) -> str | None:
        if any(key in resource for key in ('playlist_name', 'playlist_contents', 'is_album')): return 'playlist'
        if 'title' in resource and ('duration' in resource or 'user' in resource): return 'track'
        if 'handle' in resource: return 'user'
        return None
    '''_resolve'''
    def _resolve(self, audius_url: str, request_overrides: dict = None) -> tuple:
        # NOTE: the API returns an object for tracks/users but a list holding one item for playlists
        request_overrides = request_overrides or {}
        (resp := self.get('https://api.audius.co/v1/resolve', params={'url': audius_url, 'app_name': 'musicdl'}, **request_overrides)).raise_for_status()
        data = resp2json(resp=resp).get('data')
        resource = data[0] if isinstance(data, list) and data else data
        if not isinstance(resource, dict) or not resource: raise ValueError(f'Audius could not resolve {audius_url}')
        kind = self._kindfromresolvedurl(getattr(resp, 'url', '')) or self._kindfromresource(resource)
        if kind is None: raise ValueError(f'Unsupported Audius link (not a track, playlist/album or artist): {audius_url}')
        return kind, resource
    '''_fetchusertracks'''
    def _fetchusertracks(self, user_id: str, request_overrides: dict = None, page_size: int = 100, max_tracks: int = 2000) -> list:
        request_overrides, tracks, offset = request_overrides or {}, [], 0
        while offset < max_tracks:
            (resp := self.get(f'https://api.audius.co/v1/users/{user_id}/tracks', params={'app_name': 'musicdl', 'limit': page_size, 'offset': offset}, **request_overrides)).raise_for_status()
            page = safeextractfromdict(resp2json(resp=resp), ['data'], []) or []
            tracks.extend(page)
            if len(page) < page_size: break
            offset += page_size
        return tracks
    '''parseplaylist'''
    @useparseheaderscookies
    def parseplaylist(self, playlist_url: str, request_overrides: dict = None):
        # init (accepts track, playlist/album and artist links)
        request_overrides, song_infos = request_overrides or {}, []
        playlist_url = self._normalizeurl(playlist_url)
        if (not (hostname := obtainhostname(url=playlist_url))) or (not hostmatchessuffix(hostname, AUDIUS_MUSIC_HOSTS)): return song_infos
        # resolve the link to the API resource it represents
        try: kind, resource = self._resolve(playlist_url, request_overrides=request_overrides)
        except Exception as err: self.logger_handle.error(f'{self.source}.parseplaylist >>> {playlist_url} (Error: {err})', disable_print=self.disable_print); return song_infos
        resource_id = resource.get('id')
        # get the tracks the link stands for
        try:
            if kind == 'track': tracks, name = [resource], resource.get('title')
            elif kind == 'playlist':
                (resp := self.get(f'https://api.audius.co/v1/playlists/{resource_id}/tracks', params={'app_name': 'musicdl'}, **request_overrides)).raise_for_status()
                tracks, name = (safeextractfromdict(resp2json(resp=resp), ['data'], []) or resource.get('tracks') or []), resource.get('playlist_name')
            else: tracks, name = self._fetchusertracks(resource_id, request_overrides=request_overrides), resource.get('name') or resource.get('handle')
        except Exception as err: self.logger_handle.error(f'{self.source}.parseplaylist >>> fail to get tracks of {playlist_url} (Error: {err})', disable_print=self.disable_print); return song_infos
        name = legalizestring(name or f"{kind}-{resource_id}")
        # parse track by track
        total = len(tracks)
        with Progress(TextColumn("{task.description}"), BarColumn(bar_width=None), MofNCompleteColumn(), TimeRemainingColumn(), refresh_per_second=10) as main_process_context:
            main_progress_id = main_process_context.add_task(f"{total} Songs Found in {kind} {resource_id} >>> Completed (0/{total}) SongInfo", total=total)
            for idx, track_info in enumerate(tracks):
                song_info = SongInfo(source=self.source, raw_data={'search': track_info, 'download': {}, 'lyric': {}})
                try: song_info = self._parsewithofficialapiv1(search_result=track_info, song_info_flac=None, lossless_quality_is_sufficient=False, request_overrides=request_overrides)
                except Exception as err: self.logger_handle.warning(f'{self.source}.parseplaylist >>> fail to parse track {track_info.get("id") if isinstance(track_info, dict) else track_info} (Error: {err})', disable_print=self.disable_print)
                if song_info.with_valid_download_url: song_infos.append(song_info)
                else: self.logger_handle.warning(f'Fail to parse track info (maybe gated or unavailable): {track_info.get("title") if isinstance(track_info, dict) else track_info}', disable_print=self.disable_print)
                main_process_context.advance(main_progress_id, 1); main_process_context.update(main_progress_id, description=f"{total} Songs Found in {kind} {resource_id} >>> Completed ({idx+1}/{total}) SongInfo")
        # post processing
        song_infos, work_dir = self._removeduplicates(song_infos=song_infos), self._constructuniqueworkdir(keyword=name)
        for song_info in song_infos:
            song_info.work_dir, episodes = work_dir, song_info.episodes if isinstance(song_info.episodes, list) else []
            for eps_info in episodes: eps_info.work_dir = sanitize_filepath(os.path.join(work_dir, f"{song_info.song_name} - {song_info.singers}")); IOUtils.touchdir(eps_info.work_dir)
        # return results
        return song_infos
