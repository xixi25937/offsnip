# ShiYi v3.0

[中文](README.md) | [English](README_EN.md)

> Real-time screen translation tool · for games / videos / web pages

Automatically captures on-screen text → OCR recognition → translation → overlay display at original position. Supports three translation modes (fullscreen / application window / region), integrates AI translation engine, and provides rich performance and UI customization options.

v3.0 introduces the **Golden Engine** (DXGI acceleration + incremental OCR + multi-scale recognition + temporal-spatial filtering + SQLite cache), dramatically improving translation speed and accuracy.

## Features

### Three Translation Modes

| Mode | Scenario | Description |
|------|----------|-------------|
| **Fullscreen** | Web pages, desktop apps | Captures the entire screen, recognizes and translates all visible text |
| **Application** | Games, fullscreen apps | Selects a target window and translates only its content |
| **Region** | Video subtitles, specific areas | Drags to select a screen region; supports re-selection |

### Golden Engine (v3.0 New)

DXGI Desktop Duplication capture + dirty-rectangle incremental OCR + multi-scale recognition + temporal-spatial filtering + SQLite cache. Compared to the legacy solution (mss + RapidOCR), per-frame processing time drops from 7.3s to under 1.5s.

| Feature | Description |
|---------|-------------|
| **DXGI High-Speed Capture** | Windows 10 1903+ native API, hot path 0.1-6ms (mss: 25-40ms) |
| **Dirty-Rectangle Incremental OCR** | OCR only on changed screen regions, skip static content |
| **Multi-Scale Recognition** | Fullscreen low-res fast detection → text region high-res recognition, balancing speed and small-font accuracy |
| **Temporal-Spatial Filtering** | Consecutive N frames confirm text stability, filtering single-frame recognition noise |
| **SQLite Translation Cache** | 80%+ hit rate for repeated content, zero latency |
| **Legacy Compatibility** | One-click switch back to mss compatibility mode in settings |

> Golden Engine requires Windows 10 1903+ and the `dxcam` library. Automatically falls back to compatibility mode when unavailable.

### Multiple Translation Engines

- **AI Translation** (recommended): Supports OpenAI-compatible APIs (OpenAI / Doubao / third-party relays), batch translation, high accuracy
- **Baidu Translate**: Requires API key
- **Youdao Translate**: Requires API key, fast in China
- **DeepL**: Requires API key
- **MyMemory Free**: No configuration needed, ready to use

### Performance

- **OCR Acceleration**: Based on RapidOCR + ONNX Runtime, tunable parameters (detection threshold, resolution, confidence)
- **Model Warmup**: Preloads the OCR model at startup to avoid cold-start latency
- **Frame Change Detection**: Re-translates only when the screen changes (MAD algorithm, resists cursor-blink noise)
- **Dynamic Loop Interval**: Adjusts capture frequency based on processing speed
- **Translation Cache**: Avoids duplicate API requests for identical content

### Translation Quality

- **Paragraph Merging Algorithm**: Two-stage strategy (horizontal partition + vertical merge) that consolidates scattered text lines into complete paragraphs before translation
- **Text Compatibility Check**: Determines whether adjacent lines belong to the same paragraph based on language script types
- **URL / Code Filtering**: Automatically filters URLs, file paths, and code symbols
- **Overlap Detection**: Translation overlays auto-offset to prevent text stacking

### UI Customization

- **Match Original Font Size**: Translation result adapts to the original font size (enabled by default)
- **Adjustable Overlay Style**: Background opacity, font scale, border radius, padding, and spacing are all customizable
- **One-Click Initialize**: First-run wizard + re-initialization anytime
- **Bilingual Interface**: Supports 中文 / English UI switching
- **System Tray**: Minimize to tray for quick start/stop

## Quick Start

### Download Executable

Download `ShiYi.exe` from [Releases](../../releases) and double-click to run (no Python environment required).

### Run from Source

```bash
# 1. Clone the repository
git clone https://github.com/chen18924/shiyi-overlay-trans.git
cd shiyi-overlay-trans

# 2. Install dependencies
pip install -r requirements.txt

# 3. Run
python -m shiyi
```

> Requirements: Python 3.8+, Windows

## Usage Guide

### First Launch

On first run, an initialization wizard appears:

1. Select interface language (中文 / English)
2. Choose default translation provider
3. Choose translation preset (Performance / Balanced / Accurate)

The application automatically restarts after completion. Click the "Initialize" button in settings to re-configure anytime.

### Basic Workflow

1. On launch, the "ShiYi" title and a settings gear button appear in the top-left corner
2. Click the gear to open Settings, select a translation engine on the "Translation Source" tab and configure keys
3. On the "Performance" tab, choose the capture engine (DXGI High-Speed / mss Compatible) and translation preset
4. Return to the home page and choose a translation mode (Fullscreen / Application / Region)
5. Click the mode card to start; translation results overlay in real time at the original text position

### Shortcuts

| Shortcut | Function |
|----------|----------|
| `F6` | Start / Stop translation |
| `Esc` | Stop the current translation task |

### AI Translation Configuration

In Settings → Translation Source, select "AI Translation" and fill in:

| Field | Description | Example |
|-------|-------------|---------|
| API URL | OpenAI-compatible API endpoint | `https://api.openai.com/v1` |
| API Key | Your secret key | `sk-...` |
| Model | Model name | `gpt-4o-mini` |

Built-in quick presets for OpenAI, Doubao, etc., auto-fill with one click.

### Region Translation

1. Select the "Region Translation" mode
2. Click the card and drag to select a screen region
3. After translation starts, click "Re-select" to choose a new region

## Settings Reference

All settings are auto-saved to `config.json` and can be reset to defaults via the Initialize button.

### General Settings

| Setting | Description | Default |
|---------|-------------|---------|
| Interface Language | 中文 / English | 中文 |
| Default Provider | AI / Baidu / Youdao / DeepL / MyMemory | MyMemory |
| Translation Preset | Performance / Balanced / Accurate | Balanced |

### Performance Settings

| Setting | Description | Default |
|---------|-------------|---------|
| Capture Engine | DXGI High-Speed (recommended) / mss Compatible | DXGI |
| OCR Warmup | Preload model at startup | On |
| Frame Change Detection | Translate only when the screen changes | On |
| Dynamic Loop Interval | Adaptive capture frequency | On |
| Translation Cache | SQLite cache for results | On |
| Incremental OCR | Process only dirty-rectangle regions | On |
| Multi-Scale Recognition | Low-res fast detection + high-res recognition | On |
| Temporal-Spatial Filter | Consecutive frames confirm text stability | On |
| Fullscreen Resolution Cap | OCR image scaling size | 1152px |
| Detection Threshold (box_thresh) | Higher = faster, may miss text | 0.55 |

### UI Settings

| Setting | Description | Default |
|---------|-------------|---------|
| Match Original Font Size | Adapt to original font size | On |
| Background Opacity | Overlay transparency | 85% |
| Font Scale | Translation text scaling | 72% |
| Background Radius | Overlay corner radius | 5px |
| Horizontal/Vertical Padding | Overlay inner padding | 14px / 12px |
| Overlay Min Gap | Prevents label overlap | 4px |

## Project Structure

```
shiyi-overlay-trans/
├── shiyi/
│   ├── __main__.py             # Entry point
│   ├── config.py               # Configuration + preset definitions
│   ├── translation.py          # Translation core (multi-engine + AI batch + long-sentence split)
│   ├── capture.py              # mss compatible capture + window enumeration
│   ├── dxgi_capture.py         # DXGI high-speed capture + dirty-rectangle detection (Golden)
│   ├── worker.py               # Background translation thread (OCR + merge + incremental OCR)
│   ├── ocr_advanced.py         # Multi-scale OCR + temporal-spatial filtering (Golden)
│   ├── translate_cache.py      # SQLite translation cache (Golden)
│   ├── state.py                # Translation state encapsulation
│   ├── i18n.py                 # Multi-language framework (中文 / English)
│   ├── logo.py                 # Logo loading and corner processing
│   └── ui/
│       ├── settings_window.py  # Main UI + settings panel
│       ├── welcome_wizard.py   # First-run wizard / initialization
│       ├── overlay.py          # Translation overlay
│       ├── region_selector.py  # Region selector
│       └── game_dict_dialog.py # Glossary editor
├── assets/                     # Icon resources
├── data/                       # Data files (cache, dictionary)
├── tests/                      # Test scripts
├── shiyi.spec                  # PyInstaller packaging config
├── requirements.txt
└── README.md
```

## Development

### Run Tests

```bash
python -m pytest tests/
```

### Build Executable

```bash
pip install pyinstaller
pyinstaller shiyi.spec --clean --noconfirm
# Output: dist/ShiYi.exe
```

## Tech Stack

- **GUI Framework**: PySide6 (Qt for Python 6)
- **OCR Engine**: RapidOCR + ONNX Runtime
- **Translation API**: requests (HTTP connection pool reuse) + multi-source fallback chain
- **Screen Capture**: DXGI Desktop Duplication (Golden) / mss (Compatible)
- **Image Processing**: Pillow + NumPy
- **Translation Cache**: SQLite (WAL mode)
- **Multi-language**: Custom i18n framework

## License

[MIT License](LICENSE)
