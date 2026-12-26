import io
import json
import shutil
import subprocess
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from previews import make_previews
from worker import run_command


@unittest.skipUnless(shutil.which('ffmpeg'), 'requires FFmpeg')
class Previews(unittest.TestCase):
    def test_images_and_real_video_first_frames_are_available_before_download(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            video = root / 'source.mp4'
            subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=red:s=96x64:r=2',
                            '-t', '1', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', str(video)], check=True)
            photo = root / 'source.jpg'
            subprocess.run(['ffmpeg', '-v', 'error', '-i', str(video), '-frames:v', '1', str(photo)], check=True)
            @contextmanager
            def response(url, domains, referer):
                yield io.BytesIO((video if url.endswith('mp4') else photo).read_bytes())
            entries = [{'n': 1, 'kind': 'image'}, {'n': 2, 'kind': 'video'}]
            info = {'media': [{'kind': 'image', 'url': 'https://pbs.twimg.com/a.jpg'},
                              {'kind': 'video', 'url': 'https://video.twimg.com/a.mp4'}]}
            with patch('previews.response', response):
                make_previews(info, entries, 'https://x.com/demo/status/123', root, run_command)
            self.assertEqual([e['preview'] for e in entries], ['image', 'frame'])
            for n in (1, 2):
                target = root / f'preview-{n}.jpg'
                self.assertTrue(target.read_bytes().startswith(b'\xff\xd8'))
                self.assertLess(target.stat().st_size, 512 * 1024)
            self.assertFalse((root / 'video.mp4').exists(), 'preview must not mark a full download complete')
            sample_dir = root / 'preview-sample'; sample_dir.mkdir()
            sample = sample_dir / 'sample.mp4'; shutil.copyfile(video, sample)
            entries = [{'n': 0, 'kind': 'video'}]
            make_previews({'_preview_file': str(sample)}, entries, 'https://x.com/demo/status/123', root, run_command)
            self.assertEqual(entries[0]['preview'], 'frame')
            self.assertTrue((root / 'preview-0.jpg').read_bytes().startswith(b'\xff\xd8'))

    def test_untrusted_or_broken_preview_does_not_fail_the_job(self):
        with tempfile.TemporaryDirectory() as tmp:
            entries = [{'n': 0, 'kind': 'video'}]
            with patch('previews.response') as response:
                make_previews({'thumbnail': 'http://127.0.0.1/private'}, entries,
                              'https://x.com/demo/status/123', Path(tmp), run_command)
            response.assert_not_called()
            self.assertNotIn('preview', entries[0])

    def test_incomplete_probe_retries_original_and_does_not_mask_a_broken_video(self):
        from media import Failure
        video = 'https://v3.douyinvod.com/a.mp4'
        cover = 'https://p3.douyinpic.com/a.jpg'
        info = {'media': [{'kind': 'video', 'url': video, 'thumbnail': cover}],
                '_preview_samples': {1: b'incomplete'}}
        for valid, expected in [(b'video', 'frame'), (b'cover', 'cover')]:
            with self.subTest(expected=expected), tempfile.TemporaryDirectory() as tmp:
                inputs = []
                def render(command, *_):
                    inputs.append(Path(command[command.index('-i') + 1]).read_bytes())
                    if inputs[-1] != valid:
                        raise Failure('no_media')
                    Path(command[-1]).write_bytes(b'jpeg')
                entries = [{'n': 1, 'kind': 'video'}]
                with patch('previews.response', side_effect=lambda url, *_: io.BytesIO(
                        b'video' if url == video else b'cover')):
                    make_previews(info, entries, 'https://www.douyin.com/video/123', Path(tmp), render)
                self.assertEqual(inputs, [b'incomplete', b'video'] + ([b'cover'] if expected == 'cover' else []))
                self.assertEqual(entries[0].get('preview'), expected)
