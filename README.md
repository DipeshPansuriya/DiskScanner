# Disk Scanner

A small local web app for macOS that shows which folders use the most disk space, and can move chosen
items to the Trash. It is for Mac users, developers in particular, who want to see where the space went
before removing anything. It never deletes your items permanently and never empties the Trash.

Status: prototype.

## What works today
- A scan of the Data volume, shown as Folders, By tool, What grew and Suggestions views.
- "Show in Finder" and "Move to Trash", with a preview dialog and a protection check.
- Everything is served on `127.0.0.1` from your own machine.

## What it does not do
- macOS only. No Windows or Linux support.
- No packaged app or installer; you run it from the source folder.
- It does not free space by itself: you empty the Trash in Finder.
- Some folders stay unreadable without macOS permissions, so totals can be incomplete.

## Requirements
- macOS with `/usr/bin/trash` (used to move items to the Trash).
- Python 3. No third-party packages.

## Install and run
```sh
git clone https://github.com/DipeshPansuriya/DiskScanner.git
cd DiskScanner
./DiskScanner.command      # or: python3 -m diskscanner
```

You can also double-click `DiskScanner.command` in Finder. A browser tab opens and a scan starts.
Scan time depends on how much is on the disk. To stop, close the Terminal window or press Ctrl+C.

## Example
1. Start the app and wait for the scan to finish.
2. Open **Suggestions** and look at **Safe to clear**.
3. Tick a row, choose Move to Trash, and read the dialog before you confirm.
4. Empty the Trash in Finder when you are sure.

## Configuration
Environment variables, both optional:

| Variable | Effect |
|----------|--------|
| `DISKSCANNER_DATA` | folder for snapshots and `trash.log` (default: `data/` in the project) |
| `DISKSCANNER_PROJECTS` | extra project roots to protect, separated by `:` (the folders that hold this app are already protected) |
| `DISKSCANNER_NO_BROWSER` | set to any value to not open a browser tab; open the printed URL yourself |

## Move to Trash
Use the button on a row, or tick several rows. A dialog shows path, size, last change and what each item is.
Space is freed only after you empty the Trash in Finder. To restore an item, drag it out of the Trash.

It refuses:
- anything outside your home folder, `/Applications`, `/opt` and temporary folders
- your main folders (home, Desktop, Documents, Downloads, Library and its direct folders, project roots)
- `.ssh`, `.claude`, `.agents`, Keychains, the agent hub, this app
- anything that is or contains a `.env` file or a `.git` folder, and links
- items a program has open, or changed in the last 10 minutes

A lock marks rows that are protected by their location. Other reasons appear in the dialog.
Every move is written to `data/trash.log`.

## Views
- **Folders**: tree, largest first. Files of 100 MB or more are listed by name.
- **By tool**: AI models, build output, package caches, Docker, app data, temporary files and more.
- **What grew**: change since an earlier scan. The last 30 scans are kept in `data/`.
- **Suggestions**: what you could delete, 100 MB and up. **Safe to clear** is built or downloaded again by itself.
  **Check first** you may still want. Nothing is preselected; moving uses the same check and Trash dialog.
  Temporary build copies and unknown folders that grew are shown for information only.
  "Last opened" is approximate. To add a rule, add one line to `RULES` in `diskscanner/suggest.py`.

## Good to know
- Sizes are space on disk. 1 GB = 1,000,000,000 bytes (Finder uses the same). `du -h` uses 1024.
- Copied files can share space (APFS clones). The folder total can then be larger than "Used".
- Some folders are protected by macOS and show "no permission". Full Disk Access is not required or requested.
- macOS may ask whether Terminal can read other apps' data. You can say no; those folders are then listed as no permission.
- Temporary folders change while tools run, so two scans can differ.

- The in-use check sees your own programs, not ones run by the system or another user.

## Tests
`python3 -B -m unittest`

## Project layout
| Path | Content |
|------|---------|
| `diskscanner/` | scanner, reports, suggestion rules, Trash guard, web server |
| `diskscanner/static/` | the web page |
| `tests/` | unit tests |

## More
- [Architecture](ARCHITECTURE.md)
- [Local API](API.md)
- [Contributing](CONTRIBUTING.md)
- [Security policy](SECURITY.md)

## License
MIT. See [LICENSE](LICENSE).
