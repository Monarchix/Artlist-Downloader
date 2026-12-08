# <img src="assets/logo.svg" width="36" height="36" align="top" alt=""> Usage guide

- [Buttons at a glance](#buttons-at-a-glance)
- [Shortcuts](#shortcuts)
- [Footage](#footage)
- [Settings](#settings)
- [Command line](#command-line)
- [Troubleshooting](#troubleshooting)

---

## Buttons at a glance

| Where | What you get |
|---|---|
| Any track row | A colored download button: **green** = music, **pink** = SFX, **blue** = footage |
| Bottom right | **⬇ Download all** for the current page or pack |
| Footage clip | **Download** → pick a resolution → saved to `Footage/<Clip name>/` |
| Footage pack (story page) | One click downloads every clip in the pack |
| Footage page | Its related SFX download into the same folder as the clip |
| **Yellow** button with ✓ | Already downloaded. Click opens its folder |

While a file is downloading its button is dimmed and ignores extra clicks.

After each download a **"Saved"** toast appears and, with the [helper](INSTALL.md#3-optional-the-helper),
the folder opens in Explorer. Turn that off under **Settings → Download folders →
"Auto-open folder after download"**.

## Shortcuts

| Do this | To |
|---|---|
| **Shift + click** a yellow button | Download it again |
| **Shift + click** Download all | Include items you already have |
| **Alt + click** a button | Copy its download link instead of saving |

## Footage

Footage is saved from the **preview** stream the page plays (HLS), joined into one file.
Pick the resolution when you click **Download**; the full-quality source files need a
paid Artlist account and aren't available in the page.

## Settings

Everything lives under the **gear button** (bottom right):

- **Download folders:** Music / SFX / Footage folders, their full paths, genre sub-folders,
  auto-open after download.
- **Tags:** embed ID3 / Vorbis tags and cover art.
- **History:** every download, with **CSV** and **M3U** export; **local folder sync** marks
  files you already have on disk.
- **Command line:** allow `artlist_cli.py` to control the script (on/off), and separately
  allow it to run JavaScript in the page (off by default).
- **Debug:** check or start the helper, copy a debug report for bug reports.

## Command line

Search and download from a terminal, or let an AI assistant do it:

```powershell
python artlist_cli.py search music "cinematic piano" --take 10
```

Setup, every command and the safety model: [CLI.md](../CLI.md).

## Troubleshooting

| Problem | Fix |
|---|---|
| No download buttons | Tampermonkey on? In Chrome: `chrome://extensions` → Tampermonkey → Details → **Allow User Scripts**. Reload the page. |
| A Save dialog appears every time | Pick the folders under **gear → Download folders**. A pasted full path without a picked folder works too, but only with the [helper](INSTALL.md#3-optional-the-helper) running and paired (`python artlist_cli.py pair`). |
| Folder doesn't open after a download | Paste the folder's full path under its picker, and install the [helper](INSTALL.md#3-optional-the-helper). **gear → Debug → Check helper** should say "Helper running". |
| `setup_autostart.bat` says the helper didn't answer | Python is probably missing or not on PATH. Reinstall it with **"Add python.exe to PATH"** ticked. To see the real error, double-click `artlist_launcher.vbs`. |
| A download failed | **gear → History → Failed** and retry, or `python artlist_cli.py retry`. |
| Something else | **gear → Debug → Copy debug report** and attach it to a [bug report](https://github.com/Monarchix/Artlist-Downloader/issues/new/choose). |
