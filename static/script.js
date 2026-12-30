document.addEventListener('DOMContentLoaded', () => {
    const GRID_SIZE = 9;
    const MAX_HISTORY_SIZE = 100;
    const FETCH_TIMEOUT_MS = 15000;
    const SAVED_GAME_KEY = 'sudokuActiveGame_v1';
    const ROW_LABELS = ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H', 'J'];

    // Safe localStorage wrappers for privacy-restricted browsers and sandboxed iframes
    function safeStorageGet(key) {
        try {
            return window.localStorage.getItem(key);
        } catch {
            return null;
        }
    }

    function safeStorageSet(key, value) {
        try {
            window.localStorage.setItem(key, value);
        } catch {
            // Storage unavailable or quota exceeded; degrade gracefully
        }
    }

    function safeStorageRemove(key) {
        try {
            window.localStorage.removeItem(key);
        } catch {
            // Ignore storage errors
        }
    }

    function createTimeoutSignal(ms) {
        if (typeof AbortSignal !== 'undefined' && typeof AbortSignal.timeout === 'function') {
            return { signal: AbortSignal.timeout(ms), cleanup: () => {} };
        }
        const controller = new AbortController();
        const timeoutId = setTimeout(() => {
            const err = new Error('Request timed out.');
            err.name = 'TimeoutError';
            controller.abort(err);
        }, ms);
        return {
            signal: controller.signal,
            cleanup: () => clearTimeout(timeoutId),
        };
    }

    // Elements
    const boardElement = document.getElementById('sudoku-board');
    const newGameBtn = document.getElementById('new-game');
    const nextHintBtn = document.getElementById('next-hint-btn');
    const saveGameBtn = document.getElementById('save-game-btn');
    const numberPalette = document.getElementById('number-palette');
    const checkSolutionBtn = document.getElementById('check-button');
    const statusElement = document.getElementById('status');
    const restartBtn = document.getElementById('restart-button');
    const hintBtn = document.getElementById('hint-button');
    const hintPanel = document.getElementById('hint-panel');
    const hintStrategyNameEl = document.getElementById('hint-strategy-name');
    const hintTierBadgeEl = document.getElementById('hint-tier-badge');
    const hintLearnLinkEl = document.getElementById('hint-learn-link');
    const hintCloseBtn = document.getElementById('hint-close-btn');
    const hintStageTitleEl = document.getElementById('hint-stage-title');
    const hintStageTextEl = document.getElementById('hint-stage-text');
    const hintPrevBtn = document.getElementById('hint-prev-btn');
    const hintNextBtn = document.getElementById('hint-next-btn');
    const hintLearnBtnEl = document.getElementById('hint-learn-btn');
    const hintShowCandidatesBtn = document.getElementById('hint-show-candidates-btn');
    const hintOpenWikiBtn = document.getElementById('hint-open-wiki-btn');
    const helpBtn = document.getElementById('help');
    const helpModal = document.getElementById('help-modal');
    const helpModalCloseBtn = helpModal.querySelector('.close-button');
    const solvedModal = document.getElementById('solved-modal');
    const solvedModalCloseBtn = solvedModal.querySelector('.close-button');
    const solvedSummaryElement = document.getElementById('solved-summary');
    const newGameSolvedBtn = document.getElementById('new-game-solved');
    const difficultyModal = document.getElementById('difficulty-modal');
    const difficultyModalCloseBtn = difficultyModal.querySelector('.close-button');
    const difficultyErrorElement = document.getElementById('difficulty-error');
    const easyDifficultyBtn = document.getElementById('easy-difficulty-btn');
    const mediumDifficultyBtn = document.getElementById('medium-difficulty-btn');
    const hardDifficultyBtn = document.getElementById('hard-difficulty-btn');
    const diabolicalDifficultyBtn = document.getElementById('diabolical-difficulty-btn');
    const extremeDifficultyBtn = document.getElementById('extreme-difficulty-btn');
    const pencilIcon = document.getElementById('pencil-icon');
    const penIcon = document.getElementById('pen-icon');
    const backspaceIcon = document.getElementById('backspace-icon');
    const themeToggle = document.getElementById('theme-toggle');
    const loadingIndicator = document.getElementById('loading-indicator');
    const settingsBtn = document.getElementById('settings-btn');
    const settingsModal = document.getElementById('settings-modal');
    const settingsModalCloseBtn = settingsModal.querySelector('.close-button');
    const errorCheckModeToggle = document.getElementById('error-check-mode-toggle');
    const autoUpdatePencilToggle = document.getElementById('auto-update-pencil-toggle');
    const lhModeBtn = document.getElementById('lh-mode-btn');
    const rhModeBtn = document.getElementById('rh-mode-btn');
    const timerDisplay = document.getElementById('timer');
    const undoButton = document.getElementById('undo-button');
    const redoButton = document.getElementById('redo-button');

    // Cache board cells, coordinate labels, and palette buttons once
    const cellElements = Array.from({ length: GRID_SIZE }, () => Array(GRID_SIZE).fill(null));
    boardElement.querySelectorAll('.cell').forEach(cell => {
        const r = parseInt(cell.dataset.row, 10);
        const c = parseInt(cell.dataset.col, 10);
        cellElements[r][c] = cell;
    });
    const rowLabelElements = Array.from(document.querySelectorAll('.row-label'));
    const colLabelElements = Array.from(document.querySelectorAll('.col-label'));
    const paletteNumberButtons = Array.from(numberPalette.querySelectorAll('.palette-number'));
    const allModals = [difficultyModal, helpModal, settingsModal, solvedModal];

    // Game state
    let board = [];
    let originalBoard = [];
    let solution = [];
    let pencilMarks = [];
    let manualRemovals = [];
    let selectedCell = null;
    let lastCellCoords = { r: 0, c: 0 };
    let pencilMode = false;
    let hintsLoaded = false;
    let errorCheckMode = true;
    let autoUpdatePencilEntries = true;
    let landscapeHandedness = 'right';
    let timerInterval = null;
    let accumulatedElapsedMs = 0;
    let timerStartedAt = null;
    let errorCells = [];
    let conflictCells = [];
    let currentDifficulty = 'hard';
    let isSolved = false;
    let lastFocusedElement = null;
    let activeHint = null;
    let activeHintStage = 0;

    let history = [];
    let historyPointer = -1;

    let isLoading = false;
    let previousContentKey = Array.from({ length: GRID_SIZE }, () => Array(GRID_SIZE).fill(null));
    let previousAriaLabel = Array.from({ length: GRID_SIZE }, () => Array(GRID_SIZE).fill(null));

    function isGameActive() {
        return Array.isArray(board) && board.length === GRID_SIZE;
    }

    function getOpenModal() {
        return allModals.find(modal => modal.style.display !== 'none') || null;
    }

    function isAnyModalOpen() {
        return getOpenModal() !== null;
    }

    function getModalFocusableElements(modal) {
        return Array.from(
            modal.querySelectorAll(
                'a[href], button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex="-1"])'
            )
        ).filter(el => !el.hidden && el.offsetParent !== null);
    }

    function openModal(modal) {
        if (modal === difficultyModal) {
            difficultyModalCloseBtn.hidden = !isGameActive();
        }
        const active = document.activeElement;
        if (
            !isAnyModalOpen() &&
            active &&
            active !== document.body &&
            active !== document.documentElement &&
            !allModals.some(m => m.contains(active))
        ) {
            lastFocusedElement = active;
        }
        modal.style.display = 'flex';
        const focusables = getModalFocusableElements(modal);
        if (focusables.length > 0) {
            const preferred = modal === difficultyModal
                ? (focusables.find(el => el.id === `${currentDifficulty}-difficulty-btn`) || focusables[0])
                : focusables[0];
            preferred.focus({ preventScroll: true });
        }
    }

    function closeModal(modal) {
        if (modal.style.display === 'none') return;
        modal.style.display = 'none';
        if (!isAnyModalOpen()) {
            const canRestore =
                lastFocusedElement &&
                document.contains(lastFocusedElement) &&
                !lastFocusedElement.disabled &&
                !lastFocusedElement.hidden &&
                lastFocusedElement.offsetParent !== null;
            const target = canRestore
                ? lastFocusedElement
                : (isSolved ? newGameBtn : (selectedCell || cellElements[0][0]));
            lastFocusedElement = null;
            if (target && typeof target.focus === 'function') {
                target.focus({ preventScroll: true });
            }
        }
    }

    function updateControlsDisabledState() {
        const editDisabled = isLoading || isSolved || !isGameActive();
        newGameBtn.disabled = isLoading;
        saveGameBtn.disabled = isLoading || !isGameActive();
        restartBtn.disabled = isLoading || !isGameActive();
        settingsBtn.disabled = isLoading;
        helpBtn.disabled = isLoading;
        easyDifficultyBtn.disabled = isLoading;
        mediumDifficultyBtn.disabled = isLoading;
        hardDifficultyBtn.disabled = isLoading;
        if (diabolicalDifficultyBtn) diabolicalDifficultyBtn.disabled = isLoading;
        if (extremeDifficultyBtn) extremeDifficultyBtn.disabled = isLoading;

        hintBtn.disabled = editDisabled;
        nextHintBtn.disabled = editDisabled;
        checkSolutionBtn.disabled = editDisabled;
        pencilIcon.disabled = editDisabled;
        penIcon.disabled = editDisabled;
        backspaceIcon.disabled = editDisabled;
        paletteNumberButtons.forEach(btn => {
            btn.disabled = editDisabled;
        });

        if (undoButton) {
            undoButton.disabled = historyPointer <= 0 || isLoading || isSolved;
        }
        if (redoButton) {
            redoButton.disabled = historyPointer >= history.length - 1 || isLoading || isSolved;
        }
    }

    function setLoading(loading) {
        isLoading = loading;
        updateControlsDisabledState();

        if (loading) {
            loadingIndicator.style.display = 'flex';
            setStatusMessage('Loading...', 'info');
        } else {
            loadingIndicator.style.display = 'none';
            if (statusElement.textContent === 'Loading...') {
                setStatusMessage('');
            }
            resumeTimer();
        }
    }

    function syncThemeToggleUI() {
        const isDarkMode = document.body.classList.contains('dark-mode');
        themeToggle.textContent = isDarkMode ? 'dark_mode' : 'light_mode';
        themeToggle.setAttribute('aria-pressed', String(isDarkMode));
    }

    function toggleTheme() {
        document.body.classList.toggle('dark-mode');
        const isDarkMode = document.body.classList.contains('dark-mode');
        syncThemeToggleUI();
        safeStorageSet('theme', isDarkMode ? 'dark' : 'light');
    }

    function getElapsedMs() {
        return accumulatedElapsedMs + (timerStartedAt !== null ? Math.max(0, performance.now() - timerStartedAt) : 0);
    }

    function formatTime(ms) {
        const totalSeconds = Math.max(0, Math.floor(ms / 1000));
        const hours = Math.floor(totalSeconds / 3600);
        const minutes = Math.floor((totalSeconds % 3600) / 60);
        const seconds = totalSeconds % 60;
        if (hours > 0) {
            return `${hours}:${minutes.toString().padStart(2, '0')}:${seconds.toString().padStart(2, '0')}`;
        }
        return `${minutes.toString().padStart(2, '0')}:${seconds.toString().padStart(2, '0')}`;
    }

    function updateTimer() {
        timerDisplay.textContent = formatTime(getElapsedMs());
    }

    function startTimer(initialMs = 0) {
        clearInterval(timerInterval);
        timerInterval = null;
        accumulatedElapsedMs = Math.max(0, Number(initialMs) || 0);
        timerStartedAt = document.hidden ? null : performance.now();
        updateTimer();
        timerInterval = setInterval(updateTimer, 1000);
    }

    function pauseTimer() {
        if (timerStartedAt !== null) {
            accumulatedElapsedMs += Math.max(0, performance.now() - timerStartedAt);
            timerStartedAt = null;
        }
        clearInterval(timerInterval);
        timerInterval = null;
        updateTimer();
    }

    function resumeTimer() {
        if (!isGameActive() || isSolved || isLoading || document.hidden) return;
        if (timerStartedAt === null) {
            timerStartedAt = performance.now();
        }
        if (timerInterval === null) {
            timerInterval = setInterval(updateTimer, 1000);
        }
        updateTimer();
    }

    function setStatusMessage(message, type = 'info') {
        if (!message) {
            statusElement.textContent = '';
            statusElement.className = '';
            return;
        }
        statusElement.textContent = message;
        statusElement.className = '';
        statusElement.classList.add(type);
    }

    function clearDifficultyError() {
        difficultyErrorElement.hidden = true;
        difficultyErrorElement.textContent = '';
    }

    function showDifficultyError(message) {
        difficultyErrorElement.textContent = message;
        difficultyErrorElement.hidden = false;
    }

    function updateErrors() {
        errorCells = [];
        for (let r = 0; r < GRID_SIZE; r++) {
            for (let c = 0; c < GRID_SIZE; c++) {
                if (originalBoard[r][c] === 0 && board[r][c] !== 0) {
                    if (board[r][c] !== solution[r][c]) {
                        errorCells.push([r, c]);
                    }
                }
            }
        }
    }

    // Check for real-time rule conflicts across the board
    function updateConflicts() {
        conflictCells = [];
        if (!errorCheckMode || !isGameActive()) return;

        const conflictSet = new Set();

        for (let r = 0; r < GRID_SIZE; r++) {
            for (let c = 0; c < GRID_SIZE; c++) {
                const num = board[r][c];
                if (num === 0) continue;

                for (let col = 0; col < GRID_SIZE; col++) {
                    if (col !== c && board[r][col] === num) {
                        conflictSet.add(`${r},${c}`);
                        conflictSet.add(`${r},${col}`);
                    }
                }

                for (let row = 0; row < GRID_SIZE; row++) {
                    if (row !== r && board[row][c] === num) {
                        conflictSet.add(`${r},${c}`);
                        conflictSet.add(`${row},${c}`);
                    }
                }

                const startRow = Math.floor(r / 3) * 3;
                const startCol = Math.floor(c / 3) * 3;
                for (let row = startRow; row < startRow + 3; row++) {
                    for (let col = startCol; col < startCol + 3; col++) {
                        if ((row !== r || col !== c) && board[row][col] === num) {
                            conflictSet.add(`${r},${c}`);
                            conflictSet.add(`${row},${col}`);
                        }
                    }
                }
            }
        }

        conflictCells = Array.from(conflictSet).map(coord => coord.split(',').map(Number));
    }

    function initPencilMarks() {
        pencilMarks = Array.from({ length: GRID_SIZE }, () =>
            Array.from({ length: GRID_SIZE }, () => new Set())
        );
    }

    function initManualRemovals() {
        manualRemovals = Array.from({ length: GRID_SIZE }, () =>
            Array.from({ length: GRID_SIZE }, () => new Set())
        );
    }

    function resetHistory() {
        history = [];
        historyPointer = -1;
    }

    function cloneState() {
        return {
            board: board.map(row => [...row]),
            pencilMarks: pencilMarks.map(row => row.map(set => new Set(set))),
            manualRemovals: manualRemovals.map(row => row.map(set => new Set(set))),
            hintsLoaded,
        };
    }

    function statesEqual(a, b) {
        if (!a || !b) return false;
        if (Boolean(a.hintsLoaded) !== Boolean(b.hintsLoaded)) return false;
        for (let r = 0; r < GRID_SIZE; r++) {
            for (let c = 0; c < GRID_SIZE; c++) {
                if (a.board[r][c] !== b.board[r][c]) return false;

                const marksA = a.pencilMarks[r][c];
                const marksB = b.pencilMarks[r][c];
                if (marksA.size !== marksB.size) return false;
                for (const val of marksA) {
                    if (!marksB.has(val)) return false;
                }

                const remA = a.manualRemovals[r][c];
                const remB = b.manualRemovals[r][c];
                if (remA.size !== remB.size) return false;
                for (const val of remA) {
                    if (!remB.has(val)) return false;
                }
            }
        }
        return true;
    }

    function persistActiveGame() {
        if (!isGameActive() || isSolved) {
            safeStorageRemove(SAVED_GAME_KEY);
            return;
        }
        const payload = {
            version: 1,
            difficulty: currentDifficulty,
            board,
            originalBoard,
            solution,
            pencilMarks: pencilMarks.map(row => row.map(s => Array.from(s))),
            manualRemovals: manualRemovals.map(row => row.map(s => Array.from(s))),
            hintsLoaded,
            elapsedMs: Math.round(getElapsedMs()),
        };
        safeStorageSet(SAVED_GAME_KEY, JSON.stringify(payload));
    }

    function isValidGrid(grid, minVal, maxVal) {
        if (!Array.isArray(grid) || grid.length !== GRID_SIZE) return false;
        return grid.every(
            row => Array.isArray(row) && row.length === GRID_SIZE &&
                row.every(v => Number.isInteger(v) && v >= minVal && v <= maxVal)
        );
    }

    function isValidMarksGrid(grid) {
        if (!Array.isArray(grid) || grid.length !== GRID_SIZE) return false;
        return grid.every(
            row => Array.isArray(row) && row.length === GRID_SIZE &&
                row.every(
                    cell => Array.isArray(cell) && cell.length <= GRID_SIZE &&
                        cell.every(v => Number.isInteger(v) && v >= 1 && v <= 9)
                )
        );
    }

    function isCompleteValidSolution(grid) {
        for (let r = 0; r < GRID_SIZE; r++) {
            const rowSet = new Set(grid[r]);
            if (rowSet.size !== GRID_SIZE) return false;
        }
        for (let c = 0; c < GRID_SIZE; c++) {
            const colSet = new Set();
            for (let r = 0; r < GRID_SIZE; r++) colSet.add(grid[r][c]);
            if (colSet.size !== GRID_SIZE) return false;
        }
        for (let br = 0; br < GRID_SIZE; br += 3) {
            for (let bc = 0; bc < GRID_SIZE; bc += 3) {
                const boxSet = new Set();
                for (let dr = 0; dr < 3; dr++) {
                    for (let dc = 0; dc < 3; dc++) {
                        boxSet.add(grid[br + dr][bc + dc]);
                    }
                }
                if (boxSet.size !== GRID_SIZE) return false;
            }
        }
        return true;
    }

    function restoreSavedGame() {
        const raw = safeStorageGet(SAVED_GAME_KEY);
        if (!raw) return false;
        try {
            const saved = JSON.parse(raw);
            if (!saved || saved.version !== 1) return false;
            if (
                !isValidGrid(saved.board, 0, 9) ||
                !isValidGrid(saved.originalBoard, 0, 9) ||
                !isValidGrid(saved.solution, 1, 9) ||
                !isCompleteValidSolution(saved.solution) ||
                !isValidMarksGrid(saved.pencilMarks) ||
                !isValidMarksGrid(saved.manualRemovals)
            ) {
                safeStorageRemove(SAVED_GAME_KEY);
                return false;
            }

            // Ensure every original given clue matches both board and solution
            for (let r = 0; r < GRID_SIZE; r++) {
                for (let c = 0; c < GRID_SIZE; c++) {
                    const orig = saved.originalBoard[r][c];
                    if (orig !== 0 && (saved.board[r][c] !== orig || saved.solution[r][c] !== orig)) {
                        safeStorageRemove(SAVED_GAME_KEY);
                        return false;
                    }
                }
            }

            // Do not resume an already-solved board
            const alreadySolved = saved.board.every((row, r) =>
                row.every((val, c) => val === saved.solution[r][c])
            );
            if (alreadySolved) {
                safeStorageRemove(SAVED_GAME_KEY);
                return false;
            }

            currentDifficulty = ['easy', 'medium', 'hard', 'diabolical', 'extreme'].includes(saved.difficulty)
                ? saved.difficulty
                : 'hard';
            board = saved.board.map(row => [...row]);
            originalBoard = saved.originalBoard.map(row => [...row]);
            solution = saved.solution.map(row => [...row]);
            pencilMarks = saved.pencilMarks.map(row => row.map(arr => new Set(arr)));
            manualRemovals = saved.manualRemovals.map(row => row.map(arr => new Set(arr)));
            hintsLoaded = Boolean(saved.hintsLoaded);
            isSolved = false;
            selectedCell = null;
            lastCellCoords = { r: 0, c: 0 };
            errorCells = [];
            resetHistory();
            updateConflicts();
            drawBoard();
            saveState();
            setPencilMode(false, true);
            const rawElapsed = Number(saved.elapsedMs);
            const safeElapsed = Number.isFinite(rawElapsed) && rawElapsed >= 0 ? rawElapsed : 0;
            startTimer(safeElapsed);
            updateControlsDisabledState();
            setStatusMessage('Resumed unfinished game.', 'info');
            return true;
        } catch {
            safeStorageRemove(SAVED_GAME_KEY);
            return false;
        }
    }

    function saveState({ isHintOnly = false } = {}) {
        const nextState = { ...cloneState(), isHintOnly };

        // Avoid pushing duplicate consecutive states into history
        if (historyPointer >= 0 && statesEqual(history[historyPointer], nextState)) {
            persistActiveGame();
            return;
        }

        // Truncate future redo history when branching
        if (historyPointer < history.length - 1) {
            history = history.slice(0, historyPointer + 1);
        }

        // Coalesce consecutive hint-only recalculations so hints stay undoable without bloating history
        if (isHintOnly && historyPointer >= 0 && history[historyPointer].isHintOnly) {
            history[historyPointer] = nextState;
        } else {
            history.push(nextState);
            if (history.length > MAX_HISTORY_SIZE) {
                history.shift();
            }
            historyPointer = history.length - 1;
        }

        updateControlsDisabledState();
        persistActiveGame();
    }

    function computePeerCandidateMask(row, col, applyManualRemovals) {
        const used = new Set();
        for (let i = 0; i < GRID_SIZE; i++) {
            const rowVal = board[row][i] || originalBoard[row][i];
            const colVal = board[i][col] || originalBoard[i][col];
            if (rowVal) used.add(rowVal);
            if (colVal) used.add(colVal);
        }
        const startRow = Math.floor(row / 3) * 3;
        const startCol = Math.floor(col / 3) * 3;
        for (let r = startRow; r < startRow + 3; r++) {
            for (let c = startCol; c < startCol + 3; c++) {
                const boxVal = board[r][c] || originalBoard[r][c];
                if (boxVal) used.add(boxVal);
            }
        }

        let mask = 0;
        for (let k = 1; k <= 9; k++) {
            if (!used.has(k) && (!applyManualRemovals || !manualRemovals[row][col].has(k))) {
                mask |= (1 << (k - 1));
            }
        }
        return mask;
    }

    function generateSudokuString() {
        let s = 'S9B'; // S = Sudoku, 9 = size, B = version 2
        for (let r = 0; r < GRID_SIZE; r++) {
            for (let c = 0; c < GRID_SIZE; c++) {
                let n;
                if (originalBoard[r][c] !== 0) {
                    n = originalBoard[r][c];
                } else if (board[r][c] !== 0) {
                    n = board[r][c] + 9;
                } else {
                    const peerMask = computePeerCandidateMask(r, c, false);
                    const filteredMask = computePeerCandidateMask(r, c, true);
                    let mask = 0;
                    const marks = pencilMarks[r][c];
                    if (hintsLoaded && marks.size > 0) {
                        for (let k = 1; k <= 9; k++) {
                            if (marks.has(k)) {
                                mask |= (1 << (k - 1));
                            }
                        }
                        mask &= peerMask;
                    }
                    if (mask === 0) {
                        // Guard mask === 0 because 0 + 18 = 18 collides with user digit 9
                        mask = filteredMask || peerMask || 511;
                    }
                    n = mask + 18;
                }

                let h = n.toString(36);
                if (h.length < 2) h = '0' + h;
                s += h;
            }
        }
        return s;
    }

    function openInSudokuWiki() {
        if (!isGameActive()) return;
        const sudokuString = generateSudokuString();
        const exportUrl = `https://www.sudokuwiki.org/sudoku.htm?bd=${sudokuString}`;
        window.open(exportUrl, '_blank', 'noopener,noreferrer');
    }

    function clearActiveHint(redraw = true) {
        if (!activeHint && hintPanel.hidden) return;
        activeHint = null;
        activeHintStage = 0;
        hintPanel.hidden = true;
        if (redraw && isGameActive()) {
            drawBoard();
        }
    }

    function shouldOfferShowCandidates(hintData) {
        if (!hintData || !isGameActive()) return false;
        if (hintData.strategy_id === 'missing_candidate') return true;
        if (!hintData.needs_pencil_marks) return false;
        const stages = hintData.stages || [];
        const finalStage = stages[stages.length - 1];
        const hl = finalStage && finalStage.highlights ? finalStage.highlights : {};
        const cellsToCheck = [
            ...(hl.pivot_cells || []),
            ...(hl.pattern_cells || []),
            ...(hl.target_cells || []),
        ];
        if (cellsToCheck.some(([r, c]) => board[r][c] === 0 && pencilMarks[r][c].size === 0)) {
            return true;
        }
        const candEntries = [
            ...(hl.keep_candidates || []),
            ...(hl.eliminate_candidates || []),
        ];
        return candEntries.some(entry => {
            if (!entry || !Array.isArray(entry.cell) || !Array.isArray(entry.digits)) return false;
            const [r, c] = entry.cell;
            return board[r][c] === 0 && entry.digits.some(
                d => !pencilMarks[r][c].has(d) && !manualRemovals[r][c].has(d)
            );
        });
    }

    function renderActiveHint() {
        if (!activeHint || !Array.isArray(activeHint.stages) || activeHint.stages.length === 0) {
            clearActiveHint();
            return;
        }
        const totalStages = activeHint.stages.length;
        activeHintStage = Math.max(0, Math.min(activeHintStage, totalStages - 1));
        const stage = activeHint.stages[activeHintStage];

        hintStrategyNameEl.textContent = activeHint.strategy_name || 'Next Move Hint';
        hintTierBadgeEl.textContent = activeHint.tier || '';
        hintTierBadgeEl.dataset.tier = (activeHint.tier || '').toLowerCase();
        hintTierBadgeEl.hidden = !activeHint.tier;

        const learnUrl = typeof activeHint.learn_url === 'string' && activeHint.learn_url
            ? activeHint.learn_url
            : '';

        if (learnUrl) {
            hintLearnLinkEl.href = learnUrl;
            hintLearnLinkEl.hidden = false;
        } else {
            hintLearnLinkEl.hidden = true;
        }

        hintStageTitleEl.textContent = stage.title || '';
        hintStageTextEl.textContent = stage.text || '';

        hintPrevBtn.disabled = activeHintStage <= 0;
        hintNextBtn.disabled = activeHintStage >= totalStages - 1;
        hintPrevBtn.hidden = totalStages <= 1;
        hintNextBtn.hidden = totalStages <= 1;

        const showLearnBtn = Boolean(learnUrl)
            && activeHintStage === 0
            && activeHint.move_kind !== 'extreme_fallback';
        if (showLearnBtn) {
            hintLearnBtnEl.href = learnUrl;
            hintLearnBtnEl.hidden = false;
        } else {
            hintLearnBtnEl.hidden = true;
        }

        hintShowCandidatesBtn.hidden = !shouldOfferShowCandidates(activeHint);
        hintOpenWikiBtn.hidden = activeHint.move_kind !== 'extreme_fallback';

        hintPanel.hidden = false;
        drawBoard();
    }

    async function requestNextMoveHint() {
        if (!isGameActive() || isSolved || isLoading) return;
        setLoading(true);
        const marksAsArrays = hintsLoaded
            ? pencilMarks.map(row => row.map(s => Array.from(s)))
            : Array.from({ length: GRID_SIZE }, () => Array.from({ length: GRID_SIZE }, () => []));
        const removalsAsArrays = manualRemovals.map(row => row.map(s => Array.from(s)));
        const { signal, cleanup } = createTimeoutSignal(FETCH_TIMEOUT_MS);
        try {
            const response = await fetch('/api/next-hint', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                },
                body: JSON.stringify({
                    board: board,
                    original_board: originalBoard,
                    pencil_marks: marksAsArrays,
                    manual_removals: removalsAsArrays,
                }),
                signal,
            });

            if (!response.ok) {
                const errorData = await response.json().catch(() => ({ detail: response.statusText }));
                throw new Error(errorData.detail || `HTTP error! status: ${response.status}`);
            }

            const data = await response.json();
            if (!data || !Array.isArray(data.stages) || data.stages.length === 0) {
                throw new Error('Invalid strategy hint received from server.');
            }

            activeHint = data;
            activeHintStage = 0;
            renderActiveHint();
            hintPanel.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        } catch (error) {
            console.error('Error requesting next move hint:', error);
            const reason = error && error.name === 'TimeoutError'
                ? 'Request timed out. Please try again.'
                : (error.message || 'Unknown error');
            setStatusMessage(`Failed to get next move hint: ${reason}`, 'error');
        } finally {
            cleanup();
            setLoading(false);
        }
    }

    function drawBoard() {
        if (!isGameActive()) return;

        const selectedRow = selectedCell ? parseInt(selectedCell.dataset.row, 10) : -1;
        const selectedCol = selectedCell ? parseInt(selectedCell.dataset.col, 10) : -1;
        const selectedNum = (selectedRow !== -1 && selectedCol !== -1)
            ? (board[selectedRow][selectedCol] || originalBoard[selectedRow][selectedCol])
            : 0;
        const tabRow = selectedRow !== -1 ? selectedRow : lastCellCoords.r;
        const tabCol = selectedCol !== -1 ? selectedCol : lastCellCoords.c;

        const errorSet = new Set(errorCells.map(([r, c]) => `${r},${c}`));
        const conflictSet = new Set(conflictCells.map(([r, c]) => `${r},${c}`));

        // Active Hint stage highlights (cells & specific pencil-mark digits)
        const stageHighlights = (activeHint && activeHint.stages && activeHint.stages[activeHintStage])
            ? (activeHint.stages[activeHintStage].highlights || {})
            : {};
        const hintPivotSet = new Set((stageHighlights.pivot_cells || []).map(([r, c]) => `${r},${c}`));
        const hintPatternSet = new Set((stageHighlights.pattern_cells || []).map(([r, c]) => `${r},${c}`));
        const hintSecondarySet = new Set((stageHighlights.secondary_cells || []).map(([r, c]) => `${r},${c}`));
        const hintTargetSet = new Set((stageHighlights.target_cells || []).map(([r, c]) => `${r},${c}`));

        const hintKeepMap = new Map();
        (stageHighlights.keep_candidates || []).forEach(entry => {
            hintKeepMap.set(`${entry.cell[0]},${entry.cell[1]}`, new Set(entry.digits));
        });
        const hintElimMap = new Map();
        (stageHighlights.eliminate_candidates || []).forEach(entry => {
            hintElimMap.set(`${entry.cell[0]},${entry.cell[1]}`, new Set(entry.digits));
        });

        for (let r = 0; r < GRID_SIZE; r++) {
            for (let c = 0; c < GRID_SIZE; c++) {
                const cellElement = cellElements[r][c];
                const coordKey = `${r},${c}`;
                const currentVal = board[r][c];
                const originalVal = originalBoard[r][c];
                const currentPencilMarks = pencilMarks[r][c];
                const sortedMarks = currentPencilMarks.size > 0
                    ? Array.from(currentPencilMarks).sort((a, b) => a - b)
                    : [];
                const keepDigitsSet = hintKeepMap.get(coordKey);
                const elimDigitsSet = hintElimMap.get(coordKey);
                const keepSig = keepDigitsSet ? Array.from(keepDigitsSet).sort((a, b) => a - b).join('') : '';
                const elimSig = elimDigitsSet ? Array.from(elimDigitsSet).sort((a, b) => a - b).join('') : '';

                // Compute deterministic content signature (including active hint pill classes)
                let contentKey;
                if (originalVal !== 0) {
                    contentKey = `O${originalVal}`;
                } else if (currentVal !== 0) {
                    contentKey = `U${currentVal}`;
                } else {
                    contentKey = `P${sortedMarks.join('')}|K${keepSig}|E${elimSig}`;
                }

                if (previousContentKey[r][c] !== contentKey) {
                    if (originalVal !== 0) {
                        cellElement.textContent = String(originalVal);
                    } else if (currentVal !== 0) {
                        cellElement.textContent = String(currentVal);
                    } else {
                        cellElement.innerHTML = '';
                        if (sortedMarks.length > 0) {
                            const pencilContainer = document.createElement('div');
                            pencilContainer.classList.add('pencil-grid');
                            for (let i = 1; i <= GRID_SIZE; i++) {
                                const mark = document.createElement('div');
                                mark.classList.add('pencil-mark');
                                if (currentPencilMarks.has(i)) {
                                    mark.textContent = String(i);
                                    if (elimDigitsSet && elimDigitsSet.has(i)) {
                                        mark.classList.add('hint-eliminate');
                                    } else if (keepDigitsSet && keepDigitsSet.has(i)) {
                                        mark.classList.add('hint-keep');
                                    }
                                }
                                pencilContainer.appendChild(mark);
                            }
                            cellElement.appendChild(pencilContainer);
                        }
                    }
                    previousContentKey[r][c] = contentKey;
                }

                const hasError = errorSet.has(coordKey);
                const hasConflict = conflictSet.has(coordKey);
                const isSelected = r === selectedRow && c === selectedCol;

                // Compute full class set in a single pass
                const newClasses = new Set(['cell']);
                if (hasError) newClasses.add('error');
                if (hasConflict) newClasses.add('conflict');
                if (originalVal !== 0) {
                    newClasses.add('original');
                } else if (currentVal !== 0) {
                    newClasses.add('user-entered');
                }

                const cellVal = currentVal || originalVal;
                if (selectedNum !== 0 && cellVal === selectedNum) {
                    newClasses.add('highlighted');
                }

                if (hintSecondarySet.has(coordKey)) newClasses.add('hint-secondary');
                if (hintPatternSet.has(coordKey)) newClasses.add('hint-pattern');
                if (hintPivotSet.has(coordKey)) newClasses.add('hint-pivot');
                if (hintTargetSet.has(coordKey)) newClasses.add('hint-target');

                if (isSelected) {
                    newClasses.add('selected');
                } else if (selectedRow !== -1 && selectedCol !== -1) {
                    const isSameRow = r === selectedRow;
                    const isSameCol = c === selectedCol;
                    const isSameBox = Math.floor(r / 3) === Math.floor(selectedRow / 3) &&
                                      Math.floor(c / 3) === Math.floor(selectedCol / 3);
                    if (isSameRow || isSameCol || isSameBox) {
                        newClasses.add('cross-highlighted');
                    }
                }

                const currentClasses = new Set(cellElement.classList);
                if (currentClasses.size !== newClasses.size || ![...currentClasses].every(cls => newClasses.has(cls))) {
                    cellElement.className = Array.from(newClasses).join(' ');
                }

                // Roving tabindex & live ARIA state
                const expectedTabIndex = (r === tabRow && c === tabCol) ? '0' : '-1';
                if (cellElement.getAttribute('tabindex') !== expectedTabIndex) {
                    cellElement.setAttribute('tabindex', expectedTabIndex);
                }
                cellElement.setAttribute('aria-selected', String(isSelected));
                if (originalVal !== 0) {
                    cellElement.setAttribute('aria-readonly', 'true');
                } else {
                    cellElement.removeAttribute('aria-readonly');
                }
                if (hasConflict || hasError) {
                    cellElement.setAttribute('aria-invalid', 'true');
                } else {
                    cellElement.removeAttribute('aria-invalid');
                }

                let ariaLabel = `Row ${ROW_LABELS[r]} Column ${c + 1}`;
                if (originalVal !== 0) {
                    ariaLabel += `, given ${originalVal}`;
                } else if (currentVal !== 0) {
                    ariaLabel += `, entered ${currentVal}`;
                } else if (sortedMarks.length > 0) {
                    ariaLabel += `, candidates ${sortedMarks.join(', ')}`;
                } else {
                    ariaLabel += ', empty';
                }
                if (hasConflict) ariaLabel += ', conflict';
                if (hasError) ariaLabel += ', incorrect';

                if (previousAriaLabel[r][c] !== ariaLabel) {
                    cellElement.setAttribute('aria-label', ariaLabel);
                    previousAriaLabel[r][c] = ariaLabel;
                }
            }
        }

        // Highlight active coordinate labels
        rowLabelElements.forEach(lbl => {
            lbl.classList.toggle('active-coord', parseInt(lbl.dataset.row, 10) === selectedRow);
        });
        colLabelElements.forEach(lbl => {
            lbl.classList.toggle('active-coord', parseInt(lbl.dataset.col, 10) === selectedCol);
        });
    }

    function selectCell(cell, shouldFocus = false) {
        if (!isGameActive() || isLoading) return;
        selectedCell = cell;
        if (cell) {
            lastCellCoords = {
                r: parseInt(cell.dataset.row, 10),
                c: parseInt(cell.dataset.col, 10),
            };
        }
        drawBoard();
        if (shouldFocus && cell && document.activeElement !== cell) {
            cell.focus({ preventScroll: true });
        }
    }

    function setPencilMode(enabled, silent = false) {
        pencilMode = Boolean(enabled);
        pencilIcon.classList.toggle('active-icon', pencilMode);
        penIcon.classList.toggle('active-icon', !pencilMode);
        pencilIcon.setAttribute('aria-pressed', String(pencilMode));
        penIcon.setAttribute('aria-pressed', String(!pencilMode));
        if (!silent) {
            setStatusMessage(pencilMode ? 'Pencil mode' : 'Pen mode', 'info');
        }
    }

    async function newGame(difficulty) {
        if (isLoading) return;
        clearDifficultyError();
        closeModal(difficultyModal);
        pauseTimer();
        setLoading(true);
        setStatusMessage(`Generating ${difficulty} puzzle...`, 'info');

        let reopenDifficultyModal = false;
        const { signal, cleanup } = createTimeoutSignal(FETCH_TIMEOUT_MS);
        try {
            const response = await fetch(`/api/new-game?difficulty=${encodeURIComponent(difficulty)}`, { signal });
            if (!response.ok) {
                const errorData = await response.json().catch(() => ({ detail: response.statusText }));
                throw new Error(errorData.detail || `HTTP error! status: ${response.status}`);
            }
            const data = await response.json();

            currentDifficulty = difficulty;
            board = data.board;
            originalBoard = data.original_board;
            solution = data.solution;
            selectedCell = null;
            lastCellCoords = { r: 0, c: 0 };
            errorCells = [];
            conflictCells = [];
            isSolved = false;
            hintsLoaded = false;
            initPencilMarks();
            initManualRemovals();
            resetHistory();
            clearActiveHint(false);
            setPencilMode(false, true);

            drawBoard();
            saveState();
            startTimer(0);
            setStatusMessage('New game started.', 'info');
        } catch (error) {
            console.error('Error starting new game:', error);
            const reason = error && error.name === 'TimeoutError'
                ? 'Request timed out. Please try again.'
                : (error.message || 'Unknown error');
            const message = `Failed to start new game: ${reason}`;
            if (!isGameActive()) {
                showDifficultyError(message);
                setStatusMessage('');
                reopenDifficultyModal = true;
            } else {
                setStatusMessage(message, 'error');
            }
        } finally {
            cleanup();
            setLoading(false);
            if (reopenDifficultyModal) {
                openModal(difficultyModal);
            }
        }
    }

    function hasBoardProgress() {
        if (!isGameActive()) return false;
        if (historyPointer > 0) return true;
        for (let r = 0; r < GRID_SIZE; r++) {
            for (let c = 0; c < GRID_SIZE; c++) {
                if (board[r][c] !== originalBoard[r][c] || pencilMarks[r][c].size > 0) {
                    return true;
                }
            }
        }
        return false;
    }

    function restartGame() {
        if (!isGameActive() || isLoading) return;
        if (!isSolved && hasBoardProgress()) {
            if (!window.confirm('Restart the current puzzle? Your current progress will be cleared.')) {
                return;
            }
        }
        board = originalBoard.map(row => [...row]);
        initPencilMarks();
        initManualRemovals();
        resetHistory();
        selectedCell = null;
        lastCellCoords = { r: 0, c: 0 };
        errorCells = [];
        conflictCells = [];
        isSolved = false;
        hintsLoaded = false;
        clearActiveHint(false);
        setPencilMode(false, true);
        drawBoard();
        saveState();
        startTimer(0);
        setStatusMessage('Game restarted.', 'info');
    }

    function isTargetedByActiveHintElimination(r, c, digit) {
        const elims = activeHint && activeHint.expected_completion && activeHint.expected_completion.eliminations;
        if (!Array.isArray(elims)) return false;
        return elims.some(e => e.cell[0] === r && e.cell[1] === c && Array.isArray(e.digits) && e.digits.includes(digit));
    }

    function togglePencilMark(r, c, value) {
        if (pencilMarks[r][c].has(value)) {
            pencilMarks[r][c].delete(value);
            if (hintsLoaded || isTargetedByActiveHintElimination(r, c, value)) {
                manualRemovals[r][c].add(value);
            }
        } else {
            pencilMarks[r][c].add(value);
            manualRemovals[r][c].delete(value);
        }
    }

    async function getHints({ preserveActiveHint = false } = {}) {
        if (!isGameActive() || isSolved || isLoading) return;
        const restoreCells = (
            !preserveActiveHint &&
            activeHint &&
            activeHint.strategy_id === 'missing_candidate' &&
            activeHint.expected_completion &&
            Array.isArray(activeHint.expected_completion.clear_cells)
        )
            ? activeHint.expected_completion.clear_cells.map(([cr, cc]) => [cr, cc])
            : [];
        const restoreCellSet = new Set(restoreCells.map(([cr, cc]) => `${cr},${cc}`));
        if (!preserveActiveHint && restoreCells.length === 0) {
            clearActiveHint(false);
        }
        setLoading(true);
        const removalsAsArrays = manualRemovals.map((row, r) =>
            row.map((s, c) => (restoreCellSet.has(`${r},${c}`) ? [] : Array.from(s)))
        );
        const { signal, cleanup } = createTimeoutSignal(FETCH_TIMEOUT_MS);
        try {
            const response = await fetch('/api/get-hints', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                },
                body: JSON.stringify({ board: board, manual_removals: removalsAsArrays }),
                signal,
            });

            if (!response.ok) {
                const errorData = await response.json().catch(() => ({ detail: response.statusText }));
                throw new Error(errorData.detail || `HTTP error! status: ${response.status}`);
            }

            const data = await response.json();
            if (!data || !data.hints || !Array.isArray(data.hints)) {
                throw new Error('Invalid hints data received from server.');
            }

            restoreCells.forEach(([cr, cc]) => manualRemovals[cr][cc].clear());

            let hasDeadEndCell = false;
            for (let r = 0; r < GRID_SIZE; r++) {
                if (!Array.isArray(data.hints[r])) {
                    console.error(`hints[${r}] is not an array:`, data.hints[r]);
                    continue;
                }
                for (let c = 0; c < GRID_SIZE; c++) {
                    if (board[r][c] === 0) {
                        if (!Array.isArray(data.hints[r][c])) {
                            console.error(`hints[${r}][${c}] is not an array:`, data.hints[r][c]);
                            continue;
                        }
                        pencilMarks[r][c] = new Set(data.hints[r][c]);
                        if (pencilMarks[r][c].size === 0) {
                            hasDeadEndCell = true;
                        }
                    }
                }
            }

            hintsLoaded = true;
            if (!preserveActiveHint) {
                clearActiveHint(false);
            }
            if (preserveActiveHint && activeHint) {
                renderActiveHint();
            } else {
                drawBoard();
            }
            saveState({ isHintOnly: true });
            if (hasDeadEndCell || conflictCells.length > 0) {
                setStatusMessage('Pencil marks loaded (some cells have no valid candidates — check your entries).', 'info');
            } else {
                setStatusMessage('Pencil marks loaded.', 'info');
            }
        } catch (error) {
            console.error('Error getting hints:', error);
            const reason = error && error.name === 'TimeoutError'
                ? 'Request timed out. Please try again.'
                : (error.message || 'Unknown error');
            setStatusMessage(`Failed to load pencil marks: ${reason}`, 'error');
        } finally {
            cleanup();
            setLoading(false);
        }
    }

    function checkSolution(isAutoCheck = false) {
        if (!isGameActive() || isSolved) return;
        let isCorrect = true;
        for (let r = 0; r < GRID_SIZE; r++) {
            for (let c = 0; c < GRID_SIZE; c++) {
                if (board[r][c] !== solution[r][c]) {
                    isCorrect = false;
                    break;
                }
            }
            if (!isCorrect) break;
        }

        if (isCorrect) {
            isSolved = true;
            pauseTimer();
            clearActiveHint(false);
            errorCells = [];
            conflictCells = [];
            safeStorageRemove(SAVED_GAME_KEY);
            drawBoard();
            updateControlsDisabledState();
            const label = currentDifficulty.charAt(0).toUpperCase() + currentDifficulty.slice(1);
            solvedSummaryElement.textContent = `You solved the ${label} puzzle in ${timerDisplay.textContent}!`;
            setStatusMessage('Congratulations! You solved it!', 'success');
            openModal(solvedModal);
        } else if (isAutoCheck && !errorCheckMode) {
            setStatusMessage('Board is complete, but not solved yet. Review your entries or press Check.', 'info');
        } else {
            updateErrors();
            drawBoard();
            if (errorCells.length > 0) {
                setStatusMessage(
                    `Found ${errorCells.length} mistake${errorCells.length === 1 ? '' : 's'}. Incorrect cells are highlighted.`,
                    'error'
                );
            } else {
                setStatusMessage('No mistakes so far! Keep going.', 'info');
            }
        }
    }

    function handleKeyPress(e) {
        if (!selectedCell || !isGameActive() || isSolved) return;
        if (e.key >= '1' && e.key <= '9') {
            handleCellInput(parseInt(e.key, 10));
        } else if (e.key === 'Backspace' || e.key === 'Delete' || e.key === '0') {
            handleCellInput(0, true);
        }
    }

    function isBoardComplete() {
        for (let r = 0; r < GRID_SIZE; r++) {
            for (let c = 0; c < GRID_SIZE; c++) {
                if (originalBoard[r][c] === 0 && board[r][c] === 0) {
                    return false;
                }
            }
        }
        return true;
    }

    function hasCellPeerConflict(row, col) {
        const val = board[row][col] || originalBoard[row][col];
        if (!val) return false;
        for (let i = 0; i < GRID_SIZE; i++) {
            if (i !== col && (board[row][i] || originalBoard[row][i]) === val) return true;
            if (i !== row && (board[i][col] || originalBoard[i][col]) === val) return true;
        }
        const startRow = Math.floor(row / 3) * 3;
        const startCol = Math.floor(col / 3) * 3;
        for (let rr = startRow; rr < startRow + 3; rr++) {
            for (let cc = startCol; cc < startCol + 3; cc++) {
                if ((rr !== row || cc !== col) && (board[rr][cc] || originalBoard[rr][cc]) === val) {
                    return true;
                }
            }
        }
        return false;
    }

    function restorePeerPencilMarks(row, col, prevVal) {
        const bit = 1 << (prevVal - 1);
        const maybeRestore = (pr, pc) => {
            if (pr === row && pc === col) return;
            if (board[pr][pc] !== 0 || originalBoard[pr][pc] !== 0) return;
            if (manualRemovals[pr][pc].has(prevVal)) return;
            if ((computePeerCandidateMask(pr, pc, false) & bit) !== 0) {
                pencilMarks[pr][pc].add(prevVal);
            }
        };
        for (let i = 0; i < GRID_SIZE; i++) {
            maybeRestore(row, i);
            maybeRestore(i, col);
        }
        const startRow = Math.floor(row / 3) * 3;
        const startCol = Math.floor(col / 3) * 3;
        for (let pr = startRow; pr < startRow + 3; pr++) {
            for (let pc = startCol; pc < startCol + 3; pc++) {
                maybeRestore(pr, pc);
            }
        }
    }

    function handleCellInput(value, isBackspace = false) {
        if (!selectedCell || !isGameActive() || isSolved || isLoading) return;
        const r = parseInt(selectedCell.dataset.row, 10);
        const c = parseInt(selectedCell.dataset.col, 10);
        if (originalBoard[r][c] !== 0) return;

        // Do not silently erase a committed Pen digit when entering a pencil mark
        if (!isBackspace && pencilMode && board[r][c] !== 0) {
            return;
        }

        const prevBoardVal = board[r][c];
        // Ignore no-op inputs so error highlights and status messages aren't cleared unnecessarily
        if (
            (isBackspace && prevBoardVal === 0 && pencilMarks[r][c].size === 0 && manualRemovals[r][c].size === 0) ||
            (!isBackspace && !pencilMode && prevBoardVal === value)
        ) {
            return;
        }
        if (errorCells.length > 0 || statusElement.classList.contains('error')) {
            setStatusMessage('');
        }
        errorCells = [];

        if (isBackspace) {
            board[r][c] = 0;
            pencilMarks[r][c].clear();
            manualRemovals[r][c].clear();
        } else if (pencilMode) {
            togglePencilMark(r, c, value);
        } else {
            board[r][c] = value;
            pencilMarks[r][c].clear();
            manualRemovals[r][c].clear();
        }

        if (autoUpdatePencilEntries && board[r][c] !== 0) {
            updatePencilMarks(r, c, board[r][c]);
        }
        if (prevBoardVal !== 0 && prevBoardVal !== board[r][c] && hintsLoaded && autoUpdatePencilEntries) {
            restorePeerPencilMarks(r, c, prevBoardVal);
            if (board[r][c] === 0) {
                const mask = computePeerCandidateMask(r, c, false);
                for (let d = 1; d <= 9; d++) {
                    if ((mask & (1 << (d - 1))) !== 0) {
                        pencilMarks[r][c].add(d);
                    }
                }
            }
        }

        updateConflicts();

        // Check whether the user completed or moved past the active hint
        if (activeHint) {
            const comp = activeHint.expected_completion || {};
            const placements = comp.placements || [];
            const eliminations = comp.eliminations || [];
            const clearCells = comp.clear_cells || [];

            if (placements.length > 0 && placements.every(p => board[p.cell[0]][p.cell[1]] === p.digit)) {
                clearActiveHint(false);
                setStatusMessage('Nice! Hint move applied.', 'success');
            } else if (
                eliminations.length > 0 &&
                eliminations.every(e => {
                    const [er, ec] = e.cell;
                    const placedVal = board[er][ec];
                    if (placedVal !== 0) {
                        return !e.digits.includes(placedVal) &&
                            (!solution[er] || !solution[er][ec] || placedVal === solution[er][ec]);
                    }
                    return e.digits.every(
                        d => manualRemovals[er][ec].has(d) ||
                            (hintsLoaded && pencilMarks[er][ec].size > 0 && !pencilMarks[er][ec].has(d))
                    );
                })
            ) {
                clearActiveHint(false);
                setStatusMessage('Nice! Candidate elimination complete.', 'success');
            } else {
                let issueCleared = false;
                if (clearCells.length > 0) {
                    if (activeHint.strategy_id === 'missing_candidate') {
                        issueCleared = clearCells.every(([cr, cc]) => {
                            const sol = solution[cr] && solution[cr][cc];
                            return (sol && board[cr][cc] === sol) ||
                                (isBackspace && r === cr && c === cc) ||
                                (sol && !manualRemovals[cr][cc].has(sol) && (!hintsLoaded || pencilMarks[cr][cc].has(sol)));
                        });
                    } else if (activeHint.strategy_id === 'rule_conflict') {
                        const stage2 = activeHint.stages && activeHint.stages[1];
                        const dupCells = (stage2 && stage2.highlights && stage2.highlights.pattern_cells) || clearCells;
                        issueCleared = dupCells.length > 0 && !dupCells.some(([dr, dc]) => hasCellPeerConflict(dr, dc));
                    } else {
                        issueCleared = clearCells.every(
                            ([cr, cc]) => board[cr][cc] === 0 || (solution[cr] && board[cr][cc] === solution[cr][cc])
                        );
                    }
                }
                const isPartialConflictClear =
                    activeHint.strategy_id === 'rule_conflict' &&
                    board[r][c] === 0 &&
                    clearCells.some(([cr, cc]) => cr === r && cc === c);
                if (issueCleared) {
                    clearActiveHint(false);
                    setStatusMessage('Board issue cleared.', 'info');
                } else if (board[r][c] !== prevBoardVal && !isPartialConflictClear) {
                    clearActiveHint(false);
                }
            }

            if (activeHint) {
                hintShowCandidatesBtn.hidden = !shouldOfferShowCandidates(activeHint);
            }
        }

        drawBoard();
        saveState();

        if (isBoardComplete()) {
            checkSolution(true);
        }
    }

    function updatePencilMarks(row, col, value) {
        for (let i = 0; i < GRID_SIZE; i++) {
            pencilMarks[row][i].delete(value);
            pencilMarks[i][col].delete(value);
        }
        const startRow = Math.floor(row / 3) * 3;
        const startCol = Math.floor(col / 3) * 3;
        for (let r = startRow; r < startRow + 3; r++) {
            for (let c = startCol; c < startCol + 3; c++) {
                pencilMarks[r][c].delete(value);
            }
        }
    }

    function showHelp() {
        openModal(helpModal);
    }

    function hideHelp() {
        closeModal(helpModal);
    }

    function applyState(state) {
        clearActiveHint(false);
        board = state.board.map(row => [...row]);
        pencilMarks = state.pencilMarks.map(row => row.map(set => new Set(set)));
        manualRemovals = state.manualRemovals.map(row => row.map(set => new Set(set)));
        hintsLoaded = Boolean(state.hintsLoaded);
        if (errorCells.length > 0 || statusElement.classList.contains('error')) {
            setStatusMessage('');
        }
        errorCells = [];
        updateConflicts();
        drawBoard();
        persistActiveGame();
    }

    function undo() {
        if (isSolved || isLoading) return;
        if (historyPointer > 0) {
            historyPointer--;
            applyState(history[historyPointer]);
            updateControlsDisabledState();
        }
    }

    function redo() {
        if (isSolved || isLoading) return;
        if (historyPointer < history.length - 1) {
            historyPointer++;
            applyState(history[historyPointer]);
            updateControlsDisabledState();
        }
    }

    function setLandscapeHandedness(hand, persist = true) {
        const normalized = hand === 'left' ? 'left' : 'right';
        landscapeHandedness = normalized;
        const isLeft = normalized === 'left';
        document.body.classList.toggle('left-handed', isLeft);
        if (lhModeBtn && rhModeBtn) {
            lhModeBtn.classList.toggle('active-segment', isLeft);
            rhModeBtn.classList.toggle('active-segment', !isLeft);
            lhModeBtn.setAttribute('aria-pressed', String(isLeft));
            rhModeBtn.setAttribute('aria-pressed', String(!isLeft));
        }
        if (persist) {
            safeStorageSet('landscapeHandedness', normalized);
        }
    }

    // Sync theme icon with inline no-FOUC body class and restore settings
    syncThemeToggleUI();

    const savedErrorCheckMode = safeStorageGet('errorCheckMode');
    if (savedErrorCheckMode !== null) {
        errorCheckMode = savedErrorCheckMode === 'true';
    }
    errorCheckModeToggle.checked = errorCheckMode;

    const savedAutoUpdatePencil = safeStorageGet('autoUpdatePencilEntries');
    if (savedAutoUpdatePencil !== null) {
        autoUpdatePencilEntries = savedAutoUpdatePencil === 'true';
    }
    autoUpdatePencilToggle.checked = autoUpdatePencilEntries;

    const savedHandedness = safeStorageGet('landscapeHandedness');
    setLandscapeHandedness(savedHandedness === 'left' ? 'left' : 'right', false);

    // Event Listeners
    themeToggle.addEventListener('click', toggleTheme);

    for (let r = 0; r < GRID_SIZE; r++) {
        for (let c = 0; c < GRID_SIZE; c++) {
            const cell = cellElements[r][c];
            cell.addEventListener('click', () => selectCell(cell, true));
            cell.addEventListener('focus', () => {
                if (isGameActive() && !isLoading && selectedCell !== cell) {
                    selectCell(cell, false);
                }
            });
        }
    }

    document.addEventListener('visibilitychange', () => {
        if (document.hidden) {
            pauseTimer();
            persistActiveGame();
        } else {
            resumeTimer();
        }
    });

    window.addEventListener('pagehide', persistActiveGame);

    document.addEventListener('keydown', (e) => {
        // Escape works even while loading (for closing non-blocking modals) and deselects cells when no modal is open
        if (e.key === 'Escape') {
            const openModalEl = getOpenModal();
            if (openModalEl) {
                if (openModalEl === difficultyModal) {
                    if (!isLoading && isGameActive()) {
                        closeModal(difficultyModal);
                    }
                } else {
                    closeModal(openModalEl);
                }
                return;
            }
            if (!isLoading && activeHint) {
                clearActiveHint();
                return;
            }
            if (!isLoading && selectedCell) {
                const prevCell = selectedCell;
                selectedCell = null;
                if (document.activeElement === prevCell) {
                    prevCell.blur();
                }
                drawBoard();
            }
            return;
        }

        // Trap Tab / Shift+Tab inside the active modal dialog
        const activeModal = getOpenModal();
        if (activeModal) {
            if (e.key === 'Tab') {
                const focusables = getModalFocusableElements(activeModal);
                if (focusables.length === 0) {
                    e.preventDefault();
                    return;
                }
                const first = focusables[0];
                const last = focusables[focusables.length - 1];
                if (e.shiftKey && (document.activeElement === first || !activeModal.contains(document.activeElement))) {
                    e.preventDefault();
                    last.focus();
                } else if (!e.shiftKey && (document.activeElement === last || !activeModal.contains(document.activeElement))) {
                    e.preventDefault();
                    first.focus();
                }
            }
            return;
        }

        if (isLoading) return;
        if (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA' || e.target.isContentEditable) {
            return;
        }

        // Handle Ctrl/Cmd+Z and Ctrl/Cmd+Y without hijacking browser shortcuts like Ctrl+R
        if (e.ctrlKey || e.metaKey || e.altKey) {
            if ((e.ctrlKey || e.metaKey) && !e.altKey) {
                const key = e.key.toLowerCase();
                if (key === 'z') {
                    e.preventDefault();
                    if (e.shiftKey) {
                        redo();
                    } else {
                        undo();
                    }
                } else if (key === 'y') {
                    e.preventDefault();
                    redo();
                }
            }
            return;
        }

        // Arrow Key Grid Navigation
        if (isGameActive()) {
            let r = selectedCell ? parseInt(selectedCell.dataset.row, 10) : lastCellCoords.r;
            let c = selectedCell ? parseInt(selectedCell.dataset.col, 10) : lastCellCoords.c;
            let moved = false;

            switch (e.key) {
                case 'ArrowUp':
                    r = selectedCell ? Math.max(0, r - 1) : lastCellCoords.r;
                    moved = true;
                    break;
                case 'ArrowDown':
                    r = selectedCell ? Math.min(GRID_SIZE - 1, r + 1) : lastCellCoords.r;
                    moved = true;
                    break;
                case 'ArrowLeft':
                    c = selectedCell ? Math.max(0, c - 1) : lastCellCoords.c;
                    moved = true;
                    break;
                case 'ArrowRight':
                    c = selectedCell ? Math.min(GRID_SIZE - 1, c + 1) : lastCellCoords.c;
                    moved = true;
                    break;
            }

            if (moved) {
                e.preventDefault();
                selectCell(cellElements[r][c], true);
                return;
            }
        }

        switch (e.key.toLowerCase()) {
            case 'n':
                clearDifficultyError();
                openModal(difficultyModal);
                break;
            case 'r':
                restartGame();
                break;
            case 'p':
                if (isGameActive() && !isSolved) setPencilMode(!pencilMode);
                break;
            case 'm':
                requestNextMoveHint();
                break;
            case 'h':
                getHints();
                break;
            case 'c':
                checkSolution(false);
                break;
            case 'i':
                showHelp();
                break;
            case 'y':
                redo();
                break;
            case 'z':
                if (e.shiftKey) {
                    redo();
                } else {
                    undo();
                }
                break;
            default:
                handleKeyPress(e);
                break;
        }
    });

    paletteNumberButtons.forEach(button => {
        button.addEventListener('click', (e) => {
            e.preventDefault();
            if (!selectedCell || isLoading || isSolved) return;
            const numEntered = parseInt(button.textContent, 10);
            handleCellInput(numEntered);
        });
    });

    pencilIcon.addEventListener('click', (e) => {
        e.preventDefault();
        if (isLoading || isSolved || !isGameActive()) return;
        setPencilMode(true);
    });

    penIcon.addEventListener('click', (e) => {
        e.preventDefault();
        if (isLoading || isSolved || !isGameActive()) return;
        setPencilMode(false);
    });

    backspaceIcon.addEventListener('click', (e) => {
        e.preventDefault();
        if (!selectedCell || isLoading || isSolved) return;
        handleCellInput(0, true);
    });

    newGameBtn.addEventListener('click', () => {
        if (isLoading) return;
        clearDifficultyError();
        openModal(difficultyModal);
    });

    saveGameBtn.addEventListener('click', (e) => {
        e.preventDefault();
        openInSudokuWiki();
    });

    easyDifficultyBtn.addEventListener('click', () => { if (!isLoading) newGame('easy'); });
    mediumDifficultyBtn.addEventListener('click', () => { if (!isLoading) newGame('medium'); });
    hardDifficultyBtn.addEventListener('click', () => { if (!isLoading) newGame('hard'); });
    if (diabolicalDifficultyBtn) {
        diabolicalDifficultyBtn.addEventListener('click', () => { if (!isLoading) newGame('diabolical'); });
    }
    if (extremeDifficultyBtn) {
        extremeDifficultyBtn.addEventListener('click', () => { if (!isLoading) newGame('extreme'); });
    }

    difficultyModalCloseBtn.addEventListener('click', () => {
        if (isGameActive() && !isLoading) {
            closeModal(difficultyModal);
        }
    });

    restartBtn.addEventListener('click', () => { if (!isLoading) restartGame(); });
    hintBtn.addEventListener('click', () => { if (!isLoading) getHints(); });
    nextHintBtn.addEventListener('click', () => { if (!isLoading) requestNextMoveHint(); });
    hintCloseBtn.addEventListener('click', () => clearActiveHint());
    hintPrevBtn.addEventListener('click', () => {
        if (activeHint && activeHintStage > 0) {
            activeHintStage--;
            renderActiveHint();
        }
    });
    hintNextBtn.addEventListener('click', () => {
        if (activeHint && activeHintStage < activeHint.stages.length - 1) {
            activeHintStage++;
            renderActiveHint();
        }
    });
    hintShowCandidatesBtn.addEventListener('click', () => {
        if (!isLoading) {
            getHints({ preserveActiveHint: !(activeHint && activeHint.strategy_id === 'missing_candidate') });
        }
    });
    hintOpenWikiBtn.addEventListener('click', () => openInSudokuWiki());
    checkSolutionBtn.addEventListener('click', () => { if (!isLoading) checkSolution(false); });
    helpBtn.addEventListener('click', () => { if (!isLoading) showHelp(); });
    helpModalCloseBtn.addEventListener('click', hideHelp);

    solvedModalCloseBtn.addEventListener('click', () => {
        closeModal(solvedModal);
    });

    window.addEventListener('click', (event) => {
        if (event.target === helpModal) {
            hideHelp();
        }
        if (event.target === solvedModal) {
            closeModal(solvedModal);
        }
        if (event.target === settingsModal) {
            closeModal(settingsModal);
        }
        if (event.target === difficultyModal && isGameActive() && !isLoading) {
            closeModal(difficultyModal);
        }
    });

    newGameSolvedBtn.addEventListener('click', () => {
        closeModal(solvedModal);
        if (!isLoading) {
            clearDifficultyError();
            openModal(difficultyModal);
        }
    });

    settingsBtn.addEventListener('click', () => {
        if (!isLoading) openModal(settingsModal);
    });

    settingsModalCloseBtn.addEventListener('click', () => {
        closeModal(settingsModal);
    });

    errorCheckModeToggle.addEventListener('change', () => {
        errorCheckMode = errorCheckModeToggle.checked;
        safeStorageSet('errorCheckMode', String(errorCheckMode));
        updateConflicts();
        if (isGameActive()) {
            drawBoard();
        }
    });

    autoUpdatePencilToggle.addEventListener('change', () => {
        autoUpdatePencilEntries = autoUpdatePencilToggle.checked;
        safeStorageSet('autoUpdatePencilEntries', String(autoUpdatePencilEntries));
    });

    if (lhModeBtn) {
        lhModeBtn.addEventListener('click', () => setLandscapeHandedness('left'));
    }

    if (rhModeBtn) {
        rhModeBtn.addEventListener('click', () => setLandscapeHandedness('right'));
    }

    if (undoButton) {
        undoButton.addEventListener('click', undo);
    }

    if (redoButton) {
        redoButton.addEventListener('click', redo);
    }

    // Initial state: resume unfinished game from localStorage if present, else open Difficulty modal
    setPencilMode(false, true);
    const restored = restoreSavedGame();
    if (!restored) {
        updateControlsDisabledState();
        openModal(difficultyModal);
    }
    setLoading(false);
});
