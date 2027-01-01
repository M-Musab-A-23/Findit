# Limits and what was tested

## Searching your laptop

- Findit searches the drawers listed in Settings, as they were when it last looked. It doesn't find network or removable drives by itself.
- Scans and pictures have no text to read, so they are found by name only.
- Files are read up to 2 million characters, PDFs for up to 45 seconds, and plain text files up to 2 MB. Anything after that point is not searchable.
- Plural matching covers simple English endings only.
- Text in an old encoding that isn't marked can show wrong characters.

## Search by meaning and voice

- Search by meaning uses an English model and compares up to four sections of a document. It was tried on real files with only 14 descriptions.
- Voice search supports English and Hindi. Chrome has no Urdu speech pack.

## Documents

- Adding private copies needs Ubuntu in WSL with bubblewrap. Without it, adding files fails with a clear message and everything else works. Only Ubuntu 24.04 was tested.
- Each file is read in its own sandbox, which is slow: about three small text files a second in a small test.
- PDFs can have up to 500 pages.
- Search inside added documents matches words only. The code for meaning search and written answers there is switched off, and was tested only with made-up data.
- The search quality test uses 24 made-up documents and 11 searches, and nobody else has reviewed its expected results. It checks that ranking keeps working. It doesn't show how good the search is in general.

## Security

- Files in your drawers are read by a helper process with limits on time, memory, files and network. The limits stop ordinary faults and unwanted access. They are not a full sandbox against code that takes over the process.
- What Findit keeps is not encrypted.

## The app

- The installer and program are not signed, so Windows may warn about them.
- Findit can't run from a OneDrive folder.

## What was tested

- The backend tests run on Windows and Linux. The browser test runs in Chrome and covers searching, drawers, adding and deleting documents, and both themes. Layouts from 320 to 1920 px wide were checked.
- Automated accessibility checks found no problems. Nobody has tried Findit with a real screen reader yet.
- The backend tests show one deprecation warning from a testing library. It doesn't affect the app.
