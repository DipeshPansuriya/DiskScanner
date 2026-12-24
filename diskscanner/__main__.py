import os
import webbrowser
from pathlib import Path

from .report import DATA_VOLUME
from .server import App, make_server


def main():
    data_dir = Path(__file__).resolve().parent.parent / "data"
    workers = min(6, max(2, (os.cpu_count() or 4) // 2))
    app = App(DATA_VOLUME, str(data_dir), os.path.expanduser("~"), workers)
    httpd = make_server(app)
    url = f"http://127.0.0.1:{httpd.server_address[1]}/#{app.token}"
    print(f"Disk Scanner is running.\n{url}\nClose this window or press Ctrl+C to stop.", flush=True)
    app.start_scan()
    if not os.environ.get("DISKSCANNER_NO_BROWSER"):
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
