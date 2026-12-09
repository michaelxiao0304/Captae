"""Loopback-only generated media for browser regression; never deploy as a service."""
import shutil, subprocess, sys, tempfile, threading
import os
from contextlib import contextmanager
from unittest.mock import patch
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from browser import WebApplication
from admin import Admin, password_hash
from server import Application, Store, ThreadedServer
from worker import Worker
from wsgiref.simple_server import make_server
with tempfile.TemporaryDirectory(prefix='captae-browser-') as tmp:
    root = Path(tmp); fixtures = root/'fixtures'; fixtures.mkdir()
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc=size=320x240:rate=4','-t','1','-loop','0',str(fixtures/'2.gif')],check=True)
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=0x007aff:s=320x240','-frames:v','1',str(fixtures/'1.jpg')],check=True)
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc=size=320x240:rate=12','-f','lavfi','-i','sine=frequency=440','-t','1','-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac','-movflags','+faststart',str(fixtures/'3.mp4')],check=True)
    @contextmanager
    def preview_source(url, domains, referer):
        with (fixtures / url.rsplit('/', 1)[-1]).open('rb') as stream:
            yield stream
    class Fixture:
        def probe(self, url, directory):
            if '/status/20' in url: return {'title': '纯文字', 'media': []}
            return {'title':'测试素材：图片、GIF、视频','media':[
                {'kind':kind, 'url':'https://pbs.twimg.com/'+name} for kind,name in
                zip(('image','image','video'),('1.jpg','2.gif','3.mp4'))]}
        def album(self, url, directory, media, entry):
            files=[]
            for n,mime in enumerate(('image/jpeg','image/gif','video/mp4'),1):
                if entry and entry != n: continue
                name = ('1.jpg','2.gif','3.mp4')[n-1]; shutil.copyfile(fixtures/name,directory/name)
                files.append({'name':name,'kind':'video' if n==3 else 'image','mime':mime})
            return files
    store = Store(root/'work'); worker=Worker(store,Fixture())
    stop = threading.Event()
    def run():
        while not stop.is_set():
            if not worker.step(): stop.wait(.1)
    thread = threading.Thread(target=run)
    thread.start()
    app = WebApplication(Application(store,lambda code:'local-only'),{'127.0.0.1','localhost'})
    if os.environ.get('CAPTAE_BILLING_FIXTURE') == '1':
        app.admin = Admin(app.api, password_hash('fixture-admin'))
    print('Fixture-only browser test server http://127.0.0.1:8791/captae/',flush=True)
    try:
        with patch('previews.response', preview_source), make_server('127.0.0.1',8791,app,server_class=ThreadedServer) as server:
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        thread.join()
