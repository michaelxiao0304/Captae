"""Shared-host guards. Unit tests never allocate large amounts of memory."""
import io
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import douyin
from media import Failure
from server import Store
from worker import Worker, Engine


class ResourceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = Store(self.root, routing=True)

    def test_waiting_claim_is_unique_and_recoverable(self):
        owner = 'web:owner'
        self.store.billing.set_enabled(True)
        token = self.store.billing.issue(1, 'test')[0]['token']
        jid = self.store.create(owner, dict(text='https://www.douyin.com/video/12',
                                            requestId='queue-memory', accessToken=token))['id']
        for lane in ('probe', 'download'):
            job = self.store.claim('local', lane)
            self.store.hold(job, True)
            self.assertEqual(self.store.list_jobs(owner)[0]['state'], lane + '_queued')
            self.assertIsNone(self.store.claim('local', lane))
            if lane == 'probe':
                self.assertEqual(self.store.billing.tokens()[0]['state'], 'reserved')
                self.store.hold(job, False)
                self.store.update(jid, state='select', choices=json.dumps(dict(
                    entries=[dict(n=1, kind='video')], qualities=[dict(label='720p')])))
                self.store.select(owner, jid, dict(entries=[1], quality='720p'))
        self.store.billing.recover('local')
        self.assertEqual(self.store.claim('local', 'download')['quality'], '720p')
        self.assertEqual(self.store.billing.tokens()[0]['state'], 'used')

    def test_memory_and_pressure_admission(self):
        from media_guard import Pressure
        p = Pressure()
        self.assertTrue(p.admit(290, 0, 112, 0))
        self.assertFalse(p.admit(290, 0, 160, 1))
        self.assertFalse(p.admit(250, 0, 80, 2))
        self.assertFalse(p.admit(320, 0, 80, 3))
        self.assertFalse(p.admit(320, 0.5, 80, 31))
        for now in range(32, 62):
            self.assertFalse(p.admit(320, 0, 80, now))
        self.assertTrue(p.admit(320, 0, 80, 62))
        self.assertFalse(p.admit(400, 1, 80, 63))
        self.assertFalse(p.admit(400, 0, 80, 64))
        self.assertTrue(p.admit(232, 0, 32, 64))
        self.assertFalse(p.admit(185, 0, 32, 65))
        self.assertTrue(p.abort(159, 0, 66))
        self.assertFalse(p.abort(300, 1.2, 67))
        self.assertFalse(p.abort(300, 1.2, 69))
        self.assertTrue(p.abort(310, 1.3, 71))

    def test_successful_work_does_not_force_30_seconds_between_items(self):
        from media_guard import Pressure
        p = Pressure()
        self.assertTrue(p.admit(288, 0, 112, 0))
        self.assertFalse(p.abort(193, 0, 1))
        self.assertTrue(p.admit(288, 0, 112, 2))

    def test_idle_queue_counts_recovery_without_touching_inflight_commands(self):
        import media_guard as guard
        worker = Worker(self.store, Engine())
        group = guard.Group(self.root)
        group.pressure.observe(220, 1, 0)
        with patch.object(guard, '_guard', group), patch.object(guard, 'sample', return_value=(280, 0)) as sample, \
                patch('time.monotonic') as clock:
            with group.slot:
                self.assertFalse(worker.step('probe'))
                sample.assert_not_called()
            for t in range(1, 48):
                clock.return_value = t
                self.assertFalse(worker.step('probe'))
            self.assertTrue(group.pressure.admit(280, 0, 112, 48))

    def test_quiet_recovery_tolerates_small_dip_but_never_starts_heavy_work_below_threshold(self):
        from media_guard import Pressure
        p = Pressure()
        p.observe(210, 1, 0)
        for t in range(1, 46):
            self.assertFalse(p.admit(255 if t == 44 else 280, 0, 112, t))
        self.assertFalse(p.admit(255, 0, 80, 46))
        self.assertFalse(p.admit(270, 0, 112, 47))
        self.assertTrue(p.admit(280, 0, 112, 48))

    def test_guarded_album_prefers_small_previews_and_keeps_original(self):
        import media_guard as guard
        from previews import make_previews
        thumb = 'http://sns-img-qc.xhscdn.com/preview'
        original = 'https://sns-img-qc.xhscdn.com/original'
        item = dict(kind='image', url=original, thumbnail=thumb)
        group = guard.Group(self.root)
        for size in (200, 600 * 1024):
            def render(command, *args):
                self.assertEqual(args[-1] < guard.HEAVY, size == 200)
                Path(command[-1]).write_bytes(b'jpeg')
            with patch.object(guard, '_guard', group), patch.object(guard, 'sample', return_value=(300, 0)), \
                    patch('previews.response', return_value=io.BytesIO(b'a' * size)) as fetch:
                entries = [dict(n=1, kind='image')]
                make_previews({'media': [item]}, entries, 'https://www.xiaohongshu.com/explore/a', self.root, render)
                self.assertEqual(fetch.call_args.args[0], thumb.replace('http:', 'https:'))
                self.assertEqual(entries[0]['preview'], 'image')
                self.assertEqual(item['url'], original)

    def test_preview_survives_observed_pressure_spike_but_stops_on_sustained_pressure(self):
        import media_guard as guard
        from unittest.mock import Mock
        group = guard.Group(self.root)
        now = 0
        def sleep(seconds):
            nonlocal now
            now += seconds
        def readings():
            return 280, 1.2 if now < 12 or now >= 14 else 0.8
        with patch.object(guard, '_guard', group), patch.object(guard, 'sample', readings), \
                patch('time.monotonic', lambda: now), patch('time.sleep', sleep), \
                patch.object(group, 'run', return_value=b'preview') as run, \
                guard.job(Mock(), {}), guard.previews():
            self.assertEqual(guard.run(48, None), b'preview')
            now = 14
            with self.assertRaisesRegex(Failure, 'busy'):
                guard.run(48, None)
            self.assertEqual(run.call_count, 1)
            self.assertTrue(guard.preview_expired())
            self.assertLessEqual(now, 32)

    def test_recovery_window_does_not_consume_the_entire_preview_allowance(self):
        import media_guard as guard
        from unittest.mock import Mock
        group = guard.Group(self.root)
        group.pressure.observe(260, 1.5, 0)
        now = 0
        def sleep(seconds):
            nonlocal now
            now += seconds
        with patch.object(guard, '_guard', group), patch.object(guard, 'sample', return_value=(280, 0)), \
                patch('time.monotonic', lambda: now), patch('time.sleep', sleep), \
                patch.object(group, 'run', return_value=b'frame'), guard.job(Mock(), {}), guard.previews():
            self.assertEqual(guard.run(80, None), b'frame')
            self.assertEqual(now, 45)
            # The next cold start still has a short limit for sustained pressure.
            group.pressure.observe(260, 1.5, now)
            now += 1
            with patch.object(guard, 'sample', return_value=(280, 0.3)), self.assertRaisesRegex(Failure, 'busy'):
                guard.run(80, None)
            self.assertLessEqual(now, 71)
        group.pressure.observe(260, 1.5, now)
        start = now
        with patch.object(guard, '_guard', group), patch.object(guard, 'sample', return_value=(280, 0)), \
                patch('time.monotonic', lambda: now), patch('time.sleep', sleep), \
                patch.object(guard, 'WAIT_LIMIT', 5), guard.job(Mock(), {}), guard.previews():
            with self.assertRaisesRegex(Failure, 'busy'):
                guard.run(80, None)
            self.assertEqual(now - start, 5)

    def test_paused_cli_does_not_block_an_already_resolved_public_video(self):
        import media_guard as guard
        group = guard.Group(self.root)
        group.pressure.observe(244, 0, 1)
        album = [dict(kind='video', url='https://v.xhscdn.com/public.mp4')]
        engine = Engine()
        with patch.object(guard, '_guard', group), patch('worker.public_album', return_value=album), \
                patch.object(engine, 'cli_json', side_effect=Failure('busy')) as cli:
            info = engine.probe('https://www.xiaohongshu.com/explore/a', self.root)
            self.assertEqual(info['media'], album)
            cli.assert_not_called()

    def test_public_bilibili_fallback_when_cli_would_have_to_wait(self):
        import media_guard as guard
        url = 'https://www.bilibili.com/video/BV17x411w7KC?p=2'
        engine = Engine()
        info = {'title': 'part 2'}
        group = guard.Group(self.root)
        with patch.object(guard, '_guard', group), patch.object(guard, 'sample', return_value=(265, 0)), \
                patch.object(engine, 'cli_json', side_effect=Failure('busy')) as cli, \
                patch('worker.bilibili_resolve', return_value={'info': info, 'streams': ['v', 'a']}) as resolver, \
                patch.object(engine, 'video_streams') as streams:
            self.assertEqual(engine.probe(url, self.root), info)
            engine.download(url, self.root, 0, '360p')
            resolver.assert_called_with(url, 0, '360p')
            streams.assert_called_once_with(url, self.root, ['v', 'a'])
            cli.assert_not_called()

    def test_public_path_cannot_drop_a_selected_cli_quality(self):
        import media_guard as guard
        url = 'https://www.bilibili.com/video/BV17x411w7KC?p=2'
        engine = Engine()
        group = guard.Group(self.root)
        with patch.object(guard, '_guard', group), patch.object(guard, 'sample', return_value=(265, 0)), \
                patch('worker.bilibili_resolve', side_effect=Failure('bad_selection')), \
                patch.object(engine, 'cli_json', side_effect=Failure('busy')) as cli:
            with self.assertRaisesRegex(Failure, 'busy'):
                engine.download(url, self.root, 0, '1080p')
            self.assertIn('1080p', cli.call_args.args[3])

    def test_recover_on_quiet_smaller_host_without_relaxing_reserve(self):
        from media_guard import Pressure
        p = Pressure()
        self.assertFalse(p.admit(251, 1.1, 112, 0))
        self.assertFalse(p.admit(280, 0, 112, 6))
        self.assertFalse(p.admit(280, .3, 112, 48))
        for now in range(50, 95):
            self.assertFalse(p.admit(280, 0, 112, now))
        self.assertFalse(p.admit(280, 0, 128, 95))
        self.assertTrue(p.admit(280, 0, 112, 95))
        self.assertFalse(p.admit(271, 0, 112, 100))

    def test_1080p_transcode_does_not_use_the_large_frame_buffer(self):
        import media_guard as guard
        streams = json.dumps(dict(streams=[dict(codec_type='video', codec_name='hevc', width=1080, height=1920)]))
        def run(args, *rest):
            if args[0] == 'ffprobe':
                return streams
            Path(args[-1]).write_bytes(b'ok')
        with patch.object(guard, 'enabled', return_value=True), patch('worker.run_command', side_effect=run) as cmd:
            Engine.compatible_video(self.root / 'in', self.root, self.root / 'out')
        args = cmd.call_args.args[0]
        self.assertIn('rc-lookahead=1:sync-lookahead=0:bframes=1', args)
        self.assertNotIn('scale', str(args))

    def test_compatible_same_resolution_wins_without_dropping_other_qualities(self):
        play = 'https://aweme.snssdk.com/aweme/v1/play/?video_id=abcdef&ratio=720p'
        samples = [(720, b'hevc', False), (720, b'avc', True), (540, b'low', True)]
        with patch('douyin.probe_video', side_effect=samples):
            variants, prefix = douyin.video_variants(play, 'https://www.douyin.com/video/123', 100, None)
        self.assertEqual(list(variants), ['720p', '540p'])
        self.assertEqual(variants['720p'], [play.replace('720p', '1080p')])
        self.assertEqual(prefix, b'avc')

    def test_domestic_conversion_budget_and_passthrough(self):
        import media_guard
        dst = self.root / 'video.mp4'
        def run(args, *rest):
            if args[0] == 'ffprobe':
                return json.dumps({'streams': [video, {'codec_type': 'audio', 'codec_name': audio}]})
            dst.write_bytes(b'ok')
        for codec, audio, size in [('hevc', 'aac', 720), ('h264', 'mp3', 1080), ('h264', 'aac', 2160)]:
            video = dict(codec_name=codec, codec_type='video', pix_fmt='yuv420p', width=size, height=size * 16 // 9)
            with patch.object(media_guard, 'enabled', return_value=True), patch('worker.run_command', side_effect=run) as runner:
                Engine.compatible_video(self.root / 'src', self.root, dst)
            args = runner.call_args.args[0]
            self.assertEqual(args[args.index('-c:a')+1], 'copy' if audio == 'aac' else 'aac')
            if codec == 'hevc':
                self.assertIn('rc-lookahead=3:sync-lookahead=0', args)
                self.assertEqual(args[args.index('-threads:v')+1], '1')
                self.assertEqual(args[args.index('-threads')+1], '1')
            else:
                self.assertEqual(args[args.index('-c:v')+1], 'copy')
                self.assertNotIn('-preset', args)

    def test_interruption_reuses_source_and_only_one_receipt(self):
        import media_guard as guard
        owner = 'web:tester'
        self.store.billing.set_enabled(True)
        token = self.store.billing.issue(1, 'unique')[0]['token']
        jid = self.store.create(owner, dict(text='https://www.douyin.com/video/12',
                                            requestId='guard-001', accessToken=token))['id']
        self.store.update(jid, state='select', choices=json.dumps(dict(
            entries=[dict(n=i, kind='video') for i in [1, 2]], qualities=[dict(label='720p')])))
        self.store.select(owner, jid, dict(entries=[1, 2], quality='720p'))
        sources, conversions = [], []
        store = self.store

        class Video:
            def download(self, url, stage, entry, quality):
                sources.append(entry)
                src = stage / 'src'
                src.write_bytes(b'source')
                def convert(group):
                    conversions.append((entry, quality))
                    if len(conversions) == 2:
                        raise guard.Interrupted()
                    (stage / 'video.mp4').write_bytes(src.read_bytes())
                guard.run(112, convert)

        class Lane(guard.Group):
            def run(self, limit, execute):
                return execute(self)

        seen = []
        def on_wait(_):
            seen.append(store.list_jobs(owner)[0])
            self.assertIsNone(store.claim('local', 'download'))

        with patch.object(guard, '_guard', Lane(self.root)), patch.object(guard, 'sample', side_effect=[
                (320, 0), (320, 0), (260, 0), (320, 0)]), patch('media_guard.time.sleep', on_wait):
            Worker(store, Video()).step('download')
        self.assertEqual(sources, [1, 2])
        self.assertEqual(conversions, [(1, '720p'), (2, '720p'), (2, '720p')])
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0]['state'], 'download_queued')
        self.assertEqual([f['entry'] for f in seen[0]['files']], [1])
        result = store.list_jobs(owner)[0]
        self.assertEqual(result['state'], 'ready')
        self.assertEqual([f['entry'] for f in result['files']], [1, 2])
        self.assertEqual(store.billing.tokens()[0]['state'], 'used')

    def test_wait_exhaustion_releases_probe_token_and_never_executes(self):
        import media_guard as guard
        self.store.billing.set_enabled(True)
        token = self.store.billing.issue(1, 'wait')[0]['token']
        self.store.create('web:a', dict(text='https://www.douyin.com/video/12',
                                        requestId='guard-002', accessToken=token))
        class Probe:
            def probe(self, url, root):
                guard.run(112, lambda group: None)
        with patch.object(guard, '_guard', guard.Group(self.root)), patch.object(guard, 'WAIT_LIMIT', 0), \
                patch.object(guard, 'sample', return_value=(140, 0)), patch('media_guard.time.sleep') as sleep:
            Worker(self.store, Probe()).step()
        sleep.assert_not_called()
        self.assertEqual(self.store.list_jobs('web:a')[0]['error'], 'busy')
        self.assertEqual(self.store.billing.tokens()[0]['state'], 'available')
        self.assertFalse((self.root / 'media').exists())

    def test_pressure_recovery_and_retry_budget(self):
        import media_guard as guard
        group = guard.Group(self.root)
        with patch.object(guard, '_guard', group), guard.job(self.store, {}), \
                patch.object(guard, 'sample', return_value=(321, 0)), \
                patch.object(group, 'run', side_effect=guard.Interrupted) as run:
            with self.assertRaisesRegex(Failure, 'busy'):
                guard.run(112, lambda group: None)
            self.assertEqual(run.call_count, 2)
            self.assertFalse(group.slot.locked())

    def test_probe_and_download_never_run_children_together(self):
        import media_guard as guard
        group = guard.Group(self.root)
        entered, release = threading.Event(), threading.Event()
        def execute(_):
            entered.set()
            release.wait(3)
        def active():
            with guard.job(self.store, {}):
                guard.run(112, execute)
        with patch.object(guard, '_guard', group), patch.object(guard, 'sample', return_value=(400, 0)), \
                patch.object(group, 'run', side_effect=lambda limit, run: run(group)):
            thread = threading.Thread(target=active)
            thread.start()
            try:
                self.assertTrue(entered.wait(2))
                with patch.object(guard, 'WAIT_LIMIT', 0), guard.job(self.store, {}):
                    with self.assertRaisesRegex(Failure, 'busy'):
                        guard.run(80, lambda _: self.fail('second command admitted'))
            finally:
                release.set()
                thread.join(4)
            self.assertFalse(thread.is_alive())
            self.assertFalse(group.slot.locked())

    def test_guard_requires_delegated_worker(self):
        import media_guard as guard
        for value in ('0::/', '5:memory:/system.slice/test.service/manager'):
            with patch.dict('os.environ', CAPTAE_MEDIA_GUARD='1'), patch.object(Path, 'read_text', return_value=value):
                with self.assertRaises(RuntimeError):
                    guard.initialize()

    def test_no_silent_downgrade_when_source_is_oversized(self):
        import media_guard as guard
        streams = json.dumps(dict(streams=[dict(codec_type='video', codec_name='hevc', width=3840, height=2160)]))
        with patch.object(guard, 'enabled', return_value=True), patch('worker.run_command', return_value=streams) as cmd:
            with self.assertRaisesRegex(Failure, 'unsupported_media'):
                Engine.compatible_video(self.root / 'in', self.root, self.root / 'out')
            self.assertEqual(cmd.call_count, 1)
