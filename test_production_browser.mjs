#!/usr/bin/env node
/**
 * Zero-dependency headless Google Chrome E2E & responsive layout test suite
 * for https://sudoku.vanniekerks.net/ using Chrome DevTools Protocol (CDP)
 * over Node v24's built-in WebSocket.
 *
 * Uses only 1 GET /api/new-game call (stays well under the 20/60s rate limit).
 */

import { spawn } from 'node:child_process';
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import process from 'node:process';

function parseArgs(argv) {
    const opts = {
        url: process.env.SUDOKU_PROD_URL || 'https://sudoku.vanniekerks.net',
        timeoutMs: 15000,
    };
    for (let i = 0; i < argv.length; i++) {
        if (argv[i] === '--url' && argv[i + 1]) {
            opts.url = argv[++i];
        } else if (argv[i] === '--timeout-ms' && argv[i + 1]) {
            opts.timeoutMs = parseInt(argv[++i], 10) || 15000;
        }
    }
    opts.url = opts.url.replace(/\/+$/, '');
    return opts;
}

function assert(cond, msg) {
    if (!cond) {
        throw new Error(`Assertion failed: ${msg}`);
    }
}

function sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
}

async function resolveChromeBin() {
    if (process.env.CHROME_BIN) return process.env.CHROME_BIN;
    const candidates = [
        '/usr/bin/google-chrome',
        '/usr/bin/chromium',
        '/usr/bin/chromium-browser',
        'google-chrome',
        'chromium',
    ];
    for (const bin of candidates) {
        if (bin.startsWith('/')) {
            try {
                await fs.access(bin);
                return bin;
            } catch {
                // try next
            }
        }
    }
    return 'google-chrome';
}

class CDPClient {
    constructor(wsUrl, defaultTimeoutMs = 15000) {
        this.wsUrl = wsUrl;
        this.defaultTimeoutMs = defaultTimeoutMs;
        this.ws = null;
        this.nextId = 1;
        this.pending = new Map();
        this.listeners = new Map();
    }

    async connect() {
        await new Promise((resolve, reject) => {
            const ws = new WebSocket(this.wsUrl);
            this.ws = ws;
            const timer = setTimeout(() => reject(new Error('CDP WebSocket connect timeout')), this.defaultTimeoutMs);
            ws.addEventListener('open', () => {
                clearTimeout(timer);
                resolve();
            });
            ws.addEventListener('error', (err) => {
                clearTimeout(timer);
                reject(new Error(`CDP WebSocket error: ${err?.message || 'unknown'}`));
            });
            ws.addEventListener('message', (event) => {
                const msg = JSON.parse(String(event.data));
                if (msg.id !== undefined) {
                    const entry = this.pending.get(msg.id);
                    if (entry) {
                        this.pending.delete(msg.id);
                        clearTimeout(entry.timer);
                        if (msg.error) {
                            entry.reject(new Error(`CDP ${entry.method} error: ${msg.error.message}`));
                        } else {
                            entry.resolve(msg.result);
                        }
                    }
                } else if (msg.method) {
                    const handlers = this.listeners.get(msg.method);
                    if (handlers) {
                        for (const fn of handlers) fn(msg.params, msg.sessionId);
                    }
                }
            });
        });
    }

    on(method, fn) {
        if (!this.listeners.has(method)) this.listeners.set(method, []);
        this.listeners.get(method).push(fn);
    }

    off(method, fn) {
        const handlers = this.listeners.get(method);
        if (!handlers) return;
        const idx = handlers.indexOf(fn);
        if (idx !== -1) handlers.splice(idx, 1);
    }

    send(method, params = {}, sessionId = null, timeoutMs = this.defaultTimeoutMs) {
        return new Promise((resolve, reject) => {
            const id = this.nextId++;
            const payload = { id, method, params };
            if (sessionId) payload.sessionId = sessionId;
            const timer = setTimeout(() => {
                this.pending.delete(id);
                reject(new Error(`CDP timeout waiting for ${method}`));
            }, timeoutMs);
            this.pending.set(id, { resolve, reject, timer, method });
            this.ws.send(JSON.stringify(payload));
        });
    }

    close() {
        for (const [, entry] of this.pending) {
            clearTimeout(entry.timer);
            entry.reject(new Error(`CDP client closed while waiting for ${entry.method}`));
        }
        this.pending.clear();
        if (this.ws && this.ws.readyState <= 1) {
            this.ws.close();
        }
    }
}

async function launchChrome(chromeBin, tmpDir, timeoutMs) {
    const args = [
        '--headless=new',
        '--disable-gpu',
        '--no-first-run',
        '--no-default-browser-check',
        '--disable-background-networking',
        '--disable-extensions',
        '--window-size=1280,800',
        '--remote-debugging-port=0',
        `--user-data-dir=${tmpDir}`,
        'about:blank',
    ];
    const proc = spawn(chromeBin, args, { stdio: ['ignore', 'pipe', 'pipe'] });

    const wsUrl = await new Promise((resolve, reject) => {
        let stderrBuf = '';
        const timer = setTimeout(() => {
            try { proc.kill('SIGKILL'); } catch {}
            reject(new Error(`Chrome DevTools did not start in time. stderr:\n${stderrBuf}`));
        }, timeoutMs);

        proc.stderr.on('data', (chunk) => {
            const text = chunk.toString('utf-8');
            stderrBuf += text;
            const match = stderrBuf.match(/DevTools listening on (ws:\/\/[^\s]+)/);
            if (match) {
                clearTimeout(timer);
                resolve(match[1]);
            }
        });
        proc.on('exit', (code) => {
            clearTimeout(timer);
            reject(new Error(`Chrome exited prematurely with code ${code}. stderr:\n${stderrBuf}`));
        });
    });

    return { proc, wsUrl };
}

async function runBrowserTests({ url, timeoutMs }) {
    const chromeBin = await resolveChromeBin();
    const tmpDir = await fs.mkdtemp(path.join(os.tmpdir(), 'sudoku-e2e-'));
    const targetOrigin = new URL(url).origin;

    let proc = null;
    let cdp = null;
    try {
        const launched = await launchChrome(chromeBin, tmpDir, timeoutMs);
        proc = launched.proc;
        cdp = new CDPClient(launched.wsUrl, timeoutMs);
        await cdp.connect();

        const { targetId } = await cdp.send('Target.createTarget', { url: 'about:blank' });
        const { sessionId } = await cdp.send('Target.attachToTarget', { targetId, flatten: true });

        const sendPage = (method, params = {}) => cdp.send(method, params, sessionId, timeoutMs);

        await sendPage('Page.enable');
        await sendPage('Runtime.enable');
        await sendPage('Network.enable');
        await sendPage('Emulation.setDeviceMetricsOverride', {
            width: 1280,
            height: 800,
            deviceScaleFactor: 1,
            mobile: false,
        });

        const runtimeExceptions = [];
        const consoleErrors = [];
        const networkErrors = [];
        const requestUrls = new Map();

        cdp.on('Runtime.exceptionThrown', (params, sid) => {
            if (sid !== sessionId) return;
            const desc = params?.exceptionDetails?.exception?.description || params?.exceptionDetails?.text || 'Unknown exception';
            runtimeExceptions.push(desc);
        });
        cdp.on('Runtime.consoleAPICalled', (params, sid) => {
            if (sid !== sessionId) return;
            if (params.type === 'error') {
                const text = (params.args || []).map((a) => a.value ?? a.description ?? '').join(' ');
                consoleErrors.push(text);
            }
        });
        cdp.on('Network.requestWillBeSent', (params, sid) => {
            if (sid !== sessionId) return;
            requestUrls.set(params.requestId, params.request?.url || '');
        });
        cdp.on('Network.responseReceived', (params, sid) => {
            if (sid !== sessionId) return;
            const respUrl = params.response?.url || '';
            const status = params.response?.status || 0;
            if (respUrl.startsWith(targetOrigin) && status >= 400) {
                networkErrors.push(`HTTP ${status} ${respUrl}`);
            }
        });
        cdp.on('Network.loadingFailed', (params, sid) => {
            if (sid !== sessionId) return;
            if (params.canceled) return;
            const reqUrl = requestUrls.get(params.requestId) || '';
            if (reqUrl.startsWith(targetOrigin)) {
                networkErrors.push(`LOAD_FAIL ${params.errorText || 'unknown'} ${reqUrl}`);
            }
        });

        async function evalJS(expression) {
            const res = await sendPage('Runtime.evaluate', {
                expression,
                awaitPromise: true,
                returnByValue: true,
            });
            if (res.exceptionDetails) {
                throw new Error(`Page eval exception: ${res.exceptionDetails.exception?.description || res.exceptionDetails.text}`);
            }
            return res.result?.value;
        }

        async function waitFor(expression, label, maxMs = timeoutMs) {
            const deadline = Date.now() + maxMs;
            while (Date.now() < deadline) {
                const val = await evalJS(`Boolean(${expression})`);
                if (val) return;
                await sleep(100);
            }
            throw new Error(`Timed out waiting for: ${label}`);
        }

        function waitForLoadEvent(label = 'Page.loadEventFired') {
            return new Promise((resolve, reject) => {
                const handler = (_, sid) => {
                    if (sid !== sessionId) return;
                    clearTimeout(timer);
                    cdp.off('Page.loadEventFired', handler);
                    resolve();
                };
                const timer = setTimeout(() => {
                    cdp.off('Page.loadEventFired', handler);
                    reject(new Error(`Timed out waiting for ${label}`));
                }, timeoutMs);
                cdp.on('Page.loadEventFired', handler);
            });
        }

        // 1. Fresh load & Difficulty Modal
        const loadPromise = waitForLoadEvent('initial Page.loadEventFired');
        await sendPage('Page.navigate', { url });
        await loadPromise;

        await waitFor(
            `getComputedStyle(document.getElementById('difficulty-modal')).display === 'flex'`,
            'difficulty modal visible on fresh load'
        );

        const gridCheck = await evalJS(`(() => {
            const cells = document.querySelectorAll('#sudoku-board .cell').length;
            const rows = Array.from(document.querySelectorAll('.row-label')).map(el => el.textContent.trim()).join('');
            const cols = Array.from(document.querySelectorAll('.col-label')).map(el => el.textContent.trim()).join('');
            const diffBtns = ['easy', 'medium', 'hard', 'diabolical', 'extreme'].map(
                d => Boolean(document.getElementById(d + '-difficulty-btn'))
            );
            return { cells, rows, cols, allDiffBtns: diffBtns.every(Boolean) };
        })()`);
        assert(gridCheck.cells === 81, `Expected 81 cells, got ${gridCheck.cells}`);
        assert(gridCheck.rows === 'ABCDEFGHJ', `Expected row labels ABCDEFGHJ, got ${gridCheck.rows}`);
        assert(gridCheck.cols === '123456789', `Expected col labels 123456789, got ${gridCheck.cols}`);
        assert(gridCheck.allDiffBtns, 'Difficulty modal missing one or more of Easy/Medium/Hard/Diabolical/Extreme buttons');

        // Start Easy game (only 1 /api/new-game call in browser suite)
        await evalJS(`document.getElementById('easy-difficulty-btn').click()`);
        await waitFor(
            `getComputedStyle(document.getElementById('difficulty-modal')).display === 'none' && document.querySelectorAll('#sudoku-board .cell.original').length >= 35`,
            'easy game loaded and difficulty modal closed'
        );
        console.log('PASS [Browser] Fresh load, A-J/1-9 coordinates, Difficulty modal -> Easy puzzle');

        // 2. Landscape RH vs LH keypad layout + Portrait non-interference
        const rhRects = await evalJS(`(() => {
            const board = document.getElementById('board-wrapper').getBoundingClientRect();
            const sidebar = document.getElementById('controls-sidebar').getBoundingClientRect();
            const palette = document.getElementById('number-palette').getBoundingClientRect();
            return {
                board: { left: board.left, right: board.right, top: board.top, bottom: board.bottom },
                sidebar: { left: sidebar.left, right: sidebar.right, top: sidebar.top, bottom: sidebar.bottom },
                palette: { left: palette.left, right: palette.right, top: palette.top, bottom: palette.bottom },
                scrollW: document.documentElement.scrollWidth,
                innerW: window.innerWidth,
                innerH: window.innerHeight,
            };
        })()`);
        assert(
            rhRects.sidebar.left >= rhRects.board.right - 2,
            `RH landscape expected sidebar right of board: board.right=${rhRects.board.right}, sidebar.left=${rhRects.sidebar.left}`
        );
        assert(
            rhRects.scrollW <= rhRects.innerW + 2 && rhRects.palette.bottom <= rhRects.innerH + 2,
            `RH landscape overflowed viewport: scrollW=${rhRects.scrollW}/${rhRects.innerW}, palette.bottom=${rhRects.palette.bottom}/${rhRects.innerH}`
        );

        // Open Settings -> Switch to LH mode
        await evalJS(`document.getElementById('settings-btn').click()`);
        await waitFor(
            `getComputedStyle(document.getElementById('settings-modal')).display === 'flex'`,
            'settings modal open'
        );
        await evalJS(`document.getElementById('lh-mode-btn').click()`);

        const lhCheck = await evalJS(`(() => {
            const board = document.getElementById('board-wrapper').getBoundingClientRect();
            const sidebar = document.getElementById('controls-sidebar').getBoundingClientRect();
            return {
                hasClass: document.body.classList.contains('left-handed'),
                stored: localStorage.getItem('landscapeHandedness'),
                boardLeft: board.left,
                sidebarRight: sidebar.right,
            };
        })()`);
        assert(lhCheck.hasClass && lhCheck.stored === 'left', `LH toggle failed: ${JSON.stringify(lhCheck)}`);
        assert(
            lhCheck.sidebarRight <= lhCheck.boardLeft + 2,
            `LH landscape expected sidebar left of board: sidebar.right=${lhCheck.sidebarRight}, board.left=${lhCheck.boardLeft}`
        );

        // Close Settings modal before running portrait & compact viewport geometry checks
        await evalJS(`document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))`);
        await waitFor(
            `getComputedStyle(document.getElementById('settings-modal')).display === 'none'`,
            'settings modal closed via Escape'
        );

        // Real-device Chrome svh portrait viewport checks while LH mode is active:
        // Pixel 10 Pro XL (412x750, 448x750) and Kindle Fire HD 10 (800x1110, 800x1065)
        const portraitViewports = [
            { label: 'Pixel 10 Pro XL (412x750)', width: 412, height: 750, deviceScaleFactor: 3, mobile: true },
            { label: 'Pixel 10 Pro XL (448x750)', width: 448, height: 750, deviceScaleFactor: 3, mobile: true },
            { label: 'Kindle HD 10 (800x1110)', width: 800, height: 1110, deviceScaleFactor: 1.5, mobile: true },
            { label: 'Kindle HD 10 (800x1065)', width: 800, height: 1065, deviceScaleFactor: 1.5, mobile: true },
        ];
        let kindleBoardWidth = 0;
        for (const vp of portraitViewports) {
            await sendPage('Emulation.setDeviceMetricsOverride', {
                width: vp.width,
                height: vp.height,
                deviceScaleFactor: vp.deviceScaleFactor,
                mobile: vp.mobile,
            });
            await sleep(150);
            const rects = await evalJS(`(() => {
                const board = document.getElementById('board-wrapper').getBoundingClientRect();
                const sidebar = document.getElementById('controls-sidebar').getBoundingClientRect();
                const palette = document.getElementById('number-palette').getBoundingClientRect();
                return {
                    boardWidth: Math.round(board.width),
                    boardBottom: board.bottom,
                    sidebarTop: sidebar.top,
                    paletteBottom: palette.bottom,
                    scrollW: document.documentElement.scrollWidth,
                    scrollH: document.documentElement.scrollHeight,
                    innerW: window.innerWidth,
                    innerH: window.innerHeight,
                };
            })()`);
            assert(
                rects.sidebarTop >= rects.boardBottom - 2,
                `${vp.label} expected stacked layout even in LH mode: board.bottom=${rects.boardBottom}, sidebar.top=${rects.sidebarTop}`
            );
            assert(
                rects.scrollW <= rects.innerW + 1,
                `${vp.label} horizontal overflow: scrollW=${rects.scrollW}, innerW=${rects.innerW}`
            );
            assert(
                rects.scrollH <= rects.innerH + 1,
                `${vp.label} vertical overflow: scrollH=${rects.scrollH}, innerH=${rects.innerH}, palette.bottom=${rects.paletteBottom}`
            );
            if (vp.width === 800 && vp.height === 1110) {
                kindleBoardWidth = rects.boardWidth;
            }
        }

        // Restore desktop landscape viewport
        await sendPage('Emulation.setDeviceMetricsOverride', {
            width: 1280,
            height: 800,
            deviceScaleFactor: 1,
            mobile: false,
        });
        await sleep(100);
        console.log(`PASS [Browser] Responsive geometry: Tall Landscape RH -> LH swap, Pixel 10 Pro XL & Kindle HD 10 svh Portrait (board=${kindleBoardWidth}px)`);

        // 3. Theme toggle, Auto-fill Pencil Marks (H), Pen Input, Undo, Redo, Clear
        const themeAfter = await evalJS(`(() => {
            const before = document.body.classList.contains('dark-mode');
            document.getElementById('theme-toggle').click();
            const after = document.body.classList.contains('dark-mode');
            const pressed = document.getElementById('theme-toggle').getAttribute('aria-pressed');
            return { before, after, pressed };
        })()`);
        assert(themeAfter.after !== themeAfter.before && themeAfter.pressed === String(themeAfter.after),
            `Theme toggle mismatch: ${JSON.stringify(themeAfter)}`);

        await evalJS(`document.getElementById('hint-button').click()`);
        await waitFor(
            `document.querySelectorAll('#sudoku-board .pencil-grid').length > 0`,
            'pencil marks populated via /api/get-hints'
        );

        const targetInput = await evalJS(`(() => {
            const cells = Array.from(document.querySelectorAll('#sudoku-board .cell:not(.original)'));
            for (const cell of cells) {
                const marks = Array.from(cell.querySelectorAll('.pencil-mark'))
                    .map(el => el.textContent.trim())
                    .filter(Boolean);
                if (marks.length > 0) {
                    cell.click();
                    const digit = marks[0];
                    const btn = Array.from(document.querySelectorAll('.palette-number'))
                        .find(b => b.textContent.trim() === digit);
                    btn.click();
                    return { row: cell.dataset.row, col: cell.dataset.col, digit };
                }
            }
            return null;
        })()`);
        assert(targetInput !== null, 'Could not find empty cell with pencil marks to test Pen entry');

        const afterPen = await evalJS(`(() => {
            const cell = document.querySelector('.cell[data-row="${targetInput.row}"][data-col="${targetInput.col}"]');
            return { isUser: cell.classList.contains('user-entered'), text: cell.textContent.trim() };
        })()`);
        assert(afterPen.isUser && afterPen.text === targetInput.digit, `Pen entry failed: ${JSON.stringify(afterPen)}`);

        await evalJS(`document.getElementById('undo-button').click()`);
        const afterUndo = await evalJS(`(() => {
            const cell = document.querySelector('.cell[data-row="${targetInput.row}"][data-col="${targetInput.col}"]');
            return { isUser: cell.classList.contains('user-entered') };
        })()`);
        assert(!afterUndo.isUser, 'Undo did not revert user-entered digit');

        await evalJS(`document.getElementById('redo-button').click()`);
        const afterRedo = await evalJS(`(() => {
            const cell = document.querySelector('.cell[data-row="${targetInput.row}"][data-col="${targetInput.col}"]');
            return { isUser: cell.classList.contains('user-entered'), text: cell.textContent.trim() };
        })()`);
        assert(afterRedo.isUser && afterRedo.text === targetInput.digit, `Redo failed: ${JSON.stringify(afterRedo)}`);

        // Clear the test cell so the board is clean before checking Next Move Hint
        await evalJS(`(() => {
            const cell = document.querySelector('.cell[data-row="${targetInput.row}"][data-col="${targetInput.col}"]');
            cell.click();
            document.getElementById('backspace-icon').click();
        })()`);
        const afterClear = await evalJS(`(() => {
            const cell = document.querySelector('.cell[data-row="${targetInput.row}"][data-col="${targetInput.col}"]');
            const hasPencilGrid = cell.querySelector('.pencil-grid') !== null;
            return {
                isUser: cell.classList.contains('user-entered'),
                hasPencilGrid,
                text: cell.textContent.trim(),
            };
        })()`);
        assert(
            !afterClear.isUser && (afterClear.hasPencilGrid || afterClear.text === ''),
            `Backspace clear failed: ${JSON.stringify(afterClear)}`
        );
        console.log('PASS [Browser] Theme toggle, Auto-fill pencil marks (H), Pen input, Undo, Redo, Clear');

        // 4. Next Move Hint Coach: 3-stage walkthrough, non-blocking layout, zero auto-play, Escape dismiss
        const boardSnapshotBefore = await evalJS(`(() =>
            Array.from(document.querySelectorAll('#sudoku-board .cell')).map(c =>
                c.classList.contains('original') || c.classList.contains('user-entered') ? c.textContent.trim() : '0'
            ).join('')
        )()`);

        await evalJS(`document.getElementById('next-hint-btn').click()`);
        await waitFor(
            `!document.getElementById('hint-panel').hidden && document.getElementById('hint-strategy-name').textContent.trim().length > 0`,
            'hint panel opened with strategy name'
        );

        const stage1 = await evalJS(`(() => {
            const panel = document.getElementById('hint-panel').getBoundingClientRect();
            const board = document.getElementById('sudoku-board').getBoundingClientRect();
            const learnLink = document.getElementById('hint-learn-link');
            const learnBtn = document.getElementById('hint-learn-btn');
            return {
                name: document.getElementById('hint-strategy-name').textContent.trim(),
                tier: document.getElementById('hint-tier-badge').textContent.trim(),
                title: document.getElementById('hint-stage-title').textContent.trim(),
                learnLinkHidden: learnLink.hidden,
                learnLinkHref: learnLink.getAttribute('href') || '',
                learnBtnHidden: learnBtn.hidden,
                learnBtnHref: learnBtn.getAttribute('href') || '',
                nonOverlapping: (panel.left >= board.right - 2) || (panel.right <= board.left + 2) || (panel.top >= board.bottom - 2),
            };
        })()`);
        assert(stage1.name.length > 0 && stage1.tier.length > 0, `Missing hint badge info: ${JSON.stringify(stage1)}`);
        assert(stage1.title.includes('Step 1 of 3'), `Expected Step 1 of 3, got ${stage1.title}`);
        assert(stage1.nonOverlapping, `Hint panel overlaps #sudoku-board`);
        assert(!stage1.learnLinkHidden && stage1.learnLinkHref.startsWith('/learn'),
            `Expected visible header Learn link on Step 1: ${JSON.stringify(stage1)}`);
        assert(!stage1.learnBtnHidden && stage1.learnBtnHref === stage1.learnLinkHref,
            `Expected visible Step 1 Learn Method button matching header link: ${JSON.stringify(stage1)}`);

        await evalJS(`document.getElementById('hint-next-btn').click()`);
        const stage2 = await evalJS(`(() => ({
            title: document.getElementById('hint-stage-title').textContent.trim(),
            learnLinkHidden: document.getElementById('hint-learn-link').hidden,
            learnBtnHidden: document.getElementById('hint-learn-btn').hidden,
        }))()`);
        assert(stage2.title.includes('Step 2 of 3'), `Expected Step 2 of 3, got ${stage2.title}`);
        assert(!stage2.learnLinkHidden, 'Header Learn link should stay visible on Step 2');
        assert(stage2.learnBtnHidden, 'Footer Learn Method button should hide on Step 2');

        await evalJS(`document.getElementById('hint-next-btn').click()`);
        const stage3 = await evalJS(`(() => {
            const title = document.getElementById('hint-stage-title').textContent.trim();
            const highlighted = document.querySelectorAll('#sudoku-board .cell.hint-pattern, #sudoku-board .cell.hint-pivot, #sudoku-board .cell.hint-secondary, #sudoku-board .cell.hint-target').length;
            const snap = Array.from(document.querySelectorAll('#sudoku-board .cell')).map(c =>
                c.classList.contains('original') || c.classList.contains('user-entered') ? c.textContent.trim() : '0'
            ).join('');
            return { title, highlighted, snap };
        })()`);
        assert(stage3.title.includes('Step 3 of 3'), `Expected Step 3 of 3, got ${stage3.title}`);
        assert(stage3.highlighted > 0, 'Expected board cell highlights at Step 3 of 3');
        assert(stage3.snap === boardSnapshotBefore, 'Hint coach unexpectedly mutated board values (auto-played a move)!');

        // Verify Hint-open portrait layout stays within viewport without scrolling on Kindle & Pixel
        for (const vp of [
            { label: 'Kindle HD 10 + Hint (800x1110)', width: 800, height: 1110, deviceScaleFactor: 1.5, mobile: true },
            { label: 'Pixel 10 Pro XL + Hint (412x750)', width: 412, height: 750, deviceScaleFactor: 3, mobile: true },
        ]) {
            await sendPage('Emulation.setDeviceMetricsOverride', {
                width: vp.width,
                height: vp.height,
                deviceScaleFactor: vp.deviceScaleFactor,
                mobile: vp.mobile,
            });
            await sleep(150);
            const hintVp = await evalJS(`(() => ({
                scrollW: document.documentElement.scrollWidth,
                scrollH: document.documentElement.scrollHeight,
                innerW: window.innerWidth,
                innerH: window.innerHeight,
            }))()`);
            assert(
                hintVp.scrollW <= hintVp.innerW + 1,
                `${vp.label} horizontal overflow: scrollW=${hintVp.scrollW}, innerW=${hintVp.innerW}`
            );
            assert(
                hintVp.scrollH <= hintVp.innerH + 1,
                `${vp.label} vertical overflow: scrollH=${hintVp.scrollH}, innerH=${hintVp.innerH}`
            );
        }

        // Restore desktop landscape viewport before Escape dismiss
        await sendPage('Emulation.setDeviceMetricsOverride', {
            width: 1280,
            height: 800,
            deviceScaleFactor: 1,
            mobile: false,
        });
        await sleep(100);

        // Dismiss Hint with Escape
        await evalJS(`document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))`);
        const afterDismiss = await evalJS(`(() => ({
            hidden: document.getElementById('hint-panel').hidden,
            remHighlights: document.querySelectorAll('#sudoku-board .cell.hint-pattern, #sudoku-board .cell.hint-pivot, #sudoku-board .cell.hint-secondary, #sudoku-board .cell.hint-target').length,
        }))()`);
        assert(afterDismiss.hidden && afterDismiss.remHighlights === 0,
            `Escape did not cleanly dismiss hint: ${JSON.stringify(afterDismiss)}`);
        console.log(`PASS [Browser] Next Move Hint Coach (${stage1.name} / ${stage1.tier}): 3 stages, highlights, zero auto-play, Escape dismiss`);

        // 5. Help & Strategy Modal + Open in SudokuWiki URL hook
        await evalJS(`document.getElementById('help').click()`);
        await waitFor(
            `getComputedStyle(document.getElementById('help-modal')).display === 'flex'`,
            'help modal open'
        );
        const helpText = await evalJS(`document.getElementById('help-modal').textContent`);
        assert(
            helpText.includes('Next Move Hint') && helpText.includes('Sudoku Strategy Guide'),
            'Help modal missing updated Hint / Strategy Guide sections'
        );
        await evalJS(`document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))`);
        await waitFor(
            `getComputedStyle(document.getElementById('help-modal')).display === 'none'`,
            'help modal closed'
        );

        const wikiUrl = await evalJS(`(() => {
            const origOpen = window.open;
            let captured = null;
            window.open = (u) => { captured = u; return {}; };
            try {
                document.getElementById('save-game-btn').click();
            } finally {
                window.open = origOpen;
            }
            return captured;
        })()`);
        assert(
            typeof wikiUrl === 'string' && wikiUrl.startsWith('https://www.sudokuwiki.org/sudoku.htm?bd='),
            `Unexpected SudokuWiki export URL: ${wikiUrl}`
        );
        console.log('PASS [Browser] Help & Strategy modal & Open in SudokuWiki export URL');

        // 6. localStorage auto-resume across page reload (with LH mode + entered digit preserved)
        const resumeMove = await evalJS(`(() => {
            const cell = document.querySelector('.cell[data-row="${targetInput.row}"][data-col="${targetInput.col}"]');
            cell.click();
            const btn = Array.from(document.querySelectorAll('.palette-number'))
                .find(b => b.textContent.trim() === '${targetInput.digit}');
            btn.click();
            return Boolean(localStorage.getItem('sudokuActiveGame_v1'));
        })()`);
        assert(resumeMove, 'Active game was not persisted to localStorage');

        const reloadPromise = waitForLoadEvent('reload Page.loadEventFired');
        await sendPage('Page.reload', { ignoreCache: false });
        await reloadPromise;

        await waitFor(
            `document.querySelectorAll('#sudoku-board .cell.original').length >= 35`,
            'resumed board rendered after reload'
        );
        const resumed = await evalJS(`(() => {
            const modalDisplay = getComputedStyle(document.getElementById('difficulty-modal')).display;
            const cell = document.querySelector('.cell[data-row="${targetInput.row}"][data-col="${targetInput.col}"]');
            return {
                modalDisplay,
                isUser: cell.classList.contains('user-entered'),
                text: cell.textContent.trim(),
                leftHanded: document.body.classList.contains('left-handed'),
            };
        })()`);
        assert(resumed.modalDisplay === 'none', `Difficulty modal reopened after reload: ${resumed.modalDisplay}`);
        assert(resumed.isUser && resumed.text === targetInput.digit, `Saved move lost across reload: ${JSON.stringify(resumed)}`);
        assert(resumed.leftHanded, 'LH landscape setting did not persist across reload');
        console.log('PASS [Browser] localStorage unfinished-game & LH-mode auto-resume across reload');

        // 7. Zero JS/Console/Network errors
        assert(runtimeExceptions.length === 0, `Uncaught page exceptions: ${runtimeExceptions.join(' | ')}`);
        assert(consoleErrors.length === 0, `Console errors: ${consoleErrors.join(' | ')}`);
        assert(networkErrors.length === 0, `Same-origin network errors: ${networkErrors.join(' | ')}`);
        console.log('PASS [Browser] Zero uncaught JS exceptions, console errors, or failed same-origin requests');
    } finally {
        if (cdp) {
            await cdp.send('Browser.close').catch(() => {});
            cdp.close();
        }
        if (proc && proc.exitCode === null) {
            await new Promise((resolve) => {
                const killTimer = setTimeout(() => {
                    try { proc.kill('SIGKILL'); } catch {}
                    resolve();
                }, 3000);
                proc.once('exit', () => {
                    clearTimeout(killTimer);
                    resolve();
                });
                try { proc.kill('SIGTERM'); } catch {}
            });
        }
        await fs.rm(tmpDir, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 }).catch(() => {});
    }
}

runBrowserTests(parseArgs(process.argv.slice(2))).catch((err) => {
    console.error(`FAIL [Browser]: ${err.message}`);
    process.exit(1);
});
