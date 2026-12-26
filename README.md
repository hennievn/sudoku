# Sudoku Game

A fast, accessible Sudoku web application designed to run locally or on a public VPS.

The backend uses `sudokutools` ([github.com/messersm/sudokutools](https://github.com/messersm/sudokutools)) for puzzle generation and candidate hints alongside a pure-Python singles grader and MRV backtracking fallback, paired with a responsive, WCAG-checked Vanilla JS and CSS frontend.

* **Layouts & Coordinates**: Responsive Portrait (`6×3` keypad) and Landscape (`2-column` with `3×6` or compact `6×3` keypad, plus configurable Left-Handed `LH` / Right-Handed `RH` keypad placement in Settings) layouts with `A–J` row and `1–9` column grid coordinates.
* **Strategy Coach & Controls**: Includes a 3-step progressive **Next Move Hint** coach (`Hint` / `M`) covering SudokuWiki Basic, Tough, and Diabolical strategies (with color-coded board/candidate highlights that lead without playing the move for you), **Auto-fill Pencil Marks** (`H`), automatic resume of unfinished puzzles via `localStorage`, visibility-aware timing, live rule-conflict highlighting, 100-step undo/redo, and peer-legal export to [SudokuWiki.org](https://www.sudokuwiki.org/).
* **Keyboard & Accessibility**: Full roving-tabindex grid focus, Arrow-key navigation, dynamic cell ARIA labels, modal focus trapping, and light/dark themes with OS theme detection.

---

## Local Development & Setup

### 1. Requirements
Ensure you have Python 3.10+ and `uv` installed (or standard `pip`).

### 2. Environment Setup
Create a virtual environment and install dependencies:

```bash
# Create a virtual environment
uv venv

# Activate the virtual environment
# On Linux/macOS:
source .venv/bin/activate
# On Windows:
.venv\Scripts\activate

# Install dependencies
uv pip install -r requirements.txt
```

### 3. Running the Server Locally
Launch the FastAPI server in development reload mode (optionally enabling `/docs` via `SUDOKU_ENABLE_DOCS=1`):

```bash
uvicorn main:app --reload
```

Open your browser and navigate to `http://127.0.0.1:8000` to play the game.

---

## Production Deployment (VPS Guide)

This application is designed to run behind **Caddy** and **Systemd**.

### 1. Caddy Server Setup
Add a reverse-proxy entry in `/etc/caddy/Caddyfile`:

```caddy
sudoku.vanniekerks.net {
    request_body {
        max_size 16KB
    }

    # Reverse proxy requests to the local Uvicorn application server
    reverse_proxy 127.0.0.1:8000

    # Enable standard compression
    encode gzip zstd

    # Security headers
    header {
        X-Content-Type-Options nosniff
        X-Frame-Options DENY
        Referrer-Policy strict-origin-when-cross-origin
        Content-Security-Policy "default-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; script-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none';"
    }
}
```

Restart Caddy to apply changes:
```bash
sudo systemctl restart caddy
```

### 2. Systemd Service Configuration
Create `/etc/systemd/system/sudoku.service` (adjusting paths and username as needed):

```ini
[Unit]
Description=Sudoku FastAPI Application Service
After=network.target

[Service]
User=hennie
WorkingDirectory=/home/hennie/Play/sudoku
ExecStart=/home/hennie/Play/sudoku/.venv/bin/uvicorn main:app --host 127.0.0.1 --port 8000 --workers 2
Restart=always
RestartSec=5
StandardOutput=journal
StandardError=journal
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
```

Reload Systemd, enable, and start the service:

```bash
sudo systemctl daemon-reload
sudo systemctl enable sudoku.service
sudo systemctl start sudoku.service
```

Monitor application logs:
```bash
sudo journalctl -u sudoku.service -f
```
