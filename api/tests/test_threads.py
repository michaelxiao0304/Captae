import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from media import Failure, public_album
from server import Store
from worker import Engine, Worker


POST = "https://www.threads.com/@photo/post/Example"
PHOTO = "https://scontent.cdninstagram.com/photo.jpg?sig=x%2By"
VIDEO = "https://video.fbcdn.net/video.mp4"
EMBED_ERROR = '<div class="EmbedError"><span class="ErrorText">Thread not available</span></div>'


def html(*scripts):
    return "".join('<script type="application/json">' + json.dumps(data) + '</script>' for data in scripts)


def inline(attachment, code="Example"):
    return {"code": code, "media_type": 19, "text_post_app_info": {"linked_inline_media": attachment}}


def geo(code="Example"):
    return {"initialRouteInfo": {"route": {
        "canonicalRouteName": "comet.barcelonawebloggedout.BarcelonaGeoBlockRoute",
        "params": {"shortcode": code},
    }}}


class Threads(unittest.TestCase):
    def video(self, manifest='', versions=None):
        return {'media_type': 2, 'video_dash_manifest': manifest, 'video_versions': versions or [
            {'width': 720, 'height': 1280, 'url': VIDEO},
            {'width': 720, 'height': 1280, 'url': VIDEO + '?duplicate'}]}

    def probe(self, attachment):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(Path(temp.name))
        self.owner = 'web:video'
        self.store.create(self.owner, {'text': POST, 'requestId': 'video-check'})
        self.worker = Worker(self.store, Engine())
        with patch('media.document', return_value=html(inline(attachment))), patch('worker.make_previews'), \
                patch.object(Engine, 'cli_json', side_effect=Failure('unsupported')):
            self.assertTrue(self.worker.step())
        job = self.store.list_jobs(self.owner)[0]
        self.assertEqual(job['state'], 'select')
        self.assertNotIn('fbcdn', json.dumps(job))
        return job

    manifest = """<MPD xmlns="urn:mpeg:dash:schema:mpd:2011"><Period>
        <AdaptationSet contentType="video">
            <Representation width="360" height="640" codecs="avc1.4d001e" bandwidth="405506">
                <BaseURL>https://video.fbcdn.net/low?x=1&amp;y=2</BaseURL><SegmentBase/>
            </Representation>
            <Representation width="720" height="1280" codecs="avc1.64001f">
                <BaseURL>https://video.fbcdn.net/high</BaseURL><SegmentBase/>
            </Representation>
        </AdaptationSet>
        <AdaptationSet contentType="audio"><Representation codecs="mp4a.40.5" bandwidth="61736">
            <BaseURL>https://video.fbcdn.net/audio</BaseURL><SegmentBase/>
        </Representation></AdaptationSet>
    </Period></MPD>"""

    def test_portrait_dash_choices_and_selected_tracks(self):
        for quality, expected in [
            ('', [VIDEO]), ('720p', [VIDEO]),
            ('360p', ['https://video.fbcdn.net/low?x=1&y=2', 'https://video.fbcdn.net/audio']),
        ]:
            with self.subTest(quality=quality):
                job = self.probe(self.video(self.manifest))
                self.assertEqual([q['label'] for q in job['qualities']], ['720p', '360p'])
                with self.assertRaisesRegex(Failure, 'bad_selection'):
                    self.store.select(self.owner, job['id'], {'entries': [1], 'quality': '1080p'})
                self.store.select(self.owner, job['id'], {'entries': [1], 'quality': quality})
                fetched = []
                def fetch(url, path, *args):
                    fetched.append(url)
                    path.write_bytes(b'track')
                    return 5
                def merge(args, *etc):
                    self.assertNotIn('https:', str(args))
                    self.assertIn('1:a:0', args)
                    Path(args[-1]).write_bytes(b'merged')
                def convert(src, _, dest, *, low_memory=False):
                    self.assertFalse(low_memory)
                    dest.write_bytes(src.read_bytes())
                with patch.object(Engine, 'fetch_media', side_effect=fetch), patch('worker.run_command', side_effect=merge), \
                        patch.object(Engine, 'compatible_video', side_effect=convert):
                    self.assertTrue(self.worker.step())
                self.assertEqual(fetched, expected)
                self.assertEqual(self.store.list_jobs(self.owner)[0]['files'][0]['entry'], 1)

    def test_incomplete_untrusted_or_protected_dash_keeps_direct_video(self):
        for manifest in ('', '<MPD>', self.manifest.replace('video.fbcdn.net/audio', 'example.org/a'),
                         self.manifest.replace('video.fbcdn.net/low', 'localhost/low'),
                         self.manifest.replace('<SegmentBase/>', '<SegmentTemplate/>'),
                         self.manifest.replace('<Period>', '<Period><ContentProtection/>'),
                         '<!DOCTYPE MPD>' + self.manifest):
            with self.subTest(manifest=manifest[:48]):
                job = self.probe(self.video(manifest))
                self.assertEqual([q['label'] for q in job['qualities']], ['720p'])

    def test_mixed_album_only_exposes_the_resolutions_of_each_clip(self):
        variants = [{'width': w, 'height': h, 'url': VIDEO + str(w)}
                    for w, h in [(640, 360), (1920, 1080), (0, 0)]]
        job = self.probe({'carousel_media': [{'display_url': PHOTO}, self.video(versions=variants), self.video()]})
        self.assertEqual([q['label'] for q in job['qualities']], ['1080p', '720p', '360p'])
        self.assertNotIn('qualities', job['entries'][0])
        self.assertEqual(job['entries'][1]['qualities'], ['1080p', '360p'])
        self.assertEqual(job['entries'][2]['qualities'], ['720p'])

    def test_public_html_includes_reused_carousel_not_avatar_or_replies(self):
        urls = [PHOTO + "&index=" + str(n) for n in range(14)]
        photos = [{"media_type": 1, "image_versions2": {"candidates": [{"url": u}]}} for u in urls]
        album = inline({"code": "Source", "media_type": 8, "carousel_media": photos})
        reply = inline({"display_url": PHOTO + "&reply=1"}, "Reply")
        page = html({"data": {"media": album, "replies": [reply]}})

        def serve(req, **kwargs):
            content = page if req.get_header("Accept") == "text/html" and req.full_url == POST else EMBED_ERROR
            response = io.BytesIO(content.encode())
            response.geturl = lambda: req.full_url
            return response

        with patch("media.build_opener") as opener:
            opener.return_value.open.side_effect = serve
            self.assertEqual(public_album(POST), [{"kind": "image", "url": u} for u in urls])
            opener.return_value.open.assert_called_once()

    def test_inline_single_and_mixed_media_use_the_video_not_its_poster(self):
        clip = {"media_type": 2, "video_versions": [{"url": VIDEO}], "display_url": PHOTO}
        video = {"kind": "video", "url": VIDEO, "thumbnail": PHOTO}
        for attachment, expected in [
            (clip, [video]),
            ({"media_type": 8, "carousel_media": [{"display_url": PHOTO}, clip]},
             [{"kind": "image", "url": PHOTO}, video]),
        ]:
            with self.subTest(attachment=attachment), patch("media.document", side_effect=[html(inline(attachment)), EMBED_ERROR]):
                self.assertEqual(public_album(POST), expected)

    def test_incomplete_or_untrusted_inline_media_never_offer_a_partial_download(self):
        for attachment in (
            {"media_type": 8, "carousel_media": [], "display_url": PHOTO},
            {"media_type": 8, "carousel_media": [{"display_url": PHOTO}, None]},
            {"carousel_media": [{"display_url": PHOTO}, {"media_type": 2, "display_url": PHOTO}]},
            {"display_url": "https://cdninstagram.com.invalid/photo.jpg"},
            {"video_versions": [{"url": "https://bad.test/movie.mp4"}]},
        ):
            with self.subTest(attachment=attachment), patch("media.document", side_effect=[html(inline(attachment)), EMBED_ERROR]):
                with self.assertRaisesRegex(Failure, "unsupported_media"):
                    public_album(POST)

    def test_unrelated_inline_media_and_quoted_posts_are_not_attachments(self):
        quote = {"share_info": {"quoted_post": {"code": "Other", "display_url": PHOTO}}}
        page = html(inline({"display_url": PHOTO}, "Reply"), {"code": "Example", "text_post_app_info": quote})
        with patch("media.document", side_effect=[page, EMBED_ERROR]):
            with self.assertRaisesRegex(Failure, "unavailable"):
                public_album(POST)

    def test_metadata_only_matches_do_not_hide_a_later_post_or_legacy_shortcode(self):
        for key in ("code", "shortcode"):
            page = html({"code": "Example"}, {"shortcode": "Example"}, {key: "Example", "display_url": PHOTO})
            with self.subTest(key=key), patch("media.document", side_effect=[page, EMBED_ERROR]):
                self.assertEqual(public_album(POST), [{"kind": "image", "url": PHOTO}])

    def test_unusable_inline_data_does_not_fall_back_to_a_cover(self):
        for attachment in ("unavailable", {}, {"media_type": 8, "carousel_media": "unavailable"}):
            post = dict(inline(attachment), display_url=PHOTO)
            with self.subTest(attachment=attachment), patch("media.document", return_value=html(post)):
                with self.assertRaisesRegex(Failure, "unsupported_media"):
                    public_album(POST)

    def test_region_marker_in_a_different_route_or_page_asset_does_not_block_a_post(self):
        content = html([geo("Other"), {"asset": "BarcelonaGeoBlockRoute"}, {"code": "Example", "display_url": PHOTO}])
        with patch("media.document", return_value=content):
            self.assertEqual(public_album(POST), [{"kind": "image", "url": PHOTO}])

    def test_target_region_restriction_overrides_an_earlier_result(self):
        page = html({"code": "Example", "display_url": PHOTO}, geo())
        with patch("media.document", return_value=page):
            with self.assertRaisesRegex(Failure, "geo"):
                public_album(POST)

    def test_restricted_route_stops_before_embed_or_cli_and_releases_token(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            store.billing.set_enabled(True)
            token = store.billing.issue(1, "test")[0]["token"]
            owner = "web:threads-test"
            store.create(owner, {"text": POST, "requestId": "region-check", "accessToken": token})
            page = html([geo()], {"code": "Example", "display_url": PHOTO})
            with patch("media.document", return_value=page) as document, patch("worker.make_previews") as previews, \
                    patch.object(Engine, "cli_json", side_effect=Failure("unsupported")) as cli:
                self.assertTrue(Worker(store, Engine()).step())
            job = store.list_jobs(owner)[0]
            self.assertEqual((job["state"], job["error"]), ("failed", "geo"))
            self.assertFalse(job.get("entries") or job.get("files"))
            self.assertEqual(store.billing.tokens()[0]["state"], "available")
            document.assert_called_once()
            previews.assert_not_called()
            cli.assert_not_called()
