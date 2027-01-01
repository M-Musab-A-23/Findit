# Third-party notices

These are the third-party parts that Findit uses. Each one keeps its own licence.

## In the app

| Part | Version | Where its licence is |
| --- | --- | --- |
| FastAPI | 0.168.5 | In the installed package |
| Pydantic | 2.14.4 | In the installed package |
| Uvicorn | 0.58.0 | In the installed package |
| python-multipart | 0.0.37 | In the installed package |
| pypdf | 7.2.0 | In the installed package |
| defusedxml | 0.7.1 | In the installed package |
| React and React DOM | 19.3.1 | `web/package-lock.json` |
| Bricolage Grotesque | 6.0.2 | SIL Open Font License, in `web/public/notices` |
| Atkinson Hyperlegible Next | 6.0.0 | SIL Open Font License, in `web/public/notices` |

The app also contains the Python runtime, under the Python licence. All Python packages, including the ones that these depend on, are listed in `uv.lock`.

pypdf 7.2.0 includes the fix for a [memory-use problem](https://github.com/advisories/GHSA-vxwm-8m4v-3m2w) in earlier versions.

## Used to build and test it

- **Vite** 7.3.8, **TypeScript** 7.1.2 and **Playwright** 1.66.1. Their licences are listed in `web/package-lock.json`.
- **pytest** and **HTTPX**, for the backend tests.
- **PyInstaller** 6.22.3 packages the app. It is under the GPL, with an exception that allows its start-up code in any program.
- **Inno Setup** 6.3.1 makes the installer. Copyright Jordan Russell and Martijn Laan, under the Inno Setup License.

## Used if you have them

These are not included in Findit.

- **Ollama** runs the models on your computer.
- **Nomic Embed Text** v1.5 is the model for search by meaning, under Apache 2.0.
- **Qwen 2.5 3B** is supported by code that is switched off. It is under the Qwen Research License.
- **bubblewrap** 0.9.0 comes from Ubuntu and isolates the reading of added documents. Its notices are in `/usr/share/doc/bubblewrap/copyright` inside Ubuntu.
