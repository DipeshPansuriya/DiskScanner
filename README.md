# Disk Scanner

Shows which folders use the most space on this Mac. It only reads. It never deletes or moves your files.

Status: prototype.

## Open it
Double-click `DiskScanner.command`. A browser tab opens and a scan starts (about 25 seconds).
To stop, close the Terminal window or press Ctrl+C. Needs Python 3, nothing else.

## Views
- **Folders**: tree, largest first. Files of 100 MB or more are listed by name.
- **By tool**: AI models, build output, package caches, Docker, app data, temporary files and more.
- **What grew**: change since an earlier scan. The last 30 scans are kept in `data/`.

## Good to know
- Sizes are space on disk. 1 GB = 1,000,000,000 bytes (Finder uses the same). `du -h` uses 1024.
- Copied files can share space (APFS clones). The folder total can then be larger than "Used".
- Some folders are protected by macOS and show "no permission". Full Disk Access is not required or requested.
- macOS may ask whether Terminal can read other apps' data. You can say no; those folders are then listed as no permission.
- Temporary folders change while tools run, so two scans can differ.

## Tests
`python3 -B -m unittest`
