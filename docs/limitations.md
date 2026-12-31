# Limits and what was tested

- The tested local path covers private file import, SQLite publication, lexical search, responsive browser preview, source-only evidence and revocation. The Chrome journey used synthetic text, and parser fixtures cover synthetic PDF, DOCX, text, Markdown, HTML and CSV. OCR and arbitrary URL ingestion are disabled.
- Search inside added documents matches words only. Its code for search by meaning and for written answers is switched off and was tested only with made-up vectors, not with a real model. Search by meaning over the drawers is separate and does use the real model.
- Independent human relevance judgments and a broader test collection are still missing. E1 labels are provisional. Its 11-query scores and small-sample latency cannot support a generalization or model quality claim.
- Isolated parsing uses Ubuntu WSL and bubblewrap on this machine. Five serial tiny text files achieved 2.956 documents/s including process startup, below the ten documents/s hypothesis. Parser isolation stays enabled. No additional parser environment was tested.
- Baseline Python posting lookup was reproduced. Full original Java/Python HTTP replay remains blocked by incompatible and missing historical prerequisites.
- The browser journey covers import, fallback, retry, citation focus restoration, evaluation filters, reindex and confirmed deletion. Representative 1440, 768, 390 and 320 px layouts were checked. Full manual screen-reader review and tests of every optional and failing state remain open.
- An HTTPX adapter deprecation warning from Starlette TestClient appears in backend tests. The current pinned test stack passes with that adapter.
- Plural matching covers simple English endings only. Phrases, excluded words and backtick code terms stay exact.
- Text that is not UTF-8 or marked UTF-16 is read with its declared encoding or Windows-1252, so other legacy encodings can show wrong characters. PDFs are limited to 500 pages.
- Search covers the drawers listed in Settings and is current as of the last look. Network drives and removable drives are not detected. Scans and pictures have no text to read, so they are found by name only.
- Drawer files are read by a helper process with Python-level limits, not by the WSL sandbox. The limits stop ordinary parser faults and unwanted access. They are not a security boundary against code that takes over the Python process.
- Texts are read up to 2 million characters, PDFs for up to 45 seconds, and plain text files up to 2 MB. A longer file is searchable up to that point.
- The packaged app is not signed, so Windows may warn about it. It cannot run from a OneDrive folder. Private copies under Documents still need the Ubuntu WSL worker, so on a computer without it those imports fail with a clear message.
- Search by meaning uses an English model and compares up to four sections of a document. Its quality on real files was checked with 14 descriptions only. Voice search supports English and Hindi. Chrome has no Urdu pack.
