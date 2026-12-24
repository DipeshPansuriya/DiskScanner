# Architecture

Python 3 standard library only.

| File | Job |
|------|-----|
| `diskscanner/scan.py` | Walks the Data volume (`/System/Volumes/Data`), so firmlinked paths are seen once. Allocated size, hard links once, no symlinks, one volume, cloud-only folders skipped. Top levels are read first, then subtrees go to at most 6 low-priority processes. |
| `diskscanner/report.py` | Tool groups (each folder takes its own rule, else its parent's), snapshots, growth, APFS facts from `diskutil`, `tmutil`, `sysctl`. |
| `diskscanner/server.py` | Web server on 127.0.0.1, random port. |
| `diskscanner/static/` | The page. |

## Safety
- Host must be `127.0.0.1` or `localhost` with the right port (blocks DNS rebinding).
- A new random token per run is needed on every `/api/` call. It travels in the URL fragment.
- "Show in Finder" takes a scan item id, never a path.
- The only file removal in the code is pruning its own snapshots beyond 30.
- Snapshots are 0600 and gitignored. They hold folder paths.

## Limits
- Growth compares folders of 10 MB or more.
- Clone sharing is not detected per file.
