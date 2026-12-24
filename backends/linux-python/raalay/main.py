# main.py — isi entry point: argparse, resolve frontend, bind port, auto-login host.
# Dipisah dari raalay.py (shim) biar `python -m raalay` dan console-script pip
# jalan dari satu sumber yang sama, tanpa duplikasi logika.
import argparse
import json
import os
import signal
import sys
import threading
import urllib.request
import webbrowser

from . import config
from .api import Api
from . import ws as wsmod


def repo_root():
    # package dir -> repo root (naik 3 level dari backends/linux-python/raalay/main.py)
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.dirname(os.path.dirname(os.path.dirname(here)))


def resolve_frontend(explicit=None):
    if explicit:
        return os.path.abspath(explicit)
    cand = os.path.join(repo_root(), "frontend")
    if os.path.isdir(cand):
        return cand
    # install.sh copy ke ~/.local/share/raalay/frontend
    cand2 = os.path.expanduser("~/.local/share/raalay/frontend")
    if os.path.isdir(cand2):
        return cand2
    raise SystemExit("Folder frontend/ nggak ketemu. Pakai --frontend atau install.sh.")


def host_state_path():
    base = os.environ.get("XDG_RUNTIME_DIR") or os.path.expanduser("~/.cache/raalay")
    os.makedirs(base, mode=0o700, exist_ok=True)
    return os.path.join(base, "raalay-host.json")


def write_host_token_file(token, url):
    """Auto-login host: token ditulis ke file 0600 (docs ideas §3.2)."""
    path = host_state_path()
    try:
        os.remove(path)
    except OSError:
        pass
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"token": token, "url": url}, f)
    return path


def running_host_url():
    """URL UI host kalau RaaLay sudah jalan, selain itu None."""
    try:
        with open(host_state_path()) as f:
            state = json.load(f)
        base = state["url"].split("/?")[0]
        req = urllib.request.Request(
            base + "/api/auth/me", headers={"Authorization": "Bearer " + state["token"]})
        # tanpa proxy: ini selalu loopback
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=2) as r:
            if json.load(r).get("role") == "host":
                return state["url"]
    except (OSError, ValueError, KeyError):
        pass
    return None


def main():
    ap = argparse.ArgumentParser(prog="raalay", description="RaaLay host server (Linux)")
    ap.add_argument("--port", type=int, default=config.CONSTANTS["default_port"],
                    help="Port (default dari constants; kalau kepakai dicari kosong berikutnya)")
    ap.add_argument("--dir", default=None, help="Transfer root (default ~/RaaLay)")
    ap.add_argument("--password", default=os.environ.get("RAALAY_PASSWORD"),
                    help="Password guest (default: acak 8 karakter)")
    ap.add_argument("--frontend", default=None, help="Folder frontend (default: repo frontend/)")
    ap.add_argument("--no-browser", action="store_true", help="Jangan buka browser")
    args = ap.parse_args()

    # diklik lagi dari menu (tanpa argumen): buka UI yang sudah jalan
    if len(sys.argv) == 1:
        running = running_host_url()
        if running:
            print("RaaLay sudah jalan, membuka UI host.")
            webbrowser.open(running)
            return

    # transfer root
    root = os.path.abspath(os.path.expanduser(args.dir or ("~/" + config.CONSTANTS["transfer_dir_name"])))
    os.makedirs(root, exist_ok=True)  # root dibikin otomatis (docs ideas §2.2)

    frontend = resolve_frontend(args.frontend)
    api = Api(root=root, frontend_dir=frontend, password=args.password, platform="linux")
    api.hub = wsmod.WsHub()

    # port: cari kosong dari preferred
    from .server import RaalayServer
    server = None
    port_candidates = [args.port] + [p for p in range(config.CONSTANTS["port_range_min"],
                                                      config.CONSTANTS["port_range_max"] + 1)
                                     if p != args.port]
    last_err = None
    for port in port_candidates:
        try:
            server = RaalayServer(("0.0.0.0", port), api)
            api.port = port
            break
        except OSError as e:
            last_err = e
            continue
    if server is None:
        raise SystemExit("Nggak ada port kosong di %d-%d (%s)" % (
            config.CONSTANTS["port_range_min"], config.CONSTANTS["port_range_max"], last_err))

    # host token auto-login + tampil info start
    host_token, _ = api.auth.issue("host", "host")
    url = "http://127.0.0.1:%d/?host_token=%s" % (api.port, host_token)
    token_file = write_host_token_file(host_token, url)

    print("RaaLay v%s jalan." % config.CONSTANTS["version"])
    print("  Alamat LAN   : http://%s:%d/" % (api.host_ip, api.port))
    print("  UI host      : %s" % url)
    print("  Transfer root: %s" % root)
    print("  Password     : %s" % api.auth.password)
    print("  Token file   : %s" % token_file)
    sys.stderr.flush()

    if not args.no_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass

    def shutdown(signum, _frame):
        print("\nShutdown... notif klien WS (code 1001).")
        api.hub.shutdown_all()
        try:
            os.remove(token_file)
        except OSError:
            pass
        # server.shutdown() jangan dipanggil langsung di handler: handler jalan
        # di thread yang sama dengan serve_forever -> join() deadlock
        # (Ctrl-C/SIGTERM jadi nggak mati). Jalankan di thread terpisah.
        threading.Thread(target=server.shutdown, daemon=True).start()

    api.stop_hook = lambda: shutdown(None, None)
    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    try:
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        pass
    print("Bye.")