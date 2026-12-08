<div align="center">

<img src="docs/assets/logo.svg" alt="Artlist DL logo" width="112" height="112">

# Artlist DL

**Download buttons for Artlist.io music, sound effects and stock footage.**<br>
One click per track, or a whole page at once, straight into your own folders.

[![Latest release](https://img.shields.io/github/v/release/Monarchix/Artlist-Downloader?style=flat-square&color=ffc800&label=release)](https://github.com/Monarchix/Artlist-Downloader/releases/latest)
[![Downloads](https://img.shields.io/github/downloads/Monarchix/Artlist-Downloader/total?style=flat-square&color=ff9f0a)](https://github.com/Monarchix/Artlist-Downloader/releases)
[![Tests](https://img.shields.io/github/actions/workflow/status/Monarchix/Artlist-Downloader/ci.yml?branch=main&style=flat-square&label=tests)](https://github.com/Monarchix/Artlist-Downloader/actions/workflows/ci.yml)
[![License: BSD-3-Clause](https://img.shields.io/github/license/Monarchix/Artlist-Downloader?style=flat-square&color=30d158)](LICENSE)
[![Stars](https://img.shields.io/github/stars/Monarchix/Artlist-Downloader?style=flat-square&color=ffc800)](https://github.com/Monarchix/Artlist-Downloader/stargazers)
<br>
[![Tampermonkey](https://img.shields.io/badge/Tampermonkey-userscript-00485B?style=flat-square&logo=tampermonkey&logoColor=white)](https://www.tampermonkey.net/)
[![Chrome | Edge](https://img.shields.io/badge/Chrome%20%7C%20Edge-supported-4285F4?style=flat-square&logo=googlechrome&logoColor=white)](docs/INSTALL.md)
[![Windows helper](https://img.shields.io/badge/helper-Windows%20%2B%20Python%203-0078D4?style=flat-square&logo=windows&logoColor=white)](docs/INSTALL.md#3-optional-the-helper)
[![No telemetry](https://img.shields.io/badge/telemetry-none-555?style=flat-square)](SECURITY.md)

<br>

[![Install the script](https://img.shields.io/badge/Install%20the%20script-ffc800?style=for-the-badge&logo=tampermonkey&logoColor=black)](https://github.com/Monarchix/Artlist-Downloader/releases/latest/download/artlist-downloader.user.js)

[Install guide](docs/INSTALL.md) · [Usage guide](docs/USAGE.md) · [Command line](CLI.md) · [Report a bug](https://github.com/Monarchix/Artlist-Downloader/issues/new/choose)

</div>

---

## What it does

Artlist DL is a [Tampermonkey](https://www.tampermonkey.net/) userscript. It adds a
download button to every track, sound effect and footage clip on [artlist.io](https://artlist.io),
and saves files straight into the folders you pick, sorted and named for you.

<p align="center">
  <b>🎵 Open any Artlist page</b> &nbsp;→&nbsp; <b>⬇️ Click a button (or Download all)</b> &nbsp;→&nbsp; <b>📁 File lands in your folder</b> &nbsp;→&nbsp; <b>📂 Folder opens</b>
</p>

## Features

| | |
|---|---|
| ⬇️ **Download buttons everywhere** | Music, SFX, albums, packs, "similar" lists and stock footage |
| 📦 **Download all** | A whole page or pack in one click, into a folder or a `.zip` |
| 📁 **Straight to your folders** | Separate Music / SFX / Footage folders, optional genre sub-folders, no Save dialog |
| 🎬 **Footage resolution picker** | Pick the size; footage packs download in one click |
| ✅ **Remembers what you have** | Downloaded items turn yellow; "Download all" skips them |
| 🏷️ **Tags and cover art** | Optional ID3 / Vorbis tags with artwork |
| ⏯️ **Queue control** | Pause, resume and retry, with progress per track |
| 📂 **Opens the folder for you** | A real Explorer window opens when a download finishes (with the helper) |
| 🧾 **History** | Every download listed, exportable as CSV or M3U |
| ⌨️ **Command line** | Search and download from a terminal, or let an AI assistant do it ([CLI.md](CLI.md)) |

## Get started

1. **Install Tampermonkey** in Chrome or Edge from [tampermonkey.net](https://www.tampermonkey.net/).
2. **Install the script.** Click **[Install the script](https://github.com/Monarchix/Artlist-Downloader/releases/latest/download/artlist-downloader.user.js)**, then **Install** on the page that opens.
3. **Pick your folders.** On any Artlist page, click the gear button (bottom right) → **Download folders**.
   → [Install guide](docs/INSTALL.md)

Optional: install the small **helper** so finished downloads open in Explorer and the
command line works. → [Helper setup](docs/INSTALL.md#3-optional-the-helper)

> [!TIP]
> No download buttons? Make sure Tampermonkey is switched on and, in Chrome, that
> **Allow User Scripts** is enabled for it (`chrome://extensions` → Tampermonkey → Details).

## Documentation

| Guide | What's inside |
|---|---|
| 📦 [Installation](docs/INSTALL.md) | Script, folders, the helper, updating, uninstalling |
| 📘 [Usage](docs/USAGE.md) | Buttons, colors, shortcuts, Download all, footage, troubleshooting |
| ⌨️ [Command line](CLI.md) | `artlist_cli.py`: search and download from a terminal |
| 🔒 [Security](SECURITY.md) | What the helper can and can't do, and how to report a problem |
| 🤝 [Contributing](CONTRIBUTING.md) | Running the tests and ground rules |

## Good to know

> [!NOTE]
> Stock **footage** is saved from the **preview-quality** stream the page plays, not the
> full 4K source (that needs a paid Artlist subscription and isn't in the page).

- This tool is for **personal and educational use**. Respect [Artlist's Terms of Service](https://artlist.io/terms)
  and only download content you're entitled to.
- No analytics or telemetry: the script talks to Artlist's servers (and loads a font from
  Google Fonts), and the optional helper listens only on your own PC (`127.0.0.1`).

## Credits

A vibe-coded, enhanced fork of [**xNasuni/artlist-downloader**](https://github.com/xNasuni/artlist-downloader)
by **Mia (xNasuni)**. All credit for the original work and the core download mechanism goes to her.
Fork and enhancements by [Monarchix](https://github.com/Monarchix).

## License

[BSD 3-Clause](LICENSE). Original work © Mia (xNasuni); fork modifications © Monarchix.
Artlist DL is an independent project, not made by or affiliated with Artlist.
