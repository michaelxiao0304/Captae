import io
import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from media import Failure, bili_media, gallery_media, rednote_media, meta_post, public_album
from worker import source_url, resolve_short


class Album(unittest.TestCase):
    def test_share_links(self):
        self.assertEqual(source_url("动态 https://t.bilibili.com/123456"), "https://www.bilibili.com/opus/123456")
        self.assertEqual(source_url("https://www.threads.net/@nasa/post/abcdef"), "https://www.threads.com/@nasa/post/abcdef")

    def test_bili_article_redirects_to_a_validated_opus(self):
        url = "https://www.bilibili.com/read/cv5560829"
        with patch("worker.build_opener") as opener:
            opener.return_value.open.side_effect = HTTPError(url, 302, "", {"Location": "/opus/376877663625978390"}, io.BytesIO())
            self.assertEqual(resolve_short(url), "https://www.bilibili.com/opus/376877663625978390")

    def test_share_codes_resolve_to_validated_posts(self):
        for share, location, expected in [
            ("https://www.threads.com/share/Example_12", "/@photo/post/AbCdEf?xmt=tracking",
             "https://www.threads.com/@photo/post/AbCdEf"),
            ("https://xhslink.cn/o/Example12", "https://www.xiaohongshu.com/discovery/item/" + "1"*24 + "?xsec_token=a%2Bb&share_id=tracking",
             "https://www.xiaohongshu.com/discovery/item/" + "1"*24 + "?xsec_token=a%2Bb"),
            ("https://www.instagram.com/share/BCRKn5JQBB", "/p/DgfZXNkk2hG/?jplx=tracking",
             "https://www.instagram.com/p/DgfZXNkk2hG"),
            ("https://www.instagram.com/share/BAYhzVMHOH", "/p/DghnW-fDZ2Z/?img_index=2&gwpx=tracking",
             "https://www.instagram.com/p/DghnW-fDZ2Z"),
        ]:
            with self.subTest(share=share), patch("worker.build_opener") as opener:
                opener.return_value.open.side_effect = HTTPError(share, 302, "", {"Location": location}, io.BytesIO())
                self.assertEqual(resolve_short(source_url("分享 " + share)), expected)
                self.assertEqual(opener.return_value.open.call_args.args[0].full_url, share)

    def test_instagram_share_host_redirect_does_not_loop(self):
        bare = "https://instagram.com/share/BCRKn5JQBB"
        canonical = "https://www.instagram.com/share/BCRKn5JQBB"
        post = "https://www.instagram.com/p/DgfZXNkk2hG"
        def redirect(request, **kwargs):
            target = canonical if request.full_url == bare else post
            raise HTTPError(request.full_url, 302, "", {"Location": target}, io.BytesIO())
        with patch("worker.build_opener") as opener:
            opener.return_value.open.side_effect = redirect
            self.assertEqual(resolve_short(bare), post)
            self.assertEqual([c.args[0].full_url for c in opener.return_value.open.call_args_list], [bare, canonical])

    def test_instagram_share_forms_keep_canonical_host(self):
        for path in ("/share/AbCd12", "/share/p/AbCd12", "/share/reel/AbCd12"):
            for host in ("instagram.com", "www.instagram.com"):
                with self.subTest(host=host, path=path):
                    self.assertEqual(source_url('https://' + host + path + '/?tracking=1'),
                                     'https://www.instagram.com' + path)

    def test_gallery_mixed_and_replies(self):
        records = [[2, {}], [3, "https://pbs.twimg.com/media/first?format=jpg", {"extension": "jpg", "tweet_id": 42}],
                   [3, "https://video.twimg.com/second.mp4", {"extension": "mp4", "tweet_id": 42}],
                   [3, "https://pbs.twimg.com/media/reply", {"extension": "jpg", "tweet_id": 43}]]
        media = gallery_media(records, "https://x.com/example/status/42")
        self.assertEqual([m["kind"] for m in media], ["image", "video"])

    def test_gallery_does_not_treat_audio_or_documents_as_photos(self):
        records = [[3, 'https://pbs.twimg.com/item.' + ext, {'extension': ext}]
                   for ext in ('mp3', 'pdf', 'html', 'gif', 'jpg', 'mp4')]
        media = gallery_media(records, 'https://x.com/demo/status/42')
        self.assertEqual([m['kind'] for m in media], ['image', 'image', 'video'])

    def test_bili_dynamic_and_xhs(self):
        data = {"modules": {"module_dynamic": {"major": {"draw": {"items": [{"src": "https://i0.hdslb.com/test.jpg"}]}}}}}
        self.assertEqual(bili_media(data)[0]["kind"], "image")
        note = {"type": "normal", "imageList": [{"urlDefault": "https://sns-webpic.xhscdn.com/1"},
                                                {"urlDefault": "https://sns-webpic.xhscdn.com/2"}]}
        self.assertEqual(len(rednote_media(note)), 2)

    def test_bili_opus_null_draw_field_does_not_hide_its_pictures(self):
        item = {'modules': {'module_dynamic': {'major': {
            'draw': None, 'opus': {'pics': [{'url': 'https://i0.hdslb.com/animated.gif'}]}}}}}
        self.assertEqual(bili_media(item), [{'kind': 'image', 'url': 'https://i0.hdslb.com/animated.gif'}])

    def test_xhs_prefers_original_asset_over_watermarked_h5_variant(self):
        photo = {'fileId': 'notes_pre_post/1040g3k8_example',
                 'urlDefault': 'https://sns-webpic.xhscdn.com/signed!h5_1080jpg',
                 'infoList': [{'imageScene': 'H5_DTL', 'url': 'https://sns-webpic.xhscdn.com/detail'},
                              {'imageScene': 'H5_PRV', 'url': 'https://sns-webpic.xhscdn.com/preview'}]}
        self.assertEqual(rednote_media({'type': 'normal', 'imageList': [photo]}), [
            {'kind': 'image', 'url': 'https://sns-img-qc.xhscdn.com/notes_pre_post/1040g3k8_example',
             'thumbnail': 'https://sns-webpic.xhscdn.com/preview'}])

    def test_xhs_original_preserves_animation_live_photo_and_video_cover(self):
        photo = {'fileId': 'photos/animated.gif', 'url': 'https://sns-webpic.xhscdn.com/cover!h5_1080jpg',
                 'livePhoto': True, 'stream': {'h264': [{'masterUrl': 'https://sns-video.xhscdn.com/live.mp4'}]}}
        self.assertEqual(rednote_media({'type': 'normal', 'imageList': [photo]}), [
            {'kind': 'image', 'url': 'https://sns-img-qc.xhscdn.com/photos/animated.gif'},
            {'kind': 'video', 'url': 'https://sns-video.xhscdn.com/live.mp4'}])
        video = {'type': 'video', 'imageList': [photo],
                 'video': {'media': {'stream': {'h264': [{'masterUrl': 'https://sns-video.xhscdn.com/video.mp4'}]}}}}
        self.assertEqual(rednote_media(video)[0]['thumbnail'], 'https://sns-img-qc.xhscdn.com/photos/animated.gif')

    def test_xhs_invalid_or_absent_original_id_retains_source_url(self):
        fallback = 'https://sns-webpic.xhscdn.com/provided.jpg'
        for file_id in (None, '', 123, '../secret', 'a/../b', '/absolute', '//evil.test/x',
                        'https://evil.test/x', 'a?process=1', 'a%2fb', 'a\\b', 'a'*513):
            with self.subTest(file_id=file_id):
                photo = {'fileId': file_id, 'url': fallback}
                self.assertEqual(rednote_media({'type': 'normal', 'imageList': [photo]}),
                                 [{'kind': 'image', 'url': fallback}])

    def test_threads_selects_only_matching_post(self):
        media = {"code": "match123", "carousel_media": [{"image_versions2": {"candidates": [{"url": "https://scontent.cdninstagram.com/1.jpg"}]}},
                                                        {"video_versions": [{"url": "https://scontent.cdninstagram.com/2.mp4"}]}]}
        out = meta_post({"items": [{"code": "other"}, media]}, "match123")
        self.assertEqual([m["kind"] for m in out], ["image", "video"])

    def test_threads_public_embed_gallery(self):
        post = "https://www.threads.com/@photo/post/Example"
        pictures = [{"kind": "image", "url": f"https://scontent.cdninstagram.com/{n}.jpg"} for n in (1, 2)]
        slots = "".join(f'<div class="MediaScrollImageContainer"><img src="{p["url"]}"></div>' for p in pictures)
        for link, html, expected in [
            (post, slots + '<div class="TransparentScrollFull TransparentScroll"></div>', pictures),
            (post + "Other", slots, []),
            (post, slots + '<div class="VideoContainer"><img src="https://scontent.cdninstagram.com/poster.jpg"></div>', []),
        ]:
            embed = (f'<div class="LinkContainer"><a href="{link}"></a></div>'
                     '<div class="AvatarContainer"><img src="https://scontent.cdninstagram.com/avatar.jpg"></div>'
                     '<div class="MediaContainer"><div class="MediaScrollImageContainer">'
                     '<img src="https://scontent.cdninstagram.com/unrelated.jpg"></div></div>'
                     f'<div class="MediaScrollContainer"><div class="MediaContainer">{html}</div></div>')
            with self.subTest(link=link, expected=expected), patch("media.document", side_effect=["", embed]):
                self.assertEqual(public_album(post), expected)

    def threads_embed(self, body, code="Example"):
        post = "https://www.threads.com/@photo/post/Example"
        embed = (f'<div class="LinkContainer"><a href="https://www.threads.com/@photo/post/{code}"></a></div>'
                 '<div class="AvatarContainer"><img src="https://scontent.cdninstagram.com/avatar.jpg"></div>'
                 f'<div class="BodyContainerNoThreadLine">{body}</div>')
        with patch("media.document", side_effect=["", embed]):
            return public_album(post)

    def test_threads_inline_gifs_in_body_order_only(self):
        urls = [f"https://media{n % 5}.giphy.com/media/v1.example/id{n}/200.gif" for n in range(30)]
        stickers = "".join(f'<img class="InlineSticker" src="{url}" />' for url in urls)
        body = ('<img class="InlineSticker" src="https://media0.giphy.com/media/other/200.gif">'
                f'<span class="BodyTextContainer"><span>Text</span>{stickers}<img src="other.jpg"></span>')
        self.assertEqual(self.threads_embed(body), [{"kind": "image", "url": url} for url in urls])
        self.assertEqual(self.threads_embed(body, "Different"), [])

    def test_threads_solo_photo_or_video_source_not_poster(self):
        photo = 'https://scontent.cdninstagram.com/photo.jpg'
        video = 'https://scontent.cdninstagram.com/movie.mp4?x=1&amp;y=2'
        for classes, markup, expected in [
            ("", f'<img class="img" src="{photo}"/>', [{"kind": "image", "url": photo}]),
            ("SingleInnerMediaContainerVideo", f'<video poster="{photo}"><source src="{video}"/></video>',
             [{"kind": "video", "url": video.replace("&amp;", "&")}]),
            ("SingleInnerMediaContainerVideo", f'<video src="{video}"></video>',
             [{"kind": "video", "url": video.replace("&amp;", "&")}]),
            ("SingleInnerMediaContainerVideo", f'<img src="{photo}"/>', []),
            ("SingleInnerMediaContainerVideo", f'<source src="{video}"/>', []),
            ("", '<img/>', []),
        ]:
            body = (f'<div class="SoloMediaContainer"><div class="{classes} SingleInnerMediaContainer">'
                    f'{markup}</div></div>')
            with self.subTest(markup=markup):
                self.assertEqual(self.threads_embed(body), expected)
                self.assertEqual(self.threads_embed(body, "Different"), [])
                self.assertEqual(self.threads_embed(body + body), [])

    def test_threads_stickers_do_not_hide_missing_or_unrelated_attachments(self):
        gif = "https://media0.giphy.com/media/example/200.gif"
        photo = "https://scontent.cdninstagram.com/post.jpg"
        text = f'<span class="BodyTextContainer"><img class="InlineSticker" src="{gif}"></span>'
        body = (f'<div class="SoloMediaContainer"><div class="SingleInnerMediaContainer">'
                f'<img src="{photo}"></div></div>')
        self.assertEqual(self.threads_embed(text + body), [
            {"kind": "image", "url": gif}, {"kind": "image", "url": photo}])
        self.assertEqual(self.threads_embed(text + '<div class="SoloMediaContainer"></div>'), [])
        self.assertEqual(self.threads_embed(text + body.replace("SingleInnerMediaContainer", "Unknown")), [])
        reply = '<div class="LinkContainer"><a href="https://www.threads.com/@user/post/Reply"></a></div>'
        self.assertEqual(self.threads_embed(text + reply + body), [])

    def test_threads_untrusted_media_and_unrelated_images_are_not_downloads(self):
        self.assertEqual(self.threads_embed('<span class="BodyTextContainer">Text only</span>'), [])
        self.assertEqual(self.threads_embed('<div class="SingleInnerMediaContainer">'
                                           '<img src="https://scontent.cdninstagram.com/other.jpg"></div>'), [])
        for markup in [
            '<span class="BodyTextContainer"><img class="InlineSticker" src="https://media0.giphy.com.evil.test/a.gif"></span>',
            '<span class="BodyTextContainer"><img class="InlineSticker" src="https://media0.giphy.com/not-a-gif.html"></span>',
            '<div class="SoloMediaContainer"><div class="SingleInnerMediaContainer">'
            '<img src="https://bad.test/1.jpg"></div></div>',
        ]:
            with self.subTest(markup=markup), self.assertRaisesRegex(Failure, 'unsupported_media'):
                self.threads_embed(markup)

    def test_instagram_graph_carousel_preserves_children(self):
        tree = {"shortcode": "match123", "display_url": "https://cover", "edge_sidecar_to_children": {"edges": [
            {"node": {"display_url": "https://photo"}}, {"node": {"is_video": True, "video_url": "https://clip"}}]}}
        self.assertEqual(meta_post(tree, "match123"), [{"kind": "image", "url": "https://photo"},
                                                        {"kind": "video", "url": "https://clip"}])

    def test_missing_carousel_item_is_not_silently_omitted(self):
        tree = {"code": "match123", "carousel_media": [{"image_versions2": {"candidates": [{"url": "https://photo"}]}}, {}]}
        self.assertEqual(meta_post(tree, "match123"), [])

    def test_instagram_wrapped_embed_preserves_every_carousel_item(self):
        post = "https://www.instagram.com/p/match123"
        media = {"shortcode": "match123", "display_url": "https://cover", "edge_sidecar_to_children": {"edges": [
            {"node": {"display_url": "https://photo"}},
            {"node": {"is_video": True, "video_url": "https://clip"}}]}}
        context = {"context": {"shortcode": "match123", "type": "GraphSidecar"},
                   "gql_data": {"shortcode_media": media}}
        data = json.dumps({"require": [["Embed", "init", [], [{"contextJSON": json.dumps(context)}]] ]})
        for script in (data, 'requireLazy(["ServerJS"],function(ServerJS){var s=new ServerJS();s.handle(' + data + ');});'):
            html = '<div data-media-type="GraphSidecar"></div><script>' + script + '</script>'
            with self.subTest(wrapped=script != data), patch("media.document", side_effect=["", html]):
                self.assertEqual(public_album(post), [{"kind": "image", "url": "https://photo"},
                                                     {"kind": "video", "url": "https://clip"}])

    def test_instagram_wrapped_embed_rejects_wrong_post_and_incomplete_album(self):
        post = "https://www.instagram.com/p/match123"
        for media in (
            {"shortcode": "other123", "display_url": "https://unrelated"},
            {"shortcode": "match123", "display_url": "https://cover", "edge_sidecar_to_children": {"edges": [
                {"node": {"display_url": "https://photo"}}, {"node": {"is_video": True}}]}},
        ):
            context = json.dumps({"gql_data": {"shortcode_media": media}})
            script = 's.handle(' + json.dumps({"contextJSON": context}) + ');'
            html = '<div data-media-type="GraphSidecar"></div><script>' + script + '</script>'
            with self.subTest(media=media), patch("media.document", side_effect=["", html]):
                with self.assertRaisesRegex(Failure, "unsupported_media"):
                    public_album(post)

    def test_instagram_wrapped_embed_requires_json_without_executing_javascript(self):
        post = "https://www.instagram.com/p/match123"
        for context in ('"broken', 'function(){return "not-json"}()', '"not-json"'):
            html = '<div data-media-type="GraphSidecar"></div><script>s.handle({"contextJSON":' + context + '});</script>'
            with self.subTest(context=context), patch("media.document", side_effect=["", html]):
                with self.assertRaisesRegex(Failure, "unsupported_media"):
                    public_album(post)

    def test_public_instagram_embed_only_delivers_declared_single_image(self):
        post = "https://www.instagram.com/p/match123"
        for kind in ("GraphImage", "GraphSidecar", "GraphVideo"):
            html = (f'<div data-media-type="{kind}"><a class="EmbeddedMedia" href="{post}/">'
                    '<img class="EmbeddedMediaImage" src="https://media.cdninstagram.com/1.jpg"></a></div>')
            with self.subTest(kind=kind), patch("media.document", side_effect=["", html]):
                if kind == "GraphSidecar":
                    with self.assertRaisesRegex(Failure, "unsupported_media"):
                        public_album(post)
                    continue
                result = public_album(post)
                self.assertEqual(result, [{"kind": "image", "url": "https://media.cdninstagram.com/1.jpg"}]
                                 if kind == "GraphImage" else [])

    def test_gallery_reports_login_and_rejects_partial_album(self):
        records = [[3, "https://media.cdninstagram.com/1.jpg", {}],
                   [-1, {"error": "HttpError", "message": "401 Unauthorized"}]]
        with self.assertRaisesRegex(Failure, "need_login"):
            gallery_media(records, "https://www.instagram.com/p/match123")

    def test_xiaohongshu_share_page_extracts_matching_note_media(self):
        code = "1" * 24
        for note, kinds in [
            ({"type": "video", "video": {"media": {"stream": {"h264": [{"masterUrl": "https://sns-video.xhscdn.com/1.mp4"}]}}}}, ["video"]),
            ({"type": "normal", "imageList": [{"urlDefault": "https://sns-webpic.xhscdn.com/1.jpg",
                                                "stream": {"h264": [{"masterUrl": "https://sns-video.xhscdn.com/1.mp4"}]}}]}, ["image", "video"]),
        ]:
            data = {"note": {"noteDetailMap": {"other": {"note": {}}, code: {"note": note}}}}
            page = "<script>window.__INITIAL_STATE__=" + json.dumps(data) + ";</script>"
            with self.subTest(kinds=kinds), patch("media.document", return_value=page):
                items = public_album("https://www.xiaohongshu.com/explore/" + code)
                self.assertEqual([item["kind"] for item in items], kinds)

    def test_xiaohongshu_mobile_share_preserves_album_and_checks_note_id(self):
        code = '1' * 24
        url = 'https://www.xiaohongshu.com/discovery/item/' + code + '?xsec_token=share'
        note = {'noteId': code, 'type': 'normal', 'imageList': [
            {'url': 'https://sns-webpic.xhscdn.com/1.jpg'},
            {'url': 'https://sns-webpic.xhscdn.com/2.jpg'}]}
        for note_id in (code, '2' * 24):
            note['noteId'] = note_id
            state = {'noteData': {'data': {'noteData': note}}}
            html = '<script>window.__INITIAL_STATE__=' + json.dumps(state) + ';</script>'
            with self.subTest(note_id=note_id), patch('media.document', return_value=html) as page:
                if note_id == code:
                    items = public_album(url)
                    self.assertEqual([item['url'] for item in items], [p['url'] for p in note['imageList']])
                    self.assertIn('iPhone', page.call_args.kwargs.get('user_agent', ''))
                else:
                    with self.assertRaisesRegex(Failure, 'unavailable'):
                        public_album(url)
