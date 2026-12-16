#!/usr/bin/env python3
"""Stella Jams song splitter: runs on Maiden, home Wi-Fi only.
Upload a song file, Demucs splits it into vocals/drums/bass/guitar/piano/other, the player mixes them."""
import json, os, re, subprocess, sys, threading, time, uuid, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import chords as chordmod
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, unquote

HERE = os.path.dirname(os.path.abspath(__file__))
SONGS = os.path.join(HERE, 'songs')
PORT = int(os.environ.get('PORT', 8765))
MODEL = 'htdemucs_6s'
STEMS = ['vocals', 'drums', 'bass', 'guitar', 'piano', 'other']
os.makedirs(SONGS, exist_ok=True)
lock = threading.Lock()  # one split at a time keeps Maiden responsive
LIB = os.path.join(HERE, 'library.json')
ALLOWED = ('previews.cambridge-mt.com',)  # free sources the library may download from

UA = 'StellaJams/1.0 (family home practice app; python-urllib)'

def openverse_then_split(sid, oid):
    m = read_meta(sid)
    try:
        req = urllib.request.Request('https://api.openverse.org/v1/audio/%s/' % oid, headers={'User-Agent': UA})
        with urllib.request.urlopen(req, timeout=30) as r: d = json.load(r)
        url = d.get('url') or ''
        if urlparse(url).scheme != 'https': raise ValueError('no https file for this track')
        m['name'] = ((d.get('title') or 'Song') + ' – ' + (d.get('creator') or 'Unknown'))[:120]
        lic = (d.get('license') or '').upper()
        m['credit'] = '%s by %s · CC %s %s · via Openverse/%s' % (d.get('title'), d.get('creator'), lic, d.get('license_version') or '', d.get('source'))
        m['page'] = d.get('foreign_landing_url') or ''
        write_meta(sid, m)
        req = urllib.request.Request(url, headers={'User-Agent': UA})
        with urllib.request.urlopen(req, timeout=180) as r, open(os.path.join(SONGS, sid, m['file']), 'wb') as f:
            while True:
                b = r.read(1 << 20)
                if not b: break
                f.write(b)
    except Exception as e:
        m['status'] = 'error'; m['error'] = 'download failed: ' + str(e); write_meta(sid, m); return
    split(sid)

def fetch_then_split(sid, url):
    m = read_meta(sid)
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (StellaJams song mode)'})
        with urllib.request.urlopen(req, timeout=120) as r, open(os.path.join(SONGS, sid, m['file']), 'wb') as f:
            while True:
                b = r.read(1 << 20)
                if not b: break
                f.write(b)
    except Exception as e:
        m['status'] = 'error'; m['error'] = 'download failed: ' + str(e); write_meta(sid, m); return
    split(sid)

SPEEDS = {'0.5', '0.6', '0.7', '0.8', '0.9'}
_slow_lock = threading.Lock(); _slow_locks = {}
def slowed(f, sp):
    # pitch-preserving slow-down (ffmpeg atempo), cached next to the stem
    out = f[:-4] + '@' + sp + '.mp3'
    with _slow_lock: lk = _slow_locks.setdefault(out, threading.Lock())
    with lk:
        if not os.path.exists(out):
            tmp = out + '.tmp.mp3'
            r = subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-i', f, '-filter:a', 'atempo=' + sp, '-q:a', '4', tmp])
            if r.returncode != 0: return None
            os.replace(tmp, out)
    return out

def meta_path(sid): return os.path.join(SONGS, sid, 'meta.json')
def read_meta(sid):
    with open(meta_path(sid)) as f: return json.load(f)
def write_meta(sid, m):
    with open(meta_path(sid), 'w') as f: json.dump(m, f)

def split(sid):
    m = read_meta(sid)
    with lock:
        m['status'] = 'splitting'; m['started'] = time.time(); write_meta(sid, m)
        d = os.path.join(SONGS, sid)
        cmd = [sys.executable, '-m', 'demucs', '-n', MODEL, '--mp3', '--mp3-bitrate', '192', '-o', os.path.join(d, 'out'), os.path.join(d, m['file'])]
        r = subprocess.run(cmd, capture_output=True, text=True)
        base = os.path.splitext(m['file'])[0]
        outdir = os.path.join(d, 'out', MODEL, base)
        if r.returncode == 0 and all(os.path.exists(os.path.join(outdir, s + '.mp3')) for s in STEMS):
            for s in STEMS: os.replace(os.path.join(outdir, s + '.mp3'), os.path.join(d, s + '.mp3'))
            m['status'] = 'ready'
            threading.Thread(target=make_chords, args=(sid,), daemon=True).start()
        else:
            m['status'] = 'error'; m['error'] = (r.stderr or '')[-800:]
        m['took'] = round(time.time() - m['started']); write_meta(sid, m)

chord_jobs = set()
def make_chords(sid):
    if sid in chord_jobs: return
    chord_jobs.add(sid)
    try: chordmod.run(os.path.join(SONGS, sid))
    except Exception as e:
        with open(os.path.join(SONGS, sid, 'chords.json'), 'w') as f: json.dump({'error': str(e)}, f)
    finally: chord_jobs.discard(sid)

class H(BaseHTTPRequestHandler):
    def send(self, code, body, ctype='application/json', extra=None):
        if isinstance(body, (dict, list)): body = json.dumps(body).encode()
        elif isinstance(body, str): body = body.encode()
        self.send_response(code); self.send_header('Content-Type', ctype); self.send_header('Content-Length', str(len(body)))
        for k, v in (extra or {}).items(): self.send_header(k, v)
        self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
    def do_GET(self):
        p = urlparse(self.path).path
        if p in ('/', '/index.html'):
            with open(os.path.join(HERE, 'player.html'), 'rb') as f: return self.send(200, f.read(), 'text/html; charset=utf-8')
        if p == '/library':
            if os.path.exists(LIB):
                with open(LIB, 'rb') as f: return self.send(200, f.read())
            return self.send(200, {'G': [], 'R': []})
        if p == '/songs':
            out = []
            for sid in os.listdir(SONGS):
                try: m = read_meta(sid); m['id'] = sid; m.pop('error', None); out.append(m)
                except Exception: pass
            return self.send(200, sorted(out, key=lambda x: -x.get('added', 0)))
        mm = re.fullmatch(r'/status/([\w-]+)', p)
        if mm:
            try: return self.send(200, read_meta(mm.group(1)))
            except Exception: return self.send(404, {'error': 'not found'})
        mm = re.fullmatch(r'/chords/([\w-]+)', p)
        if mm:
            sid = mm.group(1); f = os.path.join(SONGS, sid, 'chords.json')
            if os.path.exists(f):
                with open(f, 'rb') as fh: return self.send(200, fh.read())
            try: ready = read_meta(sid).get('status') == 'ready'
            except Exception: return self.send(404, {'error': 'not found'})
            if ready: threading.Thread(target=make_chords, args=(sid,), daemon=True).start()
            return self.send(200, {'working': True})
        mm = re.fullmatch(r'/stem/([\w-]+)/(\w+)\.mp3', p)
        if mm and mm.group(2) in STEMS:
            f = os.path.join(SONGS, mm.group(1), mm.group(2) + '.mp3')
            sp = parse_qs(urlparse(self.path).query).get('speed', [''])[0]
            if os.path.exists(f) and sp in SPEEDS:
                f = slowed(f, sp)
            if f and os.path.exists(f):
                with open(f, 'rb') as fh: return self.send(200, fh.read(), 'audio/mpeg', {'Cache-Control': 'max-age=31536000'})
        self.send(404, {'error': 'not found'})
    def do_POST(self):
        u = urlparse(self.path)
        if u.path == '/upload':
            name = unquote(parse_qs(u.query).get('name', ['song'])[0])[:120]
            n = int(self.headers.get('Content-Length', 0))
            if not n or n > 200 * 1024 * 1024: return self.send(400, {'error': 'file missing or over 200 MB'})
            sid = uuid.uuid4().hex[:10]; d = os.path.join(SONGS, sid); os.makedirs(d)
            ext = os.path.splitext(name)[1].lower() or '.mp3'
            fname = 'input' + re.sub(r'[^.\w]', '', ext)
            with open(os.path.join(d, fname), 'wb') as f:
                left = n
                while left:
                    chunk = self.rfile.read(min(left, 1 << 20))
                    if not chunk: break
                    f.write(chunk); left -= len(chunk)
            write_meta(sid, {'name': os.path.splitext(name)[0], 'file': fname, 'status': 'waiting', 'added': time.time()})
            threading.Thread(target=split, args=(sid,), daemon=True).start()
            return self.send(200, {'id': sid})
        if u.path == '/selfupdate':
            cmd = 'sleep 1; curl -fsSL https://gwv8c9gjkb-pixel.github.io/stella-jams/update.sh | bash'
            try:
                subprocess.Popen(['systemd-run', '--user', '--collect', 'bash', '-c', cmd],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except Exception:
                subprocess.Popen(['setsid', 'bash', '-c', cmd], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            return self.send(200, {'ok': True})
        if u.path == '/openverse':
            n = int(self.headers.get('Content-Length', 0))
            try: oid = str(json.loads(self.rfile.read(n) if 0 < n < 10000 else b'{}').get('id', ''))
            except Exception: oid = ''
            if not re.fullmatch(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}', oid):
                return self.send(400, {'error': 'bad id'})
            sid = uuid.uuid4().hex[:10]; os.makedirs(os.path.join(SONGS, sid))
            write_meta(sid, {'name': 'Openverse song', 'file': 'input.mp3', 'status': 'downloading', 'added': time.time()})
            threading.Thread(target=openverse_then_split, args=(sid, oid), daemon=True).start()
            return self.send(200, {'id': sid})
        if u.path in ('/fetch', '/library'):
            n = int(self.headers.get('Content-Length', 0))
            body = self.rfile.read(n) if 0 < n < 5_000_000 else b''
            try: data = json.loads(body)
            except Exception: return self.send(400, {'error': 'bad json'})
            if u.path == '/library':
                if not isinstance(data, dict) or 'R' not in data: return self.send(400, {'error': 'bad library'})
                with open(LIB, 'w') as f: json.dump(data, f)
                return self.send(200, {'ok': True, 'songs': len(data['R'])})
            url = str(data.get('url', ''))
            if urlparse(url).scheme != 'https' or urlparse(url).hostname not in ALLOWED:
                return self.send(400, {'error': 'source not allowed'})
            sid = uuid.uuid4().hex[:10]; os.makedirs(os.path.join(SONGS, sid))
            write_meta(sid, {'name': str(data.get('name', 'Song'))[:120], 'file': 'input.mp3', 'status': 'downloading', 'added': time.time(), 'source': url})
            threading.Thread(target=fetch_then_split, args=(sid, url), daemon=True).start()
            return self.send(200, {'id': sid})
        mm = re.fullmatch(r'/delete/([\w-]+)', u.path)
        if mm:
            import shutil; shutil.rmtree(os.path.join(SONGS, mm.group(1)), ignore_errors=True)
            return self.send(200, {'ok': True})
        self.send(404, {'error': 'not found'})

if __name__ == '__main__':
    print(f'Stella Jams splitter on port {PORT}')
    ThreadingHTTPServer(('0.0.0.0', PORT), H).serve_forever()
