# API

All calls need the `X-Token` header and a local `Host`.

| Call | Result |
|------|--------|
| `GET /api/status` | scan state, progress, disk totals, volumes, folders with no permission |
| `POST /api/scan` | start a scan |
| `GET /api/tree?id=N` | rows of folder N (0 is the root) |
| `GET /api/biggest` | 50 largest files (100 MB or more) |
| `GET /api/groups` | size per tool group |
| `GET /api/snapshots` | saved scans, newest first |
| `GET /api/diff?since=NAME` | changed folders since that scan |
| `POST /api/reveal` `{"id": N, "file": "name"}` | show in Finder |
