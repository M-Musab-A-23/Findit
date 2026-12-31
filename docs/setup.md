# Run Findit locally

Use PowerShell in the project folder. Setup was tested on Windows x64 with Python 3.12.10, uv 0.13.16, Node 22.19.0 and npm 11.7.0. It installs the locked Python and npm packages and builds the interface. Adding files under **Documents** also needs Ubuntu in WSL, described below. The original Beluga code has its own tools and is not needed.

```powershell
.\scripts\setup.ps1
.\scripts\start.ps1
```

Findit opens in the default browser, already signed in. The same link is printed in the terminal and works once within two minutes. It establishes one local browser session. Treat the link as a private credential. An open window stays signed in for up to 12 hours. Otherwise a session ends after 30 minutes. Start Findit again, or press Enter in its terminal, to open a new window without restarting. Start with `.\scripts\start.ps1 -NoBrowser` to print links only. Reloading a signed-in tab restores its session. The endpoint listens on http://127.0.0.1:8765. Stop the service with Ctrl+C, or with **Close Findit** in Settings.

The first time, choose **Look through this laptop**. Findit lists file names, sizes and dates on the fixed drives, Desktop, Downloads, Documents, Pictures and OneDrive, and each place becomes a drawer. It then reads the text of documents in the background. Search accepts a name, a word from inside a file, or a description of it. Hide drawers or add a folder in Settings. The list is refreshed when Findit starts, if it is more than an hour old.

Search by meaning uses the nomic-embed-text model in Ollama when it is installed, and starts Ollama if needed. Voice search needs an up-to-date Chrome and downloads its speech pack once, about 60 MB.

To keep a private copy of chosen files, open **Documents**. Create a collection, choose files you have permission to use, confirm rights, and wait for the job to complete. Search the collection by keyword or exact phrase, open a result, then use **Collect passages** to check excerpts. Search matches words while models are off.

## Build the Windows app

```powershell
.\scripts\build.ps1
```

The first build downloads PyInstaller from PyPI at the version pinned in uv.lock, and Inno Setup 6.3.1 from the npm registry, checked against a fixed fingerprint. The result is `release\Findit\Findit.exe`, which uses the data folder of this project through `data-folder.txt`, and `release\Findit-Setup.exe` and `release\Findit-windows.zip` for other computers. Neither holds any data. Its copy creates `.findit` beside the program. Close Findit before building again. To install it with the data that this project already has, add `/DATA=` and the full path of its `.findit` folder to `Findit-Setup.exe`, and `/DIR=` to choose the folder. `Findit.exe --check` tries the packaged parts and writes `.findit\runs\app-check.json`.

## Checks

```powershell
.\scripts\check.ps1
$env:FINDIT_TEST_WSL = '1'
.\scripts\check.ps1
Remove-Item Env:FINDIT_TEST_WSL
npm.cmd --prefix web run test:browser
```

Browser checks use installed Chrome or Edge, one worker, synthetic uploads and an isolated catalog. Leave port 8765 free by stopping any running Findit service before the browser test. To regenerate the evaluation report after a memory check, run `.\.venv\Scripts\python.exe -B -m findit.eval.run`. The page reports the run as a fixture.

After the first setup, `setup.ps1 -Offline` and `check.ps1 -Offline` work without internet and use only packages that are already on this computer.

## Ubuntu for private copies

Tested with Ubuntu 24.04 in WSL, Python 3.12.3, libseccomp and bubblewrap 0.9.0-1ubuntu0.3. The worker checks its restrictions before use. On a computer without it, adding files under **Documents** fails with a clear message and everything else works. A different WSL distribution or install location requires a separately verified adapter. See [operations](operations.md).
