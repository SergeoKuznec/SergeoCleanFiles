# SergeoCleanFiles

<img src="assets/icon.png" width="96" align="right" alt="icon">

A small desktop app that strips hidden personal and service metadata from files **before you send them out or upload them to the internet** (e-mail, clients, ChatGPT, etc.).

Everything runs **locally** - no files are ever sent anywhere. Your originals are never touched: the app works on copies.

## How it works

1. Drag files or folders into the window.
2. Press the black broom button.
3. Watch the progress bar reach 100%.
4. Press **Export** and pick a folder - cleaned copies go there (in a new `Cleaned <date>` folder).

After cleaning, every copy is **verified**: the app looks for the current user name, computer name, domain, the original author names and path-like text (`C:\Users\...`, `\\server\share`, `/Users/...`). Anything suspicious is shown as a warning.
Files that cannot be cleaned are **not exported** and the app tells you why.

## What gets removed

| Format | Cleaned |
|---|---|
| Word / Excel / PowerPoint (`docx xlsx pptx` + macro/template variants) | author, last modified by, company, manager, custom properties, thumbnail, revision ids (rsid), authors and dates of comments and tracked changes, absolute paths; metadata of embedded JPEG/PNG images |
| PDF | Info dictionary, XMP, annotation authors; the file is fully rewritten so old revisions are gone |
| JPEG | EXIF (incl. GPS, camera, owner), XMP, IPTC, comments, thumbnails - **lossless, no re-encoding** (only the rotation flag is kept) |
| PNG | text chunks, EXIF, timestamps |
| DXF (AutoCAD text) | last-saved-by, project name, hyperlink base, GUIDs |
| TIFF, WebP, GIF, HEIC | via [ExifTool](https://exiftool.org) if installed (or placed in `bin/`) |
| TXT / CSV / MD / JSON | nothing to clean; copied and scanned for identifiers |

## Honest limits

- **DWG** (binary AutoCAD) cannot be fully cleaned outside AutoCAD - the app refuses and says so.
- Old binary **doc / xls / ppt / rtf**: save as docx / xlsx / pptx first.
- Comments and tracked changes are anonymised but their **text stays** - review them yourself.
- Digital signatures become invalid after cleaning. Embedded objects, macros and links to local files are reported, not changed.
- The text *content* of a document (a name typed in the body) is of course not removed.
- No tool can promise 100%: use the verification result as a safety net, not as a guarantee.

## Download

Ready-made builds are on the [Releases](../../releases) page (macOS, Windows).
macOS: the app is not notarized - first launch: right-click -> Open.
Windows: the `.exe` is unsigned - SmartScreen may ask "More info -> Run anyway".

## Run from source

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt     # Windows: .venv\Scripts\pip
.venv/bin/python -m cleandata
```

Tests: `.venv/bin/pip install python-docx openpyxl python-pptx && .venv/bin/python tests/test_engine.py`

Python 3.10+. Dependencies: PySide6 (UI), pikepdf (PDF), Pillow (icon/tests only).

## Build

- macOS: `tools/build_mac.sh` -> `release/mac/<version>/`
- Windows: GitHub Actions (`.github/workflows/windows.yml`) builds on a tag `v*` or manually.

## License

MIT
