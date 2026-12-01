# <img src="assets/logo.svg" width="36" height="36" align="top" alt=""> Installation guide

The script takes about 2 minutes. The optional helper takes about 5 more.

- [1. Install the script](#1-install-the-script)
- [2. Pick your download folders](#2-pick-your-download-folders)
- [3. Optional: the helper](#3-optional-the-helper)
- [Updating](#updating)
- [Uninstall](#uninstall)

---

## 1. Install the script

**You need:** Google Chrome or Microsoft Edge (saving straight into a folder needs the
File System Access API, which Firefox does not have).

1. Install **Tampermonkey** from [tampermonkey.net](https://www.tampermonkey.net/).
2. In Chrome, open `chrome://extensions` → **Tampermonkey** → **Details** and turn on
   **Allow User Scripts** (newer Chrome versions need this for any userscript).
3. Click **[Install artlist-downloader.user.js](https://github.com/Monarchix/Artlist-Downloader/releases/latest/download/artlist-downloader.user.js)**.
   Tampermonkey opens an install page; click **Install**.
4. Open [artlist.io](https://artlist.io). Download buttons appear next to every track.

## 2. Pick your download folders

Click the **gear button** (bottom right of any Artlist page) → **Download folders**, and
choose a folder for **Music**, **SFX** and **Footage**. The browser asks once for
permission to save there; after that files go straight in, with no Save dialog.

**For "open the folder after download":** also paste each folder's **full path**
(for example `C:\Users\You\Music`) into the small box under its picker. Browsers never
tell a web page the real path of a folder you picked, so the script can't work it out
by itself.

## 3. Optional: the helper

The helper is a small Python program that runs quietly on your PC. It:

- opens a real **Explorer window** at the save folder when a download finishes, and
- lets the [command line](../CLI.md) talk to the script.

It listens only on your own PC (`127.0.0.1:7842`), needs no admin rights, and accepts
requests only from the script. Details in [SECURITY.md](../SECURITY.md).

1. **Install Python 3** from [python.org](https://www.python.org/downloads/). Tick
   **"Add python.exe to PATH"** during setup.
2. **Download this repository**: the green **Code** button → **Download ZIP**, and unzip it
   somewhere permanent (for example `Documents\Artlist DL`). The helper runs from there.
3. **Double-click `setup_autostart.bat`.** It runs five checks and says which one failed, if any.
   It registers an `artlist://` link (so the script can restart the helper), adds a silent
   startup entry, adds a watchdog task that restarts the helper within a minute if it stops,
   and confirms the helper answers before it says **Setup complete**.
4. In the script: **gear → Debug → Check helper** should say **"Helper running"**.

If the helper is ever down, click **Open folder** on the toast (or **gear → Debug → Start
helper**). Chrome asks *"Allow artlist.io to open Artlist DL Helper?"*: click **Open** and
tick **Always allow**.

### Without the helper

With a full path set but no helper, the script opens the folder in a **browser tab**
instead. That needs one Chrome setting that is off by default: `chrome://extensions` →
**Tampermonkey** → **Details** → **Allow access to file URLs**.

## Updating

Tampermonkey checks for updates by itself. To update right away: Tampermonkey
**Dashboard** → tick **Artlist DL** → **Check for updates**. If you use the helper,
download the repository again into the same folder and run `setup_autostart.bat` once more.

## Uninstall

- **Script:** Tampermonkey **Dashboard** → **Artlist DL** → trash icon.
- **Helper:** double-click **`uninstall_helper.bat`**. It stops the helper and removes the
  startup entry, the watchdog task and the `artlist://` link. Then delete the folder.
- The command-line token lives in `%LOCALAPPDATA%\ArtlistDL`; delete that folder too if you like.

Your downloaded files are never touched.
