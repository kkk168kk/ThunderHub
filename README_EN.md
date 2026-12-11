# Thunder·HUB

[中文](README.md) | **English**

![Thunder·HUB](docs/hero.jpg)

> In the age of AI, everyone's desktop is littered with .bat files — Thunder·HUB collects them, sorts them, and launches them with one click.

## Why this exists

AI keeps getting stronger, and more and more people are vibe-coding little tools and agents — most of which start by double-clicking a `.bat` file.

Make enough of them, and a problem appears: your desktop and folders fill up with identical-looking bat icons, and every time you want to launch one, you have to hunt by filename.

Thunder·HUB is built for exactly that: **collect your bats (plus apps, shortcuts, folders and URLs), sort them into categories, then summon the launcher with a global hotkey — find it, click it, open it.** Always within reach.

A lightweight local launcher for Windows: double-click one `.bat` and a frameless app window opens; when you're done it retreats to the system tray. The UI is a cream-paper, black-ink, red-stamp sticker style.

## Screenshots

| Main window | Card context menu |
| --- | --- |
| ![Main window](docs/screenshots/main.png) | ![Context menu](docs/screenshots/context-menu.png) |

| Settings | Onboarding tour |
| --- | --- |
| ![Settings](docs/screenshots/settings.png) | ![Tour](docs/screenshots/tour.png) |

### UI experiment: “Spotlight” (Apple / macOS style)

> Standalone experiment — the main UI is untouched. `spotlight/` holds a frosted-glass Spotlight-like interface.

![Spotlight UI](docs/screenshots/spotlight.png)

- Open `spotlight/index.html` directly (demo data), or start Thunder·HUB and visit `http://127.0.0.1:47120/spotlight` to read your real collection.
- Press `Alt+D` to summon, type to search, use `←` `→` in the panel below the search box to switch category tabs (each tab lists that category), `Enter` to open, `Esc` to close.
- Design notes and next steps: [`spotlight/README.md`](spotlight/README.md).

---

## Features

- **Effortless collecting**: click to add / system file picker / **just drag files, shortcuts and folders into the window** (they land in the selected category)
- **Real icons**: automatically extracts icons from exe files and shortcuts
- **Category sidebar**: create / rename / delete / drag to reorder / right-click to recolor, drag cards onto a category to file them, collapsible to an icon rail
- **Card management**: click to launch, double-click a name to rename inline, right-click menu (open location / move to category / remove), drag to reorder
- **System tray**: closing the window only hides it to the tray; right-click the tray icon to reopen or quit for real
- **Global hotkey**: `Alt+D` by default to show/hide, **any custom combo supported** (press-to-record)
- **Data backup**: one-click JSON export / import — move to a new PC or share your setup
- **Launch on startup**: one toggle in settings (writes to the Windows startup folder)
- **Thoughtful details**: search filter, window size/position memory, delete confirmation, respects the system "reduce motion" preference
- **Bilingual**: 中文 / English toggle in the title bar, preference remembered
- **Onboarding tour**: a four-step guided tour on first launch (replayable in settings)

## Quick start

### Requirements

- Windows 10 / 11 (the Edge WebView2 runtime is built into almost every system)
- Python 3.10+ ([download](https://www.python.org/downloads/) — check **Add to PATH** during install)

### Run

```
Double-click Thunder Hub.bat
```

On first run it auto-installs dependencies (`pywebview` / `pystray` / `pillow`); after that it's double-click and go, with no console window.

## Cheat sheet

| Action | How |
| --- | --- |
| Add an item | Press `Alt+A`, or drag files into the window (lands in the selected category) |
| Launch | Click a card / `Enter` launches the first search result |
| Search | **Just start typing** (no need to click the box while the window is focused), or press `/` |
| New category | `Alt + N` |
| Rename | Double-click a card name / a category name |
| More actions | Right-click a card (open location, move to category, remove) |
| Reorder cards | Drag cards |
| Reorder categories | Drag categories in the sidebar |
| File a card | Drag it onto a sidebar category |
| Show / hide | `Alt + D` (customizable in settings) |
| Collapse sidebar | Button at the sidebar's top right |

## Settings

Open the settings panel via the gear in the title bar:

- **Launch on startup**: stays in the tray after you sign in to Windows
- **Start hidden in tray**: no window on launch — `Alt+D` whenever you need it
- **Global hotkey**: toggle + custom combo (applies after restart)
- **Quit on close**: by default closing only hides the window to the tray
- **Data**: export a backup, or restore categories and items from one

## Project structure

```
Thunder Hub.bat        Entry point (bootstrap: finds Python, installs deps, silent start)
server.py              Local server + window/tray/hotkey/icon extraction (stdlib + 3 deps)
icons.ps1              exe / lnk icon extraction (PowerShell)
app/
  index.html           UI structure
  style.css            Paper-sticker styling
  app.js               All frontend interactions
requirements.txt       Dependency list
```

The data file `launcher-data.json` (items, categories, settings) lives in the app directory as plain JSON — trivially backable-uppable.

## FAQ

**Q: Double-clicking the bat says Python is not found?**
Install Python 3.10+ with **Add to PATH** checked, or reopen the terminal after installing.

**Q: The window won't open / WebView2 errors?**
A few stripped-down systems lack the WebView2 runtime — grab it from [Microsoft](https://developer.microsoft.com/microsoft-edge/webview2/). If anything goes wrong, the app automatically falls back to a plain browser window.

**Q: The hotkey doesn't respond?**
If another program owns the combo it silently fails — pick a different one in settings. Hotkey changes apply after a restart.

## Testing

The repo ships acceptance scripts covering the API / pure-function layer, UI regression and end-to-end acceptance (requires Python 3.10+ and Playwright):

```powershell
pip install playwright
python -m playwright install chromium

python tests\api_acceptance.py      # API and pure functions (59 assertions)
python tests\test_window_state.py   # window position memory (11 assertions)
python tests\ui_regression.py       # UI regression (35 assertions)
python tests\spotlight_ui.py        # Spotlight UI (15 assertions)
python tests\e2e_acceptance.py      # end-to-end acceptance (172 criteria)
```

Tests run against a temporary copy and never touch your `launcher-data.json`.
Acceptance criteria, test reports and real-window (actual WebView2) verification records live in [`docs/qa/`](docs/qa/).

## License

[MIT](LICENSE)
