# PrintDesk Studio

A Windows desktop app for a print-shop / library counter. It automates the two
jobs that eat the most time at the counter:

1. **Image sheets** — search the web for pictures, pick the good ones, lay them
   out 2 / 4 / 6 / 9 per page, preview the exact sheet and print it.
2. **Topics ("مواضيع")** — ask Gemini for an Arabic, French or English topic,
   format it as a clean Word document and open or print it immediately.

Built with **Python 3.11+ / PySide6**. All scraping, downloading, document
building and printing runs in background threads, so the window never freezes.

---

## Features

### Image sheets
- Search in Arabic, French or English (Google Images, Bing Images, or automatic
  Google → Bing fallback).
- 10–40 images per search (default 24), live progress and a working **Cancel**.
- Rejects tiny, broken, animated or unsupported files before showing them.
- Scrollable gallery of selectable cards; downloaded images start unselected.
  Click a card or its checkbox to add it; double-click to inspect.
- Layouts: **2** (1×2 or 2×1), **4** (2×2), **6** (2×3 / 3×2), **9** (3×3).
- A4 or Letter, portrait or landscape, Fit (no cropping) or Fill (cover), custom
  margins and gaps, optional thin cut guides.
- **Exact WYSIWYG preview** of every sheet, rendered with the same geometry as
  the printer.
- Colour or black & white. B&W is applied in software while the sheet is
  rendered, so the PNG pages themselves are already greyscale.
- Print renders every sheet to a PNG page in the temp folder, then opens the
  standard Windows print window so you can pick the printer, paper and colour
  mode (Preferences → Color) before the pages are sent. The temp PNGs are kept
  until the next print or until the app closes.
- Print to any installed Windows printer, or export the same sheets to PDF.
- **Local library:** selected images are copied to `images\<search phrase>\`
  next to the EXE. Searching a similar phrase again loads them instantly
  (no internet) and the **Library** button opens that folder. Untick
  **Reuse saved images for similar terms** to force a fresh online search.

### Topics
- Topic box, language (Arabic / French / English), length and extra instructions.
- **Choose the writer:** use the Gemini browser automation, or enter any
  OpenAI-compatible **AI API** (OpenRouter, Google Gemini API, OpenAI, a local
  server…). For API mode set the base URL, API key and model name in the Topics
  tab; presets fill in the common values. The same strict JSON prompt and
  parser are used for both sources.
- **Fetch model names from the provider:** press **Fetch models** to read the
  live catalogue (OpenRouter, Gemini, or any OpenAI-compatible `/models`
  endpoint) and pick a model from the list. **Free models only** is on by
  default, so names such as `nvidia/nemotron-3.5-super-vl:free` are listed
  without the paid ones.
- **Automatic best free model:** leave the model on **Auto — best free model**
  and the app fetches the catalogue, ranks the free chat models (context
  window, known model families, free status) and uses the best one. If that
  model is unavailable, the next free model on the same provider is tried
  before falling back. When the catalogue cannot be fetched it uses the
  provider's default.
- **Multiple APIs with automatic fallback:** add more providers under
  **Fallback providers**. The primary provider is tried first; if it fails
  (network, quota, invalid key, unparsable reply), the next provider is tried
  automatically and the successful one is written to the log.
- Gemini is driven in a persistent Chrome profile; the reply is forced into a
  strict JSON schema and repaired if the model wraps it in text or cuts it off.
- **Faster loading:** images on Gemini are skipped by default (the page and the
  reply load faster because only text is fetched). Turn it off in
  **Settings → Skip images on Gemini** if you want the full page.
- Modes: **Preview & choose**, **Generate & open in Word**, **Generate & print**.
- `.docx` output with real RTL paragraphs, Arabic-friendly fonts, numbered
  headings, bullets, conclusion and localized date.
- Print through Word COM (colour / B&W, selected printer), with a shell-print
  fallback when Word is unavailable.
- **Local library:** every generated topic is also stored in
  `topics\<entered phrase>\` next to the EXE. Generating a similar phrase again
  reuses it immediately instead of calling Gemini; **Regenerate** always asks
  Gemini for a new text.

### General
- Image search stops scrolling as soon as results stop growing, downloads in
  parallel, and gives up on dead image hosts after 12 s instead of 25 s.
- Gemini uses short, explicit prompts and one-page JS probes for the input/send
  button. It verifies the prompt was really sent (and re-sends it if not),
  accepts the document as soon as the JSON is complete, and gives up after 30 s
  with a clear message instead of waiting for minutes. A topic normally appears
  in 15–30 s.
- English / Arabic interface with instant switching and full RTL layout.
- Persistent settings, window geometry, printer choice and output folders.
- Activity log in the window plus a rotating log file.
- Temporary downloads are removed on exit and from **Settings → Clear temp cache**.
  Saved library images/topics are never deleted automatically.
- Fast one-folder `PrintDeskStudio.exe` build (window appears in seconds).

---

## Requirements

| Component | Notes |
| --- | --- |
| Windows 10/11 (64-bit) | Windows-only printing/Word integration |
| Python 3.11 – 3.13 | 3.13 recommended |
| Google Chrome | Used by Playwright through `channel="chrome"` |
| Microsoft Word | Optional, needed for direct document printing / “Open in Word” |
| Internet | For image search and Gemini |

No Google API key is required: the app uses the normal Gemini web page in a
dedicated Chrome profile.

---

## Quick start (from source)

Open **PowerShell** in this folder:

```powershell
# 1. Create the environment and install dependencies
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 2. Run the offline self-test (no network, no paper)
.\.venv\Scripts\python.exe scripts\smoke_test.py

# 3. Start the app
.\run.ps1
#    or:  .\.venv\Scripts\python.exe main.py
```

### First run — sign in once

1. Click **Open Chrome** in the header (or **Settings → Setup / open visible
   Chrome**). A normal Chrome window opens on the app's private profile.
2. Sign in to Google and open <https://gemini.google.com/app> once.
3. **Close that Chrome window** before searching or generating. Playwright needs
   exclusive use of the profile; otherwise it reports that the profile is in use.

The profile is stored in `%LOCALAPPDATA%\PrintDeskStudio\chrome_profile`, so the
sign-in survives restarts. Cookies and sessions never leave your machine.

---

## Using the image tab

1. Type a term, choose 10–40 images and press **Search & Scrape** (or Enter).
   If `images\<similar phrase>\` already exists next to the EXE, those images
   are loaded instantly without searching the internet.
2. Images appear as they download. Use **Cancel** at any time; partial results
   are kept.
3. Choose the layout on the left. The sheet preview at the bottom updates as you
   change grid, paper, orientation, fit, margins or colour mode.
4. Click **Full preview** to inspect every page, then **Print** or **Save PDF**.

Selected images are copied automatically to `images\<search phrase>\` (with a
`full\` folder, thumbnails and a `library.json` manifest). The **Library** button
in the results toolbar opens the folder for the current phrase.

Keyboard: `Ctrl+F` focuses the search box, `Ctrl+P` prints the selection.

> **Fit vs Fill** — *Fit* shows the whole picture and may leave white space in
> the cell; *Fill* crops the edges so the cell is fully covered. For cut-out
> handouts, *Fill* usually looks better; for diagrams, use *Fit*.

---

## Using the topics tab

1. Write the subject (any language) and choose the **output language**.
2. Pick a length and add optional instructions
   (e.g. *for grade 9, formal tone, 600 words, include examples*).
3. Choose the action:
   - **Preview & choose** — inspect the formatted page, then open or print.
   - **Generate & open in Word** — Word opens when the file is ready.
   - **Generate & print directly** — sends the document to the selected printer.
4. Press **Generate document** (`Ctrl+Enter`).

### AI API mode (OpenRouter / Gemini)

1. Choose **AI API** under **AI source**, pick a preset (OpenRouter or Google
   Gemini API) and paste the API key.
2. Keep **Model name** on **Auto — best free model**, or press **Fetch models**
   to list the provider's live models. With **Free models only** ticked, only
   free chat models are shown and the best one is marked first.
3. Optional: add fallback providers. Configure a second provider above, press
   **Add current**, then return to the first provider. Use **Up**, **Edit** and
   **Remove** to arrange them. With **If a provider fails, try the next one
   automatically** enabled, a failed provider is skipped transparently.
4. Press **Generate document**. The log shows which provider and model produced
   the result.

Files are saved to `Documents\PrintDesk_Topics\` (change it in Settings) and a
portable copy goes to `topics\<entered phrase>\` next to the EXE. The filename
is the topic title plus a timestamp, so nothing is overwritten.

Generating the same (or a very similar) phrase again loads the saved topic from
`topics\` in under a second — Gemini is not contacted.

If Gemini changes its page and the reply cannot be parsed, the app retries with
a stricter prompt and keeps the raw reply available under **Raw reply** for
diagnosis.

---

## Settings

`Settings` (header, or `Ctrl+,`):

- **Interface language** — English / العربية.
- **Documents folder** — where generated `.docx` files go.
- **Automation browser** — Chrome / Edge / Playwright Chromium, hidden or visible.
- **Chrome profile folder** — keep this dedicated to PrintDesk.
- **Default search engine**, minimum image size, maximum download size,
  navigation and Gemini timeouts.
- **Show the browser automatically when a site blocks automation**.
- **Clear temp cache**, **Open log folder**, **Restore defaults**.

Settings live in `%LOCALAPPDATA%\PrintDeskStudio\settings.json` and are written
atomically.

---

## Build a standalone .exe

```powershell
.\build.ps1 -Clean
```

The script creates/uses `.venv`, installs `requirements.txt`, runs the smoke
test, regenerates `assets\printdesk.ico`, then builds with PyInstaller.

Result: **`dist\PrintDeskStudio\PrintDeskStudio.exe`** plus a `_internal\`
folder holding its dependencies. Distribute the whole `dist\PrintDeskStudio`
folder (e.g. as a ZIP) — the EXE must stay next to `_internal`. Settings,
logs and temp files still live under `%LOCALAPPDATA%\PrintDeskStudio`, while
the saved `images\` and `topics\` libraries live next to the EXE and travel
with the folder.

`build.ps1` moves `dist\PrintDeskStudio\images` and `topics` aside before
PyInstaller and restores them afterwards, so rebuilding never deletes the
user's library (even with `-Clean`).

Why one-folder instead of one-file? A one-file PyInstaller build re-extracts
~250 MB of DLLs (PySide6 + Playwright's Node driver) into `%TEMP%` on every
launch, which made the window take 50–70 seconds to appear. The one-folder
build extracts nothing at startup, so the window appears in a few seconds.

Notes:
- Playwright's driver (including its Node runtime) is bundled in `_internal`.
  The browser itself is **not**: the app drives your installed Chrome/Edge.
- If you prefer Edge only, choose it in Settings; the exe works the same.
- Antivirus may scan the fresh unsigned build on first launch; that is normal
  for PyInstaller executables.

---

## Project layout

```
PrintDeskStudio/
├─ main.py                     # launcher
├─ run.ps1                     # start from source
├─ build.ps1                   # one-folder build
├─ PrintDeskStudio.spec        # PyInstaller definition
├─ version_info.txt            # exe version resource
├─ requirements.txt
├─ assets/                     # generated icon (build.ps1 creates it)
├─ scripts/
│  ├─ smoke_test.py            # offline render/docx/parser checks
│  └─ make_icon.py             # brand .ico generator
└─ printdesk/
   ├─ main.py                  # QApplication bootstrap, logging, excepthook
   ├─ config.py                # Settings dataclass + atomic JSON
   ├─ paths.py                 # known folders, temp sessions, cleanup
   ├─ i18n.py                  # live English/Arabic translator
   ├─ logging_setup.py         # rotating log + Qt log bridge
   ├─ core/
   │  ├─ models.py             # ImageItem, SheetOptions, TopicDoc, Section
   │  ├─ chrome.py             # browser detection + Playwright session
   │  ├─ image_search.py       # Google/Bing scraping and downloading
   │  ├─ image_utils.py        # validation, thumbnails, grayscale
   │  ├─ sheet_render.py       # grid geometry, preview, print, PDF
   │  ├─ printers.py           # enumeration + DEVMODE colour/paper guard
   │  ├─ gemini.py             # prompt, page automation, retries
   │  ├─ ai_api.py             # OpenAI-compatible client + provider fallback
   │  ├─ ai_models.py          # model catalogues + best-free ranking
   │  ├─ topic_parse.py        # robust JSON extraction/repair
   │  ├─ library.py            # portable images/topics library + fuzzy match
   │  ├─ docx_builder.py       # formatted .docx (RTL aware)
   │  └─ docx_print.py         # Word COM printing / open
   ├─ workers/__init__.py      # QThread workers for every long task
   └─ ui/
      ├─ theme.py              # palette + QSS
      ├─ icons.py              # vector icons + brand mark
      ├─ widgets.py            # cards, flow layout, banners, log panel…
      ├─ image_tab.py          # image workflow
      ├─ topic_tab.py          # topic workflow
      ├─ preview_html.py       # TopicDoc → HTML preview
      ├─ preview_dialog.py     # full sheet preview / image viewer
      ├─ settings_dialog.py
      └─ main_window.py        # header, tabs, status bar, shutdown
```

---

## Troubleshooting

**“The automation Chrome profile is already open.”**
Close the Chrome window that uses the PrintDesk profile (or change the profile
folder in Settings), then retry. Only one process can own a Chrome profile.

**Google shows a consent page / CAPTCHA.**
Open **Open Chrome**, complete it once, close the window, then retry. Enabling
“Show the browser automatically when a site blocks automation” helps with
future consent screens.

**No images found.**
Try another term or switch the engine in Settings. Very strict queries (long
sentences) usually return fewer usable originals; 1–4 words work best.

**Gemini reply could not be parsed.**
Press **Raw reply** to see what the page returned. Usually a sign-in or consent
screen appeared; open Chrome once, sign in, close it, and regenerate.

**Colour/B&W is ignored on one printer.**
Some drivers reject per-user `DEVMODE` changes (for example *Microsoft Print to
PDF*). The app falls back to software grayscale and says so in the completion
message. Choose the real printer for driver-level B&W.

**Printing a document fails.**
Direct printing uses Word COM. If Word is not installed, the app falls back to
the Windows “print” verb, which opens the default handler. Install Word for the
most reliable result.

**Where are the logs?**
`%LOCALAPPDATA%\PrintDeskStudio\logs\printdesk.log` (rotating, 3 × 2 MB).
Use **Settings → Open log folder**.

**Reset everything.**
Close the app and delete `%LOCALAPPDATA%\PrintDeskStudio`. Generated documents in
`Documents\PrintDesk_Topics` are not touched. The portable `images\` and
`topics\` folders next to the EXE are also left alone; delete a single phrase
folder to force a fresh online search for it.

---

## Notes and limitations

- The app automates the public Google Images / Bing Images pages and the Gemini
  web UI. Their markup can change; selectors are defensive but may need updates
  over time. Use in line with the providers' terms and your local policies.
- Download only images you have the right to print.
- PDF export uses the same layout engine as printing, which makes it a safe way
  to check a job before spending paper.
- The interface ships in English and Arabic. Generated topics support Arabic,
  French and English independently of the interface language.
