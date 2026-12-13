import pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).parents[1]))
from collect_commons import EXCLUDE, LICENCE_OK
import pytest

@pytest.mark.parametrize("t", ["Toyota Land Cruiser (J300)", "Toyota Camry (XV70)", "SEAT Leon", "Ford Motor Company",
    "Nissan at 2010 Australian International Motor Show", "Four-wheel drive vehicles", "Porsche 911 GT3 (992)"])
def test_real_cars_kept(t): assert not EXCLUDE.search(t)

@pytest.mark.parametrize("t", ["BMW E46 interiors", "Nissan automobile dashboards", "Toyota Land Cruiser in competition",
    "Ford Mustang model cars", "Toyota Land Cruiser logos", "BMW E30 engines", "Toy car"])
def test_non_exteriors_dropped(t): assert EXCLUDE.search(t)

@pytest.mark.parametrize("l,ok", [("CC BY-SA 4.0", 1), ("CC BY 2.0", 1), ("CC0", 1), ("Public domain", 1), ("CC BY-SA 3.0 de", 1),
    ("CC BY-NC 2.0", 0), ("CC BY-ND 4.0", 0), ("CC BY-NC-SA 3.0", 0), ("GFDL", 0), ("", 0), ("Fair use", 0)])
def test_licence(l, ok): assert bool(LICENCE_OK.match(l)) == bool(ok)


# ---- crash safety, throttling and retries, against a local server ----
import http.server, json, os, signal, subprocess, threading, time
import collect_commons as cc


class Server:
    """Serves whatever `script` says: a list of (status, headers, body) consumed per request, the last one repeating."""
    def __init__(s, script):
        s.hits = []; outer = s
        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(h):
                outer.hits.append((time.monotonic(), h.headers["User-Agent"]))
                st, hd, b = script[min(len(outer.hits), len(script)) - 1]
                h.send_response(st)
                for k, v in ({"Content-Length": str(len(b))} | hd).items(): h.send_header(k, v)
                h.end_headers(); h.wfile.write(b)
            def log_message(h, *a): pass
        s.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); s.url = f"http://127.0.0.1:{s.srv.server_port}/"
        threading.Thread(target=s.srv.serve_forever, daemon=True).start()


@pytest.fixture
def run(tmp_path, monkeypatch):
    r = cc.Run(tmp_path, 0.0); r.waits = []; monkeypatch.setattr(r, "wait", lambda s: r.waits.append(s)); return r

def test_retry_after_is_honoured_in_full(run):
    s = Server([(429, {"Retry-After": "300"}, b""), (200, {}, b"ok")])
    assert run.get(s.url) == b"ok" and 300 in run.waits and run.interval >= 0

def test_long_retry_after_stops_the_run(run):
    s = Server([(429, {"Retry-After": "86400"}, b"")])
    with pytest.raises(cc.Stop): run.get(s.url)
    assert len(s.hits) == 1

def test_retry_after_dates():
    assert cc.retry_after("Wed, 21 Oct 2015 07:28:00 GMT", now=1445412420) == 61
    assert cc.retry_after(None) == 0 and cc.retry_after("garbage") == 0 and cc.retry_after("7") == 7

def test_retries_are_bounded(run):
    s = Server([(500, {}, b"")])
    with pytest.raises(cc.GiveUp): run.get(s.url)
    assert len(s.hits) == cc.MAX_TRIES
    with pytest.raises(cc.Stop): run.get(s.url)  # the breaker ends a run in which everything fails
    assert len(s.hits) == cc.BREAKER

def test_missing_file_is_not_retried(run):
    s = Server([(404, {}, b"")])
    with pytest.raises(cc.GiveUp): run.get(s.url)
    assert len(s.hits) == 1

def test_truncated_body_is_retried(run):
    assert run.get(Server([(200, {"Content-Length": "10"}, b"abc"), (200, {}, b"whole")]).url) == b"whole"

def test_drip_feed_hits_the_deadline(run, monkeypatch):
    monkeypatch.setattr(cc, "REQUEST_DEADLINE", -1)
    with pytest.raises(TimeoutError): run.once(Server([(200, {}, b"x" * 10)]).url)

def test_user_agent_has_no_personal_data(run):
    s = Server([(200, {}, b"")]); run.get(s.url)
    assert "bot" in s.hits[0][1].lower() and "python" not in s.hits[0][1].lower() and "@" not in s.hits[0][1] and "autodex" not in s.hits[0][1].lower()


JPEG = b"\xff\xd8\xff" + b"0" * 100 + b"\xff\xd9"

def seed(root, url, n=6):
    c = cc.opendb(root); c.execute("INSERT INTO classes VALUES ('k', 1, '{}')")
    for i in range(n): cc.add(c, dict.fromkeys(cc.COLS, "") | {"pageid": i + 1, "class": "k", "uploader": f"u{i}", "thumb": url, "licence": "CC0"})
    return c

def test_killed_collector_resumes_and_lock_is_released(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path); root = tmp_path / "data/t"; root.mkdir(parents=True); (tmp_path / "c.csv").write_text("id,category\nk,K\n")
    s = Server([(200, {}, JPEG)]); c = seed(root, s.url)
    cmd = [sys.executable, cc.__file__, "download", "--set", "t", "--classes", "c.csv"]; st = ["status", "--set", "t", "--classes", "c.csv"]
    p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL)
    while len(list(root.glob("img/k/*.jpg"))) < 2: time.sleep(0.05); assert p.poll() is None
    assert cc.main(st) == 0 and cc.main(cmd[2:]) == 1  # running; a second collector refuses to start
    p.send_signal(signal.SIGKILL); p.wait()
    assert cc.main(st) == 4  # stopped, incomplete: detected although nothing cleaned up
    before = len(s.hits); assert subprocess.run(cmd, stdout=subprocess.DEVNULL).returncode == 0
    assert len(s.hits) - before <= 4 and cc.main(st) == 0
    rows = c.execute("SELECT DISTINCT sha256, status FROM files").fetchall()
    assert [tuple(r) for r in rows] == [(cc.hashlib.sha256(JPEG).hexdigest(), "ok")]

def test_stall_is_reported(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path); root = tmp_path / "data/t"; root.mkdir(parents=True); (tmp_path / "c.csv").write_text("id,category\nk,K\n"); seed(root, "x")
    held = cc.lock(root); r = cc.Run(root, 0); r.beat(force=True, progress=time.time() - cc.STALL - 1)
    assert cc.main(["status", "--set", "t", "--classes", "c.csv"]) == 3
    held.close()

def test_bad_file_is_given_up_after_max_attempts(tmp_path):
    s = Server([(200, {}, b"<html>")]); c = seed(tmp_path, s.url, 1); r = cc.Run(tmp_path, 0.0); a = type("A", (), {"root": tmp_path, "per_class": 5})
    for _ in range(cc.MAX_ATTEMPTS + 2): cc.cmd_download(a, r, c)
    assert len(s.hits) == cc.MAX_ATTEMPTS and not list(tmp_path.glob("img/k/*.jpg"))

def test_api_pace_stays_under_the_limits():
    assert (60 / cc.API_FASTEST <= 120 and 60 / cc.API_INTERVAL <= 60) if cc._contact else 60 / cc.API_INTERVAL < 10

def test_contact_validation(monkeypatch):
    for ok in ("bot-ops@example.org", "https://example.org/bot"):
        monkeypatch.setenv("COLLECTOR_CONTACT", ok); assert cc.contact() == ok
    for bad in ("not an address", "a@b", "x@y.org; evil", "http://insecure.example"):
        monkeypatch.setenv("COLLECTOR_CONTACT", bad)
        with pytest.raises(SystemExit): cc.contact()

def test_throttling_slows_the_pace_for_good(run):
    run.floor = run.interval = 1.0; run.fastest = .5; s = Server([(429, {"Retry-After": "1"}, b""), (200, {}, b"ok")])
    assert run.get(s.url) == b"ok" and run.floor == 1.5 and run.fastest == 1.5
