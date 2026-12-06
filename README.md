# Home Dashboard Demo

A standalone, sanitized showcase of a mobile-first **Home Dashboard** built for iOS-style dark-mode browsing, running entirely on **generated sample data** with zero real credentials, personal records, or external API dependencies.

## Features

- **Baby Tab (Luna)**:
  - Live awake/sleeping status banner with **nap sweet spot countdown** and visual wake-window progress bar.
  - **Nap sweet spot alert toggle** (5 minutes before sweet spot opens) synced with notification settings.
  - Hero KPI cards (**Last Feed**, **Last Sleep**, **Last Diaper**, **Today So Far**) with tap-to-drill-down detail views.
  - Interactive **24-hour timeline** plus recent **Feeds & Sleep log**, multi-day trends, and WHO growth percentile curves.
- **Podcasts Tab**:
  - Active player card with generated square cover artwork, artwork-tinted backdrop, scrubber play bar, speed control (`0.8x`–`2x`), and an **Up next** queue line.
  - **Autoplay switch** in the Podcasts per-tab tray (plus RSS feed & shared links management).
  - **One-episode share link pages** (`/s/<token>`) with dedicated standalone playback UI, HTTP `206 Partial Content` byte-range streaming, and instant revocation.
- **Per-Tab Drop-Down Tray**:
  - Tap any tab title with the chevron (`⌄`) in the top bar to drop down controls customized for that tab (Night tint & sweet-spot alerts on Baby; Autoplay & Sharing on Podcasts).
- **Settings → Notifications**:
  - Master **All notifications** switch plus per-alert toggles (**New podcast**, **Luna's nap sweet spot 5 min before**, **Morning & afternoon brief**).
  - Localhost Web Push wiring using environment variables (`VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, `VAPID_SUBJECT`), with graceful fallback to an ephemeral runtime keypair or local simulation when absent.

## How to Run

Requires Python 3.10+ (standard library only; no external packages required to run the demo).

```bash
python server.py
```

Then open [http://127.0.0.1:8787/](http://127.0.0.1:8787/) in your browser (best viewed at mobile width or via DevTools mobile emulation).

Optional environment variables (see [.env.example](.env.example)):

- `HOME_HOST` (default `127.0.0.1`)
- `HOME_PORT` (default `8787`)
- `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, `VAPID_SUBJECT` (optional; if omitted, an ephemeral in-memory keypair is generated at startup or push degrades gracefully)

## How the Grok Bot Fleet Built & Runs It

This project is part of a multi-agent personal engineering setup:

1. **Jarvis (Chief of Staff)** routes incoming requests and coordinates work across specialist **Grok Bots** (`Engineer`, `Cast`, `Baby bot`, `Scout`).
2. **Engineer** scopes features, writes implementation and verification plans, and dispatches coding work to **T3 Code** and **Gemini** cloud/local agents.
3. **T3 Code + Gemini** implement UI, backend routes, Playwright visual checks, and regression tests.
4. **`shared-brain`** acts as the shared memory repository holding fleet conventions, playbooks, and project rules—updated via a gated `staging -> collector -> approval -> merge` pipeline with automated guard checks.

See [docs/architecture.md](docs/architecture.md) for the full system diagram.

## Screenshots

Captured with Playwright at iPhone 14 viewport (`390×844`, `deviceScaleFactor=3`) against generated sample data:

| Baby (Luna) | Podcasts Player | Per-Tab Tray | Notification Settings |
| :---: | :---: | :---: | :---: |
| ![Baby Tab](docs/screenshots/baby.png) | ![Podcasts Tab](docs/screenshots/podcasts.png) | ![Per-Tab Tray](docs/screenshots/tray.png) | ![Notification Settings](docs/screenshots/notifications.png) |

## Running Tests

```bash
python -m unittest discover -s tests -v
```

## Demo & Privacy Notes

- All baby logs, audio clips (`.wav` tones), and cover art (`.png`) are **100% synthetic** and generated relative to the current time.
- Runtime media files are generated under `data/runtime/media/` (gitignored) when `server.py` starts.
- No secrets, private keys, or personal data are committed to this repository.
