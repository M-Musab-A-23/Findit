<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/logo-dark.png">
  <img alt="Findit" src="docs/images/logo-light.png" width="360">
</picture>

> [!IMPORTANT]
> **© 2026 Muhammad Musab Abdullah. All rights reserved.**
> You can read this code and use the app for free. You may **not** copy, republish or reuse the code or design, or present it as your own work, without written permission. See the [LICENSE](LICENSE).

Findit is a private search app for Windows. It finds a file on your laptop by its name, by one word you remember from inside it, or by what it was about.

![The search page. A matching file stands up in an open drawer of the cabinet.](docs/images/search.png)

**Contents:** [Why it exists](#why-it-exists) · [Features](#features) · [Privacy](#privacy) · [Install](#install) · [Use it](#use-it) · [Optional parts](#optional-parts) · [How it works](#how-it-works) · [Run it from source](#run-it-from-source) · [Tests](#tests) · [Troubleshooting](#troubleshooting) · [Limits](#limits) · [Licence](#licence) · [Origin and credits](#origin-and-credits)

## Why it exists

You remember that a file mentioned "soil moisture", or that it was the rent agreement for your room. You don't remember that it is called `scan_0042.docx`, or which folder it is in. Findit starts from what you do remember.

It also shows where things are. Every main location on the laptop is a drawer in a 3D cabinet, and the cards inside are the real files and folders.

## Features

| | |
| --- | --- |
| **Search by name** | Part of a name is enough. Matching files rise out of their drawer while you type. |
| **Search by content** | Finds words inside PDF, Word, PowerPoint, Excel, text, Markdown, CSV and web page files. Each result shows the matching passage with its page, slide, sheet or line. |
| **Search by meaning** | Describe the file in your own words. This is optional and uses a small model on your own computer. |
| **Spelling suggestions** | A mistyped word gets a suggestion, taken only from words in your own documents. |
| **Drawers** | Browse drives, Desktop, Downloads, Documents, Pictures and OneDrive as drawers. You can add any folder as a new one. |
| **Filters** | Narrow results by drawer, file type or date. |
| **Voice** | Speak in English or Hindi in an up-to-date Chrome. Speech is recognised on the laptop. |
| **Documents** | Keep private copies of chosen files, search them for an exact phrase, and collect passages with their sources. |
| **Accessible interface** | Works with a keyboard, at 200% zoom, in narrow windows, and in a dark or light theme. |

![A search for "contract for renting my flat" finds scan_0042.docx, although the words are different.](docs/images/meaning.png)

*Search by meaning. The screenshots use made-up files.*

![Inside the Downloads drawer, with one file lifted out.](docs/images/drawers.png)

![The drawers in the light theme.](docs/images/light.png)

## Privacy

Findit runs on your own computer. There is no account, no tracking and no server, and nothing is sent to the creator or anyone else.

- The app only answers on `127.0.0.1`, which other computers can't reach. The browser is told to refuse connections from its pages to any other site.
- Files are opened for reading only. Findit never moves, changes or copies them, except for the copies you ask for under **Documents**.
- Files that exist only in OneDrive's cloud are not downloaded.
- Windows and program folders, hidden items, dependency folders and key files such as `.pem` and `id_rsa` are left out.
- Hiding a drawer, or turning off reading, deletes what Findit kept about it.
- What Findit keeps is **not encrypted**. Anyone who can use your Windows account can read it, just as they can read your files.

## Install

You need 64-bit Windows 10 or 11, and Chrome or Edge.

1. Get `Findit-Setup.exe` from the [Releases](https://github.com/M-Musab-A-23/Findit/releases) page. If there is no release yet, [build it](#build-the-windows-app).
2. Run it. It installs for your account only, so it doesn't need an administrator. Choose any folder that isn't in OneDrive.
3. Open Findit from the desktop or the Start menu and choose **Look through this laptop**.

Windows may warn that the publisher is unknown, because the program isn't signed. `Findit-windows.zip` is the same app without an installer. Unzip it and start `Findit.exe`.

Uninstall it from Windows Settings. The uninstaller asks whether to delete Findit's data too.

## Use it

| To do this | Do that |
| --- | --- |
| Find a file | Type a name, a word or a description on the **Search** page and press Enter |
| Open a result | **Open**, or **Show in folder** to see where it is saved |
| Browse | Open **Drawers**, point at a drawer and click it. Point at a card to lift it, and click to open it |
| Include new files | **Settings > Check the laptop again**. Findit also checks when it starts, if the last check is over an hour old |
| Hide a place or add a folder | **Settings > Drawers** |
| Stop Findit | **Settings > Close Findit**. Closing the window leaves it running so that it can finish reading |

The **Help** page in the app explains every part in plain words.

## Optional parts

Searching by name and content works without any of these.

| Part | What it needs |
| --- | --- |
| Search by meaning | [Ollama](https://ollama.com), and its model: `ollama pull nomic-embed-text`. It starts with 2 GB of free memory, or 1 GB if you allow that in Settings |
| Voice search | An up-to-date Chrome, which downloads a speech pack once (about 60 MB) |
| Private copies under **Documents** | Ubuntu in WSL with `bubblewrap`, which isolates the reading of added files |

## How it works

```mermaid
flowchart LR
    UI["Interface<br>React, TypeScript, CSS 3D"] <-->|"127.0.0.1:8765"| API["Local service<br>FastAPI"]
    API --> Files["Files of this computer"]
    API --> Docs["Added documents"]
    Files --> Reader["Restricted reader process"]
    Files --> FDB[("files.sqlite3")]
    Files -.->|optional| Ollama["Ollama on this computer"]
    Docs --> Sandbox["Sandbox in WSL"]
    Docs --> CDB[("catalog.sqlite3<br>and index versions")]
```

1. **List.** Findit walks through each drawer and stores names, sizes and dates in SQLite. A trigram index makes part of a name searchable.
2. **Read.** A separate helper process takes the text out of documents. It can't open other files, use the network or start programs, and it has limits on time and memory. The text goes into a word index.
3. **Understand (optional).** The embedding model turns sections of each document into lists of numbers, which are stored next to the text. A description is turned into numbers in the same way and compared with them.
4. **Search.** Name, word and meaning matches are combined into one list, and each result shows why it matched.

The cabinet is plain HTML and CSS 3D. There is no WebGL, and no font or script is loaded from the internet.

**Documents** is a separate, stricter path for files you add yourself. They are read inside a sandbox, ranked with BM25 and published as index versions that never change, so an interrupted import can't damage the previous one.

### Project structure

| Path | Purpose |
| --- | --- |
| `findit/files/` | Drawers, name index, document reading, spelling and search by meaning |
| `findit/ingest/`, `findit/index/`, `findit/search/` | Added documents: isolated reading, versioned indexes and ranking |
| `findit/answers/` | Collected passages and the checks on their sources |
| `findit/models/`, `findit/eval/` | Model adapters and the search quality test |
| `findit/security/`, `findit/store/` | Sessions, limits, path checks and storage |
| `findit/api/`, `findit/app.py` | The local web service |
| `findit/desktop.py`, `findit/launch.py` | Starting as an app and from source |
| `web/` | The interface and its browser test |
| `scripts/` | Setup, start, test and build |
| `tests/` | Backend tests and their sample files |
| `docs/` | [Setup](docs/setup.md), [operations](docs/operations.md), [limits](docs/limitations.md) and [third-party notices](docs/third-party-notices.md) |
| `backend/`, `frontend/`, `src/`, `data/` | The original Beluga project. The Findit app doesn't use it |

### Local API

All addresses start with `/api/v1` and need the session that Findit creates when it opens its window.

| Address | Purpose |
| --- | --- |
| `/places`, `/places/scan`, `/places/{place}/entries` | Drawers and what is in them |
| `/files/find`, `/files/search`, `/files/open` | Search everything, search names, open a file |
| `/files/progress`, `/files/settings` | Reading progress and choices |
| `/collections`, `/jobs`, `/documents/{id}` | Added documents |
| `/search`, `/answers` | Search in added documents and collect passages |
| `/session`, `/health/live`, `/quit` | Session, status and closing |

## Run it from source

You need Windows x64, [Python 3.12.10](https://www.python.org/downloads/release/python-31210/), [uv](https://docs.astral.sh/uv/) and [Node 22](https://nodejs.org).

```powershell
git clone https://github.com/M-Musab-A-23/Findit.git
cd Findit
.\scripts\setup.ps1
.\scripts\start.ps1
```

Findit opens in the browser. Stop it with Ctrl+C. Settings such as limits and ranking values are in `findit.toml`, and everything Findit keeps is in `.findit`, which Git ignores.

### Build the Windows app

```powershell
.\scripts\build.ps1
```

This makes `release\Findit-Setup.exe` and `release\Findit-windows.zip`. Neither contains any of your data. Close Findit before building again.

## Tests

```powershell
.\scripts\check.ps1                      # backend tests and type check
npm.cmd --prefix web run test:browser    # complete journey in Chrome or Edge
```

Stop Findit before the browser test, because both use port 8765. The tests use made-up files. The browser test also checks accessibility, narrow windows and that no outside request is made.

## Troubleshooting

| Problem | What to do |
| --- | --- |
| "This window has expired" | Open Findit again from its icon |
| A new file isn't found | **Settings > Check the laptop again** |
| A scan or photo isn't found by its content | Findit can't read text in pictures. Search for its name |
| A OneDrive file is found only by name | It is only in the cloud. Open it once from File Explorer, then check the laptop again |
| Search by meaning is paused | Free some memory, or tick **Start with less free memory** in Settings |
| The microphone isn't shown | Open Findit in an up-to-date Chrome |
| Port 8765 is in use | Close the other program, or the other copy of Findit |
| The build says Findit is running | Close it from its Settings page |

## Limits

- Windows only. The installer isn't signed.
- Findit checks folders when it starts or when asked. It doesn't watch them all the time.
- Files are read up to these sizes: PDF 60 MB, Word 40 MB, PowerPoint 80 MB, Excel 25 MB and plain text 2 MB. Larger ones are found by name.
- Search by meaning uses an English model. It was tried with only 14 descriptions on real files, and 12 of them put a file on the described subject first.
- Network and removable drives aren't found automatically.

See the [full list](docs/limitations.md).

## Licence

Findit is **not open source**. The code is public so that you can see how it works and check its privacy claims.

| You may | You may not, without written permission |
| --- | --- |
| Read the code on GitHub | Copy the code or design into another project |
| Download and use the app for free | Publish, share or sell the code, or a changed version of it |
| Build and run it on your own computer to try it | Present it as your own work, in coursework, a portfolio or a job application |

To ask for permission, message me on [LinkedIn](https://linkedin.com/in/muhammadmusababdullah). The full terms are in the [LICENSE](LICENSE). They don't cover the original Beluga files or third-party parts.

## Origin and credits

Findit started from [Beluga Search Engine](https://github.com/Unknown-086/Beluga_Search_Engine), a course project that searched prepared news and Reddit data sets with Python and Java. That code is kept in `backend/`, `frontend/`, `src/` and `data/` with its commit history, and belongs to its original contributors. The Findit app was written separately and uses neither that code nor those data sets.

The fonts are Bricolage Grotesque and Atkinson Hyperlegible Next. All third-party parts are listed in the [notices](docs/third-party-notices.md).

Findit is made by **Muhammad Musab Abdullah**: [GitHub](https://github.com/M-Musab-A-23) · [LinkedIn](https://linkedin.com/in/muhammadmusababdullah)
