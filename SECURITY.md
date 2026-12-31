# Security policy

## Reporting a vulnerability
Please report privately: open the **Security** tab of this repository and choose **Report a
vulnerability** (GitHub private vulnerability reporting). Do not open a public issue for a
security problem.

Include what you did, what happened, what you expected, and the commit you used. This is a
single-maintainer project: reports are handled on a best-effort basis.

## Supported versions
Only the latest commit on `main`.

## What the project does today
- The web server listens on `127.0.0.1` only, checks the Host header and needs a per-run token
  for API calls.
- Items are moved to the Trash, never deleted permanently. Protected folders are refused
  (`diskscanner/trash.py`).

This is a prototype. Read the list in the confirmation dialog before you move anything.
