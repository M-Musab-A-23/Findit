# Third-party notices

These are the third-party parts that Findit uses, with their licences.

- The installed Python dependency and integrity inventory is in uv.lock. Current direct versions are FastAPI 0.168.5, Pydantic 2.14.4, Uvicorn 0.58.0, python-multipart 0.0.37, pypdf 7.2.0 and defusedxml 0.7.1. The test group includes HTTPX and pytest. Installed package dist-info directories contain their license notices. pypdf is pinned to 7.2.0, the patched version for the CMap memory-use advisory. [Upstream advisory](https://github.com/advisories/GHSA-vxwm-8m4v-3m2w)..
- The React, Vite, TypeScript and browser test dependency inventory, package integrity and license expressions are in web/package-lock.json. Build assets bundle Bricolage Grotesque 6.0.2 and Atkinson Hyperlegible Next 6.0.0, taken from their Fontsource packages and kept in web/src/fonts. The web lock pins React and React DOM 19.3.1, Vite 7.3.8, TypeScript 7.1.2 and Playwright 1.66.1. Their SIL Open Font License texts are retained under web/public/notices.
- The installed Ubuntu bubblewrap worker is from the Ubuntu archive, version 0.9.0-1ubuntu0.3. Ubuntu's package notices are at /usr/share/doc/bubblewrap/copyright inside that distro. No program files are bundled into Findit.
- Nomic Embed Text v1.5 and Qwen 2.5 3B are local user models. Findit contains no model weights. Nomic's installed license layer is Apache 2.0. The inspected Qwen layer has the Qwen Research License. The implementation does not claim permission to redistribute them.
- The packaged Windows app is made with PyInstaller 6.22.3, whose exception to the GPL allows its start-up code in any program. The package contains the Python runtime and the Python packages named above, under their own licenses.
- The installer is made with Inno Setup 6.3.1, copyright Jordan Russell and Martijn Laan, under the Inno Setup License.
