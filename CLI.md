# Artlist DL command line

Search and download Artlist music, sound effects and footage from a terminal, and
inspect or control the userscript, without touching the browser. It is built so an
AI assistant (Claude Code) can drive it as easily as a person can.

```
python artlist_cli.py search music "cinematic piano" --take 10
python artlist_cli.py download music 614.1460.9203
python artlist_cli.py get sfx "door slam" --take 3
```

Every command prints one JSON document on stdout (progress goes to stderr).
Exit codes: `0` ok, `2` usage, `3` helper not reachable, `4` the command failed.

## How it works

```
artlist_cli.py  ->  helper (127.0.0.1:7842)  <-  userscript in your artlist.io tab
   queues a          keeps the queue,            polls, runs the command inside
   command           checks the token,           the real page, posts the result
                     saves files
```

Nothing here talks to Artlist directly (Artlist's API rejects non-browser clients).
The script runs each search inside your own Chrome page, exactly as the site does,
and downloads reuse the script's own naming, tagging, genre folders, history and
"already downloaded" badges. Files are written by the helper straight into the
folders you set in the script settings, so no save dialog or folder permission
prompt ever appears.

## One-time setup

1. Install the script (v1.4.0 or newer) and run `setup_autostart.bat` so the helper
   is always running.
2. Paste your download folders under the script's gear icon > Download folders
   (music, sfx, footage). Commands that save files need them.
3. Keep an `artlist.io` tab open in Chrome (any page, it can stay in the background).
4. Pair once:

   ```
   python artlist_cli.py pair
   ```

   then reload the artlist.io tab. The script receives a private token; you never
   see or type it.

Check it any time with `python artlist_cli.py status` (lists the connected tabs and
which download folders are set).

> **From Claude Code on Windows, run it with the PowerShell tool, not Bash.** The Bash
> tool sees a sandboxed copy of `AppData`, so it would look for the token in a different
> folder than the real helper writes it to and never authenticate. PowerShell and a normal
> terminal see the real one.

## Commands

| Command | What it does |
|---|---|
| `status` | Helper version, connected tabs, folders set |
| `pair` | Connect the script to the CLI (once) |
| `ping` / `page` | Script version and what the tab is showing |
| `search <music\|sfx\|footage> <query...>` | Find things. `--page N`, `--take N` (music), `--sort ...`, `--category ID` |
| `download <kind> <id...>` | Download ids from a previous search. `--force` to repeat, `--resolution 720p` (footage) |
| `get <kind> <query...> --take N` | Search, then download the first N you do not already have |
| `history [--failed] [--limit N]` | What was downloaded, and what failed |
| `retry` | Retry every failed download |
| `settings [get\|set] [key] [value]` | Read or change script settings |
| `open <url>` | Send the tab to an artlist.io page and report what it shows |
| `eval <js>` | Run JavaScript in the page (off by default, see below) |
| `raw <type> [json]` | Send any command type with JSON arguments |

`--tab ID` targets one browser tab (ids are in `status`); `--timeout S` changes how
long to wait for the script. Both go before the command:
`python artlist_cli.py --tab ID page`.

Ids: music and sfx are `artist.album.song` (for example `614.1460.9203`), footage is
`f.<clip id>`. `search` prints them and remembers the full results in a cache, so
`download` only needs the id. Search first, then download.

Already-downloaded items are skipped unless you pass `--force`, matching the script's
own behaviour.

## Safety

* **A private token** protects every request. It lives in
  `%LOCALAPPDATA%\ArtlistDL\token`, readable only by your Windows account.
* **Web pages cannot use it.** The API sends no cross-origin permissions, refuses
  browser preflights, and rejects any request from a website other than artlist.io
  or with the wrong `Host` (DNS rebinding). Pairing only answers for two minutes
  after you run `pair`, and only the script can read the reply.
* **Files stay in your folders.** The helper only writes media file types, into the
  download folders from your settings, and refuses `..`, drive letters, reserved
  names and junction tricks.
* **Downloads only fetch from artlist.io.**
* **`eval` is separate and off.** Running arbitrary JavaScript in artlist.io pages is
  a big power, so it has its own switch: gear icon > Command line > "Allow it to run
  JavaScript in the page". The command line cannot turn it on itself.
* Turn the whole thing off with the "Let artlist_cli.py control this script" switch.

## Limits worth knowing

* Footage downloads are the HLS **preview** stream (that is all the page exposes);
  full-resolution formats need a paid, authenticated endpoint.
* An `artlist.io` tab must be open. If none is, commands fail after a minute with a
  message saying so.
* `open` sends the tab to a new page. The script reloads there and finishes the
  command, so it can take several seconds.

## Tests

```
python tools/test_broker.py       # queue + save-path rules
python tools/test_e2e.py          # real helper + CLI + a fake script
node tools/test-bridge-core.js    # the script's query/normalise/safety logic
node tools/test-download-log.js   # the download log
```
