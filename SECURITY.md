# Security

## What runs where

- **The userscript** runs only on `artlist.io` pages. It talks to Artlist's own file
  servers, Google Fonts, and (if installed) the helper on `127.0.0.1`. Nothing else, and
  no analytics or telemetry.
- **The helper** (`artlist_helper.py`, optional) listens only on `127.0.0.1:7842`.
  - It accepts requests only from the script: other websites are refused by `Origin` and
    `Host` checks (which also stops DNS rebinding), and it sends no CORS permissions.
  - "Open folder" only opens an existing folder on a local drive, in Explorer. Network
    paths are refused.
  - The command-line API needs a private random token stored in
    `%LOCALAPPDATA%\ArtlistDL\token`, readable only by your Windows account. Pairing is
    open for two minutes only after you run `artlist_cli.py pair`.
  - Files are written only as media file types, only inside the download folders you
    set, with `..`, drive letters, reserved names and junction tricks refused.
- **Setup** (`setup_autostart.bat`) needs no admin rights. It writes only to your user
  account: an `artlist://` link (which starts the helper and passes nothing through), a
  startup entry, and a watchdog task. `uninstall_helper.bat` removes all three.
- Running JavaScript in the page from the command line (`eval`) is **off by default**.
  The command line cannot turn it on, and the switch in the script's settings ignores
  clicks made by scripts. A userscript shares the page with Artlist's own code, so treat
  this as a safeguard, not a hard wall, and leave it off unless you need it.
- **Copy debug report** leaves out your folder paths and the private parts of links.
  Still, read it before you post it.

## Reporting a problem

Please **don't open a public issue** for a security problem. Use
[private vulnerability reporting](https://github.com/Monarchix/Artlist-Downloader/security/advisories/new)
instead. You'll get a reply within a few days.
