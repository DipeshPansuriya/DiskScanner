# Disk Scanner

Shows which folders use the most space on this Mac, and can move chosen items to the Trash.
It never deletes permanently and never empties the Trash.

Status: prototype.

## Open it
Double-click `DiskScanner.command`. A browser tab opens and a scan starts (about 25 seconds).
To stop, close the Terminal window or press Ctrl+C. Needs Python 3, nothing else.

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
