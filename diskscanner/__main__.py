import os
import tempfile
import webbrowser
from pathlib import Path

from .report import DATA_VOLUME
from .server import App, make_server
from .trash import Bin, Guard


def main():
    project = Path(__file__).resolve().parent.parent
    data_dir = str(os.environ.get("DISKSCANNER_DATA") or project / "data")
    home = os.path.expanduser("~")
    hubs = [os.path.dirname(os.path.realpath(f"{home}/.agents/hub"))]
    extra = os.environ.get("DISKSCANNER_PROJECTS", "").split(os.pathsep)
    projects = [os.path.abspath(os.path.expanduser(p)) for p in extra if p]
    tmp = os.path.realpath(tempfile.gettempdir())
    if not tmp.startswith("/private/var/folders/"):
        tmp = "/private/tmp"
    guard = Guard(
        home,
        hubs=[h for h in hubs if h.startswith(f"{home}/")],
        own=str(project),
        tmp=tmp,
        projects=projects,
    )
    workers = min(6, max(2, (os.cpu_count() or 4) // 2))
    app = App(DATA_VOLUME, data_dir, home, workers, Bin(guard, data_dir))
    httpd = make_server(app)
    url = f"http://127.0.0.1:{httpd.server_address[1]}/#{app.token}"
    print(
        f"Disk Scanner is running.\n{url}\nClose this window or press Ctrl+C to stop.",
        flush=True,
    )
    app.start_scan()
    if not os.environ.get("DISKSCANNER_NO_BROWSER"):
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass  # Ctrl+C is the normal way to stop
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
