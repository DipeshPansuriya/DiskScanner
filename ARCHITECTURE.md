# Architecture

Python 3 standard library only.

| File | Job |
|------|-----|
| `diskscanner/scan.py` | Walks the Data volume (`/System/Volumes/Data`), so firmlinked paths are seen once. Allocated size, hard links once, no symlinks, one volume, cloud-only folders skipped. Top levels are read first, then subtrees go to at most 6 low-priority processes. |
| `diskscanner/report.py` | Tool groups (each folder takes its own rule, else its parent's), snapshots, growth, APFS facts from `diskutil`, `tmutil`, `sysctl`. |
| `diskscanner/suggest.py` | The `RULES` table and the suggestions. Read-only. Offers only items that pass the guard and the content check in `trash.py`; drops nested matches; counts a shared model file only for the one model that links to it. Worked out once per scan. |
| `diskscanner/trash.py` | Path guard, size/age/name check, `lsof` check, one-time confirm id, `/usr/bin/trash`, log. |
| `diskscanner/server.py` | Web server on 127.0.0.1, random port. |
| `diskscanner/static/` | The page. |

## Safety
- Host must be `127.0.0.1` or `localhost` with the right port (blocks DNS rebinding).
- A new random token per run is needed on every `/api/` call. It travels in the URL fragment.
- "Show in Finder" and "Move to Trash" take scan item ids, never paths.
- POST calls also need a local `Origin`.
- Moving needs a confirm id from the preview (one use, 5 minutes, dies with a new scan). Protection, links, identity (device, inode), in-use and age are checked again right before the move. A tiny window remains between that check and the move.
- The only file removal in the code is pruning its own snapshots beyond 30. User items are only ever moved to the Trash.
- Snapshots and `trash.log` are 0600 and gitignored. They hold paths.
- `DISKSCANNER_DATA` sets another data folder (used for testing).

## Limits
- Growth compares folders of 10 MB or more.
- Clone sharing is not detected per file.
