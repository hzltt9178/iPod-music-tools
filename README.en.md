<div align="center">

# iPod Music Prep & Sync Toolkit

![Platform Windows](https://img.shields.io/badge/Platform-Windows-0078D6)
![Python 3.13](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![Target Classic iPod](https://img.shields.io/badge/Target-Classic%20iPod-555555?logo=apple&logoColor=white)
[![License MIT](https://img.shields.io/badge/License-MIT-green)](./LICENSE)

<p>
  <a href="./README.md">简体中文</a> · <b>English</b> &nbsp;|&nbsp;
  <a href="./docs/工具集使用指南.md">Full Guide (ZH)</a> ·
  <a href="./使用说明.txt">Cheat Sheet (ZH)</a> ·
  <a href="./CHANGELOG.md">Changelog</a> ·
  <a href="https://github.com/hzltt9178/iPod-music-tools/issues">Issues</a>
</p>

<p>
  A Windows local toolkit for preparing and syncing music to <b>classic iPods</b> (tested on iPod nano 5 and nano 7, as those are the two models the author owns).<br>
  Converts NetEase Cloud Music <code>.ncm</code> downloads and loose audio/lyrics into clean ID3v2.3 MP3s with front covers and embedded lyrics, then guides safe syncing via <code>iOpenPod</code>.
</p>

</div>

---

| Section | Jump to |
| :--- | :--- |
| **Overview** | [What It Does](#features) · [Formats & Output Spec](#formats) |
| **Setup & Use** | [Requirements](#requirements) · [Setup](#setup) · [Common Commands](#usage) |
| **Safety & Help** | [Safety Rules & Cleanup](#safety-cleanup) · [FAQ](#faq) · [Project Layout & Tests](#dev) |

<a id="features"></a>
## What It Does

| | Feature | Plain-English Summary |
| :---: | :--- | :--- |
| 🎵 | **Decrypt & Lossless Reuse** | Decrypts `.ncm` via `ncmdump` and looks back in the original folder for matching `.lrc` and cover images. Already compliant MP3s reuse their audio stream directly without re-encoding. |
| 🖼️ | **Clean Tags & Covers** | Rewrites all tags to `ID3v2.3 + UTF-16` (with optional Traditional-to-Simplified Chinese conversion). Resizes cover art to ≤600×600 JPEG (<400 KB) and enforces `APIC type=3` (front cover). |
| 📝 | **Lyrics Cleaning & Embedding** | Strips timestamps, NetEase JSON/QRC artifacts, and credit lines ("Lyricist/Composer/etc."), then embeds plain text into the MP3 `USLT` frame (classic iPods ignore external `.lrc` files). Tracks with no external `.lrc` and no embedded lyrics (or empty after cleanup) get the placeholder `纯音乐，请欣赏` by default (pass `--lyrics-placeholder ""` to disable). |
| 🔍 | **Preview Check & Safe Audit** | Compares local duration against iTunes official duration to quarantine 30-second preview clips into `_需处理\`. Supports `--verify-only` audits and in-place `--fix-cover` repairs with audio-only MD5 verification. |
| 📋 | **Playlist Ordering & Exclusions** | `netease_order.py` generates `.m3u8` playlists or rename plans from NetEase playlist exports, with `--exclude-file` support for permanently skipped tracks. |
| 🔄 | **Guided iOpenPod Sync** | `iopenpod_sync.py` drives `iOpenPod.exe` via Windows UI Automation up to `3  Review`, summarizes storage and group changes, and only clicks Sync after explicit typed confirmation plus a second TOCTOU re-read. Any anomaly aborts safely with manual next steps. |
| 🤖 | **5 Scenario AI Skills** | `.agents/skills/` ships `ipod-router` (orchestrator) plus 4 focused sub-skills: `ipod-import`, `ipod-maintain`, `ipod-playlist`, and `ipod-sync`, so compatible AI assistants can run multi-step workflows safely in plain language. |

<a id="formats"></a>
## Formats & Output Spec

| Input | Handling | Re-encoded? | External Tools Needed |
| :--- | :--- | :---: | :--- |
| `.ncm` | Decrypted first, then processed by resulting audio type | Depends on decrypted format | `ncmdump.exe` + `ffmpeg` |
| `.mp3` | Reused directly if 32/44.1/48 kHz and ≤320 kbps; otherwise re-encoded | No by default (`--force-transcode` overrides) | `ffmpeg` / `ffprobe` |
| `.flac` / `.m4a` / `.wav` | Transcoded to CBR MP3 (default `256k`, configurable via `--bitrate`) | ✅ | `ffmpeg` / `ffprobe` |
| `.lrc` | Cleaned and embedded into MP3 `USLT` frame | — | Python only (`mutagen`) |
| `.jpg` / `.jpeg` / `.png` | Extracted from file or folder, resized to ≤600px JPEG | — | `ffmpeg` |

> [!NOTE]
> **Target Output & Device Compatibility**: Audio is `libmp3lame` CBR (44.1/48 kHz, ≤320 kbps, default 256k); tags are `ID3v2.3 + UTF-16`; cover is `APIC type=3`; lyrics are plain-text `USLT` (missing lyrics default to `纯音乐，请欣赏`). Output defaults to `<out>/<Album>/<NN> - <Title>.mp3`, or flat `Artist - Title.mp3` with `--flat --name-style artist-title`.  
> Works directly on iPod classic, Video, nano, mini, and shuffle (models without cover or lyrics support simply ignore those frames). On iPod touch, the generated MP3s work fine, but `iOpenPod` sync does not apply.

<a id="requirements"></a>
## Requirements

| Component | Required / Optional | Notes |
| :--- | :---: | :--- |
| **Windows (64-bit)** | Required | Built for Windows; `iopenpod_sync.py` relies on `.NET Framework 4.x` (`WPF\UIAutomationClient.dll`). |
| **Python 3.13** | Required | Needs `mutagen`, `zhconv`, `openpyxl`, `PyYAML`, `pythonnet`, `psutil` (can live in local `.\.python\`). |
| **ffmpeg / ffprobe** | Required | Audio probing, transcoding, and cover resizing. Put on `PATH` or set in `.env`. |
| **ncmdump.exe** | Optional | Only needed for `.ncm` decryption (tested with v1.5.1, not tracked in Git). |
| **iOpenPod.exe + fpcalc** | Optional | Needed for device syncing (`iopenpod_sync.py` targets `iOpenPod v2.1.4`, not tracked in Git). |

Run this in PowerShell to verify your base tools:

```powershell
python --version
ffmpeg -version | Select-Object -First 1
ffprobe -version | Select-Object -First 1
```

<a id="setup"></a>
## Setup

### 1. Install Python Dependencies

If you keep a standalone interpreter at `.\.python\python.exe`, use `.\py.cmd`. Otherwise install dependencies into your Python environment:

```powershell
python -m pip install mutagen zhconv openpyxl PyYAML pythonnet psutil
```

### 2. Place Untracked External Binaries

`ncmdump`, `iOpenPod`, and `.python` are gitignored. Place them directly in the repo root (avoid nested duplicate folders):

```text
iPod-music-tools/
├── .env                          # Copied from .env.example in step 3
├── .python/python.exe            # Optional standalone Python runtime
├── ncmdump/ncmdump.exe           # NetEase .ncm decryptor
├── iOpenPod/iOpenPod.exe         # iPod GUI sync app (v2.1.4)
└── scripts/
```

### 3. Configure `.env`

Copy the template and fill in your local paths (`.env` is gitignored):

```powershell
Copy-Item .env.example .env
```

Key fields in `.env`:
- `IPOD_LIBRARY_DIR`: main music library folder synced by `iOpenPod`
- `IPOD_STAGING_DIR`: default staging or audit folder
- `IPOD_LRC_DIRS`: external `.lrc` lookup folders (semicolon `;` separated)
- `IPOD_OPENPOD_EXE` / `IPOD_EXPECTED_M3U8` / `IPOD_EXCLUDED_FILE`: optional settings for `iopenpod_sync.py` and track exclusions

<a id="usage"></a>
## Common Commands

Run from the repository root in PowerShell (change `$PY` to `"python"` if using global Python):

```powershell
$PY = ".\.python\python.exe"
$PREP = ".\scripts\ipod_nano_prep.py"
```

### 1. Prepare New Tracks (Dry Run First)

```powershell
# Preview only: no file writes, no network calls
& $PY $PREP "D:\Music\Inbox" -o "D:\Music\iPod" --flat --name-style artist-title --dry-run

# Run for real (drop --flat to organize into album subfolders)
& $PY $PREP "D:\Music\Inbox" -o "D:\Music\iPod" --flat --name-style artist-title

# Fully offline (disables both iTunes cover lookup and preview-clip duration checks)
& $PY $PREP "D:\Music\Inbox" -o "D:\Music\iPod" --no-online

# Disable the default instrumental placeholder lyrics
& $PY $PREP "D:\Music\Inbox" -o "D:\Music\iPod" --lyrics-placeholder ""
```

### 2. Audit, Fix Covers, and Embed Lyrics

```powershell
# Read-only library audit
& $PY $PREP --verify-only "D:\Music\iPod"

# In-place cover repair (front cover type + ≤600px JPEG, verifies audio MD5)
& $PY $PREP --fix-cover "D:\Music\iPod"

# Cross-folder .lrc embedding (dry run first)
& $PY .\scripts\embed_lyrics.py --music "D:\Music\iPod" --dry-run
& $PY .\scripts\embed_lyrics.py --music "D:\Music\iPod"
```

### 3. Build an `.m3u8` Playlist from a NetEase Export

```powershell
# Supports txt / csv / tsv / json / m3u8; add --exclude-file to skip excluded tracks
& $PY .\scripts\netease_order.py --order ".\playlist.txt" --music "D:\Music\iPod" --out "D:\Music\iPod" --name "main.m3u8"
```

### 4. Guided Sync to iPod

Connect your iPod and run in order:

```powershell
# 1) Read-only check that iOpenPod UI AutomationIds match
& $PY .\scripts\iopenpod_sync.py --probe

# 2) Dry run to 3 Review, print summary, and exit without writing
& $PY .\scripts\iopenpod_sync.py --dry-run

# 3) Live run (requires typed confirmation token before clicking Sync)
& $PY .\scripts\iopenpod_sync.py
```

<a id="safety-cleanup"></a>
## Safety Rules & Cleanup

- **Never edit the iPod database directly**: none of these scripts read or write `iPod_Control` / `iTunesDB`. Always write through `iOpenPod.exe`.
- **Check `3  Review` before syncing**: verify the `Net` size delta and add/delete groups before confirming. Abort immediately if it tries to re-copy your entire library.
- **Keep database backups**: never delete or overwrite local `ipod_db_backup_*/` folders.
- **Uninstall & cache cleanup**:
  - Delete this repository folder to remove the toolkit (**move `ipod_db_backup_*/` somewhere safe first**).
  - Cover and duration caches live in `%LOCALAPPDATA%\ipod_nano_prep\` and can be deleted anytime without affecting your music files.

<a id="faq"></a>
## FAQ

<details>
<summary><b>Will this modify my original files or re-compress good MP3s?</b></summary>

No.
- `ipod_nano_prep.py` writes to a separate output directory and skips existing files unless `--overwrite` is passed.
- Compliant MP3s (32/44.1/48 kHz, ≤320 kbps) reuse the original audio stream directly without lossy re-encoding.
- `--fix-cover` and `embed_lyrics.py` only touch ID3 tags and verify that the audio-only MD5 (after the ID3 header) is unchanged.

</details>

<details>
<summary><b>Does it connect to the internet? Can I run it completely offline?</b></summary>

Only `ipod_nano_prep.py` makes network requests, and only to `https://itunes.apple.com/search` (`tw/hk/jp/us` stores), caching results under `%LOCALAPPDATA%\ipod_nano_prep\covers\`:
1. Fetching 600px cover art when no local cover exists.
2. Checking official track duration (`trackTimeMillis`) to catch 30-second preview clips.

Pass `--no-online` to disable both and run completely offline. Pass `--no-preview-check` alone if you want to skip duration checks while keeping cover lookup. `--dry-run` never hits the network. All other scripts are 100% local.

</details>

<details>
<summary><b>Why do classic iPods show garbled Chinese text, missing covers, or blank lyrics?</b></summary>

Classic iPod firmware is picky about metadata:
- **Garbled text**: `ID3v2.4 + UTF-8` breaks on older firmware; use `ID3v2.3 + UTF-16`.
- **Missing covers**: `APIC type=0` (Other), PNGs, or oversized images are often ignored; use `APIC type=3` (front cover) and ≤600×600 JPEG.
- **Blank lyrics**: classic iPods ignore sidecar `.lrc` files and only read embedded plain-text `USLT` frames.

Run `--verify-only` on an existing library to pinpoint which files fail these checks.

</details>

<details>
<summary><b>What if iopenpod_sync.py stops partway through?</b></summary>

The script fails closed on any unexpected UI state, never clicks Sync blindly, and prints a 3-part handoff message explaining where it stopped, why, and what to click manually in `iOpenPod`. If an `iOpenPod` update changes its UI IDs, run `--probe` first and fall back to manual syncing if needed.

</details>

<details>
<summary><b>iOpenPod says "Install Missing Tools" failed (e.g. exit -1978335189)?</b></summary>

If `ffmpeg`, `ffprobe`, and `fpcalc` are already installed (for example via WinGet), this is usually a detection cache glitch. Close and restart `iOpenPod.exe` instead of clicking Install again.

</details>

<a id="dev"></a>
## Project Layout & Tests

| Path | Role |
| :--- | :--- |
| `scripts/ipod_nano_prep.py` | Main prep script (decode, transcode/reuse, ID3v2.3, cover normalization, lyrics cleanup, default placeholder lyrics, preview check, verify & fix-cover) |
| `.agents/skills/` | 5-skill suite: `ipod-router` (orchestrator + `references/ipod-nano-5-spec.md`), `ipod-import`, `ipod-maintain`, `ipod-playlist`, and `ipod-sync` |
| `scripts/iopenpod_sync.py` | Windows UI Automation guided sync helper for `iOpenPod` |
| `scripts/embed_lyrics.py` | Cross-folder `.lrc` → `USLT` embedder (audio MD5 verified by default) |
| `scripts/netease_order.py` | NetEase playlist → `.m3u8` / rename plan generator with exclusion support |
| `scripts/audit_library.py` | Frame-level MP3/tag/cover/lyrics auditor exporting CSV |
| `scripts/gen_audit_report.py` | Converts audit CSV into a 3-sheet Excel workbook |
| `scripts/_env.py` / `_exclusions.py` | Zero-dependency `.env` loader and track exclusion matcher |
| `lrc2uslt.py` | Lightweight same-folder `.lrc` → `USLT` script |
| `tests/` | 19 unit tests using synthetic audio in temp dirs (never touches real libraries or devices) |
| `docs/工具集使用指南.md` | Detailed walkthrough guide (Chinese) |
| `docs/designs/iopenpod_sync_automation.md` | Design & safety spec for `iopenpod_sync.py` (Chinese) |

### Run the Test Suite

```powershell
& ".\.python\python.exe" -m unittest discover -s ".\tests" -v
```

### Further Reading & License

- Full Guide (Chinese): [docs/工具集使用指南.md](./docs/工具集使用指南.md)
- Changelog (Chinese): [CHANGELOG.md](./CHANGELOG.md)
- Quick Cheat Sheet (Chinese): [使用说明.txt](./使用说明.txt)
- Workspace Rules (Chinese): [AGENTS.md](./AGENTS.md)
- Guided Sync Design Doc (Chinese): [docs/designs/iopenpod_sync_automation.md](./docs/designs/iopenpod_sync_automation.md)

Licensed under the [MIT License](./LICENSE).
