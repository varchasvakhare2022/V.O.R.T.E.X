const { app, BrowserWindow, globalShortcut, Menu, Tray, ipcMain, nativeImage, screen, session, shell } = require("electron");
const { execFileSync, spawn } = require("node:child_process");
const fs = require("node:fs");
const http = require("node:http");
const path = require("node:path");

const isDev = Boolean(process.env.VITE_DEV_SERVER_URL);
const API_ORIGIN = "http://127.0.0.1:8000";
const OLLAMA_ORIGIN = "http://127.0.0.1:11434";
const REQUIRED_API_VERSION = 12;

let mainWindow = null;
let orbWindow = null;
let tray = null;
let backendProcess = null;
let backendStartedByElectron = false;
let ollamaProcess = null;
let ollamaStartedByElectron = false;
let isQuitting = false;
let isLocked = true;
let orbEnabled = true;
let orbPinnedAlways = false;
let latestSecurityStatus = null;
let latestOrbState = {
  coreState: "standby",
  coreForm: "sphere",
  coreGlyph: null,
  audioLevel: 0,
  isSpeaking: false,
  alwaysOnMic: true,
  sentinelLabel: "Always listening",
  companionLook: "jarvis",
  screenAnnotations: [],
  toast: null,
  activity: null,
  streamingText: null,
  latestReplyText: null,
  latestReplyId: null,
};
let orbIgnoreMouse = true;
let activeTeachPick = null;
let pollTimer = null;
let blurRefocusTimer = null;
const coverWindows = new Map();

const gotSingleInstanceLock = app.requestSingleInstanceLock();
if (!gotSingleInstanceLock) {
  app.quit();
}

function getRepoRoot() {
  return path.resolve(__dirname, "..", "..");
}

function getBackendPythonPath() {
  const repoRoot = getRepoRoot();
  if (process.platform === "win32") {
    const venvPy = path.join(repoRoot, "backend", ".venv", "Scripts", "python.exe");
    if (fs.existsSync(venvPy)) {
      return venvPy;
    }
    return "python";
  }
  const unixVenvPy = path.join(repoRoot, "backend", ".venv", "bin", "python");
  if (fs.existsSync(unixVenvPy)) {
    return unixVenvPy;
  }
  return "python3";
}

function httpGetJson(url, timeoutMs = 1500) {
  return new Promise((resolve, reject) => {
    const req = http.get(url, { timeout: timeoutMs }, (res) => {
      let body = "";
      res.on("data", (chunk) => {
        body += chunk;
      });
      res.on("end", () => {
        if (res.statusCode && res.statusCode >= 200 && res.statusCode < 300) {
          try {
            resolve(JSON.parse(body));
          } catch (err) {
            reject(err);
          }
        } else {
          reject(new Error(`HTTP ${res.statusCode || 0}`));
        }
      });
    });
    req.on("error", reject);
    req.on("timeout", () => {
      req.destroy(new Error("Request timed out"));
    });
  });
}

async function ensureBackendRunning() {
  try {
    const health = await httpGetJson(`${API_ORIGIN}/api/health/`, 1200);
    if (health && health.api_version === REQUIRED_API_VERSION) {
      return true;
    }
    // Stale backend version listening on 8000; replace it cleanly on Windows.
    if (process.platform === "win32") {
      try {
        execFileSync(
          "powershell.exe",
          [
            "-NoProfile",
            "-Command",
            "Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }",
          ],
          { windowsHide: true, timeout: 4000 },
        );
        await new Promise((resolve) => setTimeout(resolve, 500));
      } catch {
        // Ignore if unable to kill external process
      }
    }
  } catch {
    // Backend not running yet; start it locally without a visible console window.
  }

  const repoRoot = getRepoRoot();
  const backendDir = path.join(repoRoot, "backend");
  const managePy = path.join(backendDir, "manage.py");
  if (!fs.existsSync(managePy)) {
    return false;
  }

  if (!backendProcess || backendProcess.killed) {
    const pythonExe = getBackendPythonPath();
    backendProcess = spawn(
      pythonExe,
      ["manage.py", "runserver", "127.0.0.1:8000", "--noreload"],
      {
        cwd: backendDir,
        windowsHide: true,
        stdio: "ignore",
      },
    );
    backendStartedByElectron = true;
    backendProcess.on("exit", () => {
      backendProcess = null;
    });
  }

  const deadline = Date.now() + 20000;
  while (Date.now() < deadline) {
    try {
      await httpGetJson(`${API_ORIGIN}/api/health/`, 1200);
      return true;
    } catch {
      await new Promise((resolve) => setTimeout(resolve, 400));
    }
  }
  return false;
}

function stopOwnedBackend() {
  if (!backendStartedByElectron || !backendProcess) {
    return;
  }
  try {
    if (process.platform === "win32" && backendProcess.pid) {
      spawn("taskkill", ["/PID", String(backendProcess.pid), "/T", "/F"], {
        windowsHide: true,
        stdio: "ignore",
      });
    } else {
      backendProcess.kill("SIGTERM");
    }
  } catch {
    // Ignore teardown failures
  }
  backendProcess = null;
}

function getOllamaPath() {
  if (process.platform === "win32") {
    const localCandidate = path.join(
      process.env.LOCALAPPDATA || "",
      "Programs",
      "Ollama",
      "ollama.exe",
    );
    if (fs.existsSync(localCandidate)) {
      return localCandidate;
    }
  }
  return "ollama";
}

async function ensureOllamaRunning() {
  try {
    await httpGetJson(`${OLLAMA_ORIGIN}/api/tags`, 1000);
    return true;
  } catch {
    // Not running yet; try launching local Ollama quietly.
  }

  try {
    if (!ollamaProcess || ollamaProcess.killed) {
      ollamaProcess = spawn(getOllamaPath(), ["serve"], {
        windowsHide: true,
        stdio: "ignore",
      });
      ollamaStartedByElectron = true;
      ollamaProcess.on("error", () => {
        ollamaProcess = null;
        ollamaStartedByElectron = false;
      });
      ollamaProcess.on("exit", () => {
        ollamaProcess = null;
      });
    }
  } catch {
    return false;
  }

  const deadline = Date.now() + 10000;
  while (Date.now() < deadline) {
    try {
      await httpGetJson(`${OLLAMA_ORIGIN}/api/tags`, 1200);
      return true;
    } catch {
      await new Promise((resolve) => setTimeout(resolve, 450));
    }
  }
  return false;
}

function stopOwnedOllama() {
  if (!ollamaStartedByElectron || !ollamaProcess) {
    return;
  }
  try {
    if (process.platform === "win32" && ollamaProcess.pid) {
      spawn("taskkill", ["/PID", String(ollamaProcess.pid), "/T", "/F"], {
        windowsHide: true,
        stdio: "ignore",
      });
    } else {
      ollamaProcess.kill("SIGTERM");
    }
  } catch {
    // Ignore teardown failures
  }
  ollamaProcess = null;
}

function getStartupSettings() {
  const args = app.isPackaged ? [] : [path.resolve(__dirname, "main.cjs")];
  const info = app.getLoginItemSettings({
    path: process.execPath,
    args,
  });
  return {
    openAtLogin: Boolean(info.openAtLogin),
    isPackaged: app.isPackaged,
    platform: process.platform,
  };
}

function setOpenAtLogin(enabled) {
  const args = app.isPackaged ? [] : [path.resolve(__dirname, "main.cjs")];
  app.setLoginItemSettings({
    openAtLogin: Boolean(enabled),
    path: process.execPath,
    args,
  });
  updateTrayMenu();
  return getStartupSettings();
}

function buildCoverHtml() {
  return `data:text/html;charset=utf-8,${encodeURIComponent(`<!doctype html>
<html>
  <head>
    <meta charset="utf-8" />
    <style>
      html, body {
        margin: 0;
        width: 100%;
        height: 100%;
        background:
          radial-gradient(640px 420px at 50% 35%, rgba(40, 170, 150, 0.14), transparent 72%),
          radial-gradient(circle at 50% 50%, rgba(80, 210, 190, 0.085) 0.9px, transparent 1.3px) 0 0 / 8px 8px,
          #051214;
        color: #e8fffa;
        font-family: ui-monospace, "Cascadia Mono", Consolas, monospace;
        display: flex;
        align-items: center;
        justify-content: center;
        user-select: none;
        overflow: hidden;
      }
      .card {
        text-align: center;
        border: 2px solid #4fbfa9;
        background: rgba(5, 18, 20, 0.96);
        padding: 32px 48px;
        box-shadow: 0 0 42px rgba(120, 255, 226, 0.14);
      }
      .title {
        font-size: 20px;
        font-weight: 800;
        letter-spacing: 0.22em;
        color: #78ffe2;
      }
      .sub {
        margin-top: 12px;
        font-size: 12px;
        letter-spacing: 0.08em;
        color: #8ab8b0;
      }
    </style>
  </head>
  <body>
    <div class="card">
      <div class="title">VORTEX BIOMETRIC LOCK</div>
      <div class="sub">Verify owner identity on the primary display to unlock this screen.</div>
    </div>
  </body>
</html>`)}`;
}

function syncCoverWindows(locked) {
  if (!locked) {
    for (const [, win] of coverWindows.entries()) {
      if (win && !win.isDestroyed()) {
        win.destroy();
      }
    }
    coverWindows.clear();
    return;
  }

  const primary = screen.getPrimaryDisplay();
  const displays = screen.getAllDisplays();
  const activeIds = new Set();

  for (const disp of displays) {
    if (disp.id === primary.id) continue;
    activeIds.add(disp.id);
    if (coverWindows.has(disp.id)) {
      const existing = coverWindows.get(disp.id);
      if (existing && !existing.isDestroyed()) {
        existing.setAlwaysOnTop(true, "screen-saver");
        existing.show();
        continue;
      }
    }
    const cover = new BrowserWindow({
      x: disp.bounds.x,
      y: disp.bounds.y,
      width: disp.bounds.width,
      height: disp.bounds.height,
      frame: false,
      kiosk: true,
      fullscreen: true,
      alwaysOnTop: true,
      skipTaskbar: true,
      resizable: false,
      movable: false,
      minimizable: false,
      closable: false,
      backgroundColor: "#051214",
    });
    cover.setAlwaysOnTop(true, "screen-saver");
    cover.loadURL(buildCoverHtml());
    cover.on("close", (event) => {
      if (!isQuitting && isLocked) {
        event.preventDefault();
      }
    });
    coverWindows.set(disp.id, cover);
  }

  for (const [id, win] of coverWindows.entries()) {
    if (!activeIds.has(id)) {
      if (win && !win.isDestroyed()) win.destroy();
      coverWindows.delete(id);
    }
  }
}

function applyWindowLockMode(locked, force = false) {
  const previous = isLocked;
  isLocked = Boolean(locked);

  if (mainWindow && !mainWindow.isDestroyed()) {
    if (isLocked) {
      const primaryDisplay = screen.getPrimaryDisplay();
      if (mainWindow.isMinimized()) {
        mainWindow.restore();
      }
      mainWindow.setResizable(true);
      mainWindow.setMovable(true);
      mainWindow.setBounds(primaryDisplay.bounds);
      mainWindow.show();
      mainWindow.setSkipTaskbar(true);
      mainWindow.setMinimizable(false);
      mainWindow.setClosable(false);
      mainWindow.setAlwaysOnTop(true, "screen-saver");
      mainWindow.setKiosk(true);
      mainWindow.setResizable(false);
      mainWindow.setMovable(false);
      mainWindow.focus();
      mainWindow.moveTop();
    } else if (previous || force) {
      mainWindow.setKiosk(false);
      mainWindow.setFullScreen(false);
      mainWindow.setAlwaysOnTop(false);
      mainWindow.setSkipTaskbar(false);
      mainWindow.setResizable(true);
      mainWindow.setMovable(true);
      mainWindow.setMinimizable(true);
      mainWindow.setClosable(true);
      mainWindow.show();
      mainWindow.maximize();
      mainWindow.focus();
    }
    mainWindow.webContents.send("vortex:lock-state", {
      locked: isLocked,
      security: latestSecurityStatus,
    });
  }

  syncCoverWindows(isLocked);
  syncOrbVisibility();
  updateTrayMenu();
}

function focusMainWindowHelper() {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  if (mainWindow.isMinimized()) mainWindow.restore();
  mainWindow.show();
  mainWindow.focus();
  syncOrbVisibility();
}

function syncOrbVisibility() {
  if (!orbWindow || orbWindow.isDestroyed()) return;
  if (isLocked || !orbEnabled) {
    if (isLocked) activeTeachPick = null;
    if (orbWindow.isVisible()) orbWindow.hide();
    return;
  }
  const mainHiddenOrUnfocused =
    !mainWindow ||
    mainWindow.isDestroyed() ||
    !mainWindow.isVisible() ||
    mainWindow.isMinimized() ||
    !mainWindow.isFocused();
  const shouldShow = Boolean(activeTeachPick || orbPinnedAlways || mainHiddenOrUnfocused);
  if (shouldShow) {
    orbWindow.setAlwaysOnTop(true, "floating");
    if (!orbWindow.isVisible()) {
      orbWindow.showInactive();
    }
    orbWindow.webContents.send("vortex:orb-state-push", latestOrbState);
  } else if (orbWindow.isVisible()) {
    orbWindow.hide();
  }
}

function syncOrbMousePassThrough(ignore) {
  const next = Boolean(ignore);
  if (!orbWindow || orbWindow.isDestroyed()) return;
  if (next === orbIgnoreMouse) return;
  orbIgnoreMouse = next;
  orbWindow.setIgnoreMouseEvents(next, { forward: true });
}

function createOrbWindow() {
  if (orbWindow && !orbWindow.isDestroyed()) return orbWindow;
  const workArea = screen.getPrimaryDisplay().workArea;

  orbWindow = new BrowserWindow({
    x: workArea.x,
    y: workArea.y,
    width: workArea.width,
    height: workArea.height,
    frame: false,
    transparent: true,
    backgroundColor: "#00000000",
    resizable: false,
    minimizable: false,
    maximizable: false,
    hasShadow: false,
    skipTaskbar: true,
    alwaysOnTop: true,
    show: false,
    type: "toolbar",
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: false,
    },
  });
  orbWindow.setAlwaysOnTop(true, "floating");
  orbWindow.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
  try {
    orbWindow.setContentProtection(true);
  } catch {
    // Ignore on platforms that don't support content protection
  }
  orbIgnoreMouse = true;
  orbWindow.setIgnoreMouseEvents(true, { forward: true });

  if (isDev) {
    const devOrbUrl = new URL("#/orb", process.env.VITE_DEV_SERVER_URL).toString();
    orbWindow.loadURL(devOrbUrl);
  } else {
    orbWindow.loadFile(path.join(__dirname, "..", "dist", "index.html"), { hash: "orb" });
  }

  orbWindow.webContents.on("did-finish-load", () => {
    if (orbWindow && !orbWindow.isDestroyed()) {
      orbWindow.webContents.send("vortex:orb-state-push", latestOrbState);
      syncOrbVisibility();
    }
  });

  orbWindow.on("blur", () => {
    syncOrbMousePassThrough(true);
  });

  orbWindow.on("close", (event) => {
    if (isQuitting) return;
    event.preventDefault();
    orbWindow.hide();
  });

  return orbWindow;
}

function updateTrayMenu() {
  if (!tray || tray.isDestroyed()) return;
  const startup = getStartupSettings();
  const menu = Menu.buildFromTemplate([
    {
      label: isLocked ? "VORTEX: LOCKED (Scanning Face)" : "VORTEX: UNLOCKED (24/7 Guard Active)",
      enabled: false,
    },
    { type: "separator" },
    {
      label: "Open VORTEX Window",
      click: () => {
        focusMainWindowHelper();
      },
    },
    {
      label: "Floating Desktop Orb",
      type: "checkbox",
      checked: orbEnabled,
      enabled: !isLocked,
      click: (item) => {
        orbEnabled = item.checked;
        syncOrbVisibility();
        updateTrayMenu();
      },
    },
    {
      label: "Pin Orb Always Visible",
      type: "checkbox",
      checked: orbPinnedAlways,
      enabled: !isLocked && orbEnabled,
      click: (item) => {
        orbPinnedAlways = item.checked;
        syncOrbVisibility();
        updateTrayMenu();
      },
    },
    {
      label: "Lock Laptop Now",
      enabled: !isLocked,
      click: async () => {
        try {
          const req = http.request(`${API_ORIGIN}/api/security/lock/`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
          });
          req.on("error", () => {});
          req.write(JSON.stringify({ reason: "tray_lock" }));
          req.end();
        } catch {
          // Ignore network error
        }
        applyWindowLockMode(true);
      },
    },
    {
      label: "Start Automatically on Windows Login",
      type: "checkbox",
      checked: startup.openAtLogin,
      enabled: !isLocked,
      click: (item) => {
        setOpenAtLogin(item.checked);
      },
    },
    { type: "separator" },
    {
      label: isLocked ? "Quit Disabled While Locked" : "Quit VORTEX",
      enabled: !isLocked,
      click: () => {
        if (isLocked) return;
        isQuitting = true;
        app.quit();
      },
    },
  ]);
  tray.setContextMenu(menu);
  tray.setToolTip(isLocked ? "VORTEX - Locked (Face Scan Required)" : "VORTEX - Active (Face Guard On)");
}

function createTray() {
  if (tray) return;
  const iconCandidates = [
    path.join(__dirname, "..", "public", "vortex-tray.png"),
    path.join(__dirname, "..", "dist", "vortex-tray.png"),
  ];
  let icon = nativeImage.createEmpty();
  for (const candidate of iconCandidates) {
    if (fs.existsSync(candidate)) {
      icon = nativeImage.createFromPath(candidate);
      break;
    }
  }
  tray = new Tray(icon);
  tray.on("click", () => {
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.show();
      mainWindow.focus();
    }
  });
  updateTrayMenu();
}

function createWindow(initialLocked = true) {
  const primaryDisplay = screen.getPrimaryDisplay();
  mainWindow = new BrowserWindow({
    x: primaryDisplay.bounds.x,
    y: primaryDisplay.bounds.y,
    width: primaryDisplay.bounds.width,
    height: primaryDisplay.bounds.height,
    minWidth: 1080,
    minHeight: 720,
    frame: false,
    backgroundColor: "#051214",
    title: "VORTEX Desktop",
    autoHideMenuBar: true,
    kiosk: initialLocked,
    alwaysOnTop: initialLocked,
    skipTaskbar: initialLocked,
    closable: !initialLocked,
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: false,
    },
  });

  if (initialLocked) {
    mainWindow.setAlwaysOnTop(true, "screen-saver");
  }

  if (isDev) {
    mainWindow.loadURL(process.env.VITE_DEV_SERVER_URL);
  } else {
    mainWindow.loadFile(path.join(__dirname, "..", "dist", "index.html"));
  }

  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (!isLocked) {
      shell.openExternal(url);
    }
    return { action: "deny" };
  });

  mainWindow.on("blur", () => {
    syncOrbVisibility();
    if (!isLocked || isQuitting || !mainWindow || mainWindow.isDestroyed()) return;
    if (blurRefocusTimer) clearTimeout(blurRefocusTimer);
    blurRefocusTimer = setTimeout(() => {
      if (isLocked && mainWindow && !mainWindow.isDestroyed()) {
        mainWindow.setAlwaysOnTop(true, "screen-saver");
        mainWindow.show();
        mainWindow.focus();
        mainWindow.moveTop();
      }
    }, 120);
  });

  mainWindow.on("focus", () => syncOrbVisibility());
  mainWindow.on("show", () => syncOrbVisibility());
  mainWindow.on("hide", () => syncOrbVisibility());
  mainWindow.on("minimize", () => syncOrbVisibility());
  mainWindow.on("restore", () => syncOrbVisibility());

  mainWindow.on("close", (event) => {
    if (isQuitting) return;
    event.preventDefault();
    if (!isLocked && mainWindow && !mainWindow.isDestroyed()) {
      // Minimize to tray instead of killing the 24/7 camera guardian
      mainWindow.hide();
      syncOrbVisibility();
    }
  });

  syncCoverWindows(isLocked);
}

function startBackendSecurityPolling() {
  if (pollTimer) return;
  pollTimer = setInterval(async () => {
    try {
      const status = await httpGetJson(`${API_ORIGIN}/api/security/status/`, 1800);
      latestSecurityStatus = status;
      const shouldLock = Boolean(status && status.locked);
      if (shouldLock !== isLocked) {
        applyWindowLockMode(shouldLock);
      }
    } catch {
      // Keep current lock state if backend is momentarily busy starting up
    }
  }, 650);
}

app.on("second-instance", () => {
  if (mainWindow && !mainWindow.isDestroyed()) {
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.show();
    mainWindow.focus();
  }
});

function getInitialStartupLockHint() {
  try {
    const dataDir = path.join(getRepoRoot(), "data");
    const cfgPath = path.join(dataDir, "security_config.json");
    let lockOnStartup = true;
    let hasPin = false;
    if (fs.existsSync(cfgPath)) {
      const raw = JSON.parse(fs.readFileSync(cfgPath, "utf-8"));
      if (typeof raw?.lock_on_startup === "boolean") {
        lockOnStartup = raw.lock_on_startup;
      }
      hasPin = Boolean(raw?.pin_hash && raw?.pin_salt);
    }
    const hasFace =
      fs.existsSync(path.join(dataDir, "face_gallery.npz")) ||
      fs.existsSync(path.join(dataDir, "faceprint.npy"));
    return Boolean(lockOnStartup && (hasFace || hasPin));
  } catch {
    return true;
  }
}

app.whenReady().then(async () => {
  session.defaultSession.setPermissionRequestHandler((_webContents, permission, callback) => {
    if (permission === "media" || permission === "microphone" || permission === "camera") {
      callback(true);
      return;
    }
    callback(false);
  });

  ipcMain.handle("vortex:open-system-settings", async (_event, section) => {
    if (isLocked) return false;
    if (process.platform === "win32") {
      if (section === "sound") {
        await shell.openExternal("ms-settings:sound");
        return true;
      }
      if (section === "microphone-privacy") {
        await shell.openExternal("ms-settings:privacy-microphone");
        return true;
      }
      if (section === "camera-privacy") {
        await shell.openExternal("ms-settings:privacy-camera");
        return true;
      }
    }
    return false;
  });

  ipcMain.handle("vortex:get-startup-settings", () => getStartupSettings());
  ipcMain.handle("vortex:set-open-at-login", (_event, enabled) => {
    if (isLocked) return getStartupSettings();
    return setOpenAtLogin(enabled);
  });
  ipcMain.handle("vortex:sync-lock-state", (_event, locked) => {
    applyWindowLockMode(Boolean(locked));
    return { locked: isLocked };
  });
  ipcMain.handle("vortex:minimize-to-tray", () => {
    if (!isLocked && mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.hide();
      return true;
    }
    return false;
  });
  ipcMain.handle("vortex:minimize-window", () => {
    if (!isLocked && mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.minimize();
      return true;
    }
    return false;
  });
  ipcMain.handle("vortex:toggle-fullscreen", () => {
    if (!isLocked && mainWindow && !mainWindow.isDestroyed()) {
      if (mainWindow.isFullScreen()) {
        mainWindow.setFullScreen(false);
        mainWindow.maximize();
      } else {
        mainWindow.setFullScreen(true);
      }
      return mainWindow.isFullScreen();
    }
    return false;
  });
  ipcMain.handle("vortex:quit-app", () => {
    if (isLocked) return false;
    isQuitting = true;
    app.quit();
    return true;
  });
  ipcMain.on("vortex:orb-state", (_event, payload) => {
    latestOrbState = { ...latestOrbState, ...(payload || {}) };
    if (orbWindow && !orbWindow.isDestroyed()) {
      orbWindow.webContents.send("vortex:orb-state-push", latestOrbState);
    }
  });
  ipcMain.on("vortex:orb-ignore-mouse", (_event, ignore) => {
    syncOrbMousePassThrough(Boolean(ignore));
  });
  ipcMain.handle("vortex:set-orb-capture-hidden", (_event, hidden) => {
    if (!orbWindow || orbWindow.isDestroyed()) return false;
    try {
      orbWindow.setContentProtection(Boolean(hidden));
      return true;
    } catch {
      return false;
    }
  });
  ipcMain.handle("vortex:orb-focus", () => {
    if (isLocked || !orbWindow || orbWindow.isDestroyed()) return false;
    syncOrbMousePassThrough(false);
    orbWindow.show();
    orbWindow.focus();
    return true;
  });
  ipcMain.handle("vortex:orb-command", (_event, action) => {
    if (action === "focus_main") {
      focusMainWindowHelper();
      return true;
    }
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send("vortex:orb-command-push", action);
    }
    return true;
  });
  ipcMain.handle("vortex:focus-main", () => {
    focusMainWindowHelper();
    return true;
  });
  ipcMain.handle("vortex:toggle-orb", (_event, visible) => {
    if (typeof visible === "boolean") {
      orbPinnedAlways = visible;
      if (visible) orbEnabled = true;
    } else {
      orbPinnedAlways = !orbPinnedAlways;
      if (orbPinnedAlways) orbEnabled = true;
    }
    syncOrbVisibility();
    updateTrayMenu();
    return { orbEnabled, orbPinnedAlways };
  });

  ipcMain.handle("vortex:start-teach-pick", (_event, payload) => {
    if (isLocked) return false;
    const shouldRestoreMain = Boolean(
      mainWindow &&
        !mainWindow.isDestroyed() &&
        mainWindow.isVisible() &&
        !mainWindow.isMinimized(),
    );
    activeTeachPick = {
      goal: String(payload?.goal || ""),
      shouldRestoreMain,
    };
    if (shouldRestoreMain && mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.minimize();
    }
    orbEnabled = true;
    createOrbWindow();
    if (orbWindow && !orbWindow.isDestroyed()) {
      orbWindow.setBounds(screen.getPrimaryDisplay().workArea);
      orbWindow.setAlwaysOnTop(true, "screen-saver");
      syncOrbMousePassThrough(false);
      orbWindow.show();
      orbWindow.focus();
      orbWindow.webContents.send("vortex:orb-teach-pick", {
        goal: activeTeachPick.goal,
        candidates: Array.isArray(payload?.candidates) ? payload.candidates : [],
      });
    }
    return true;
  });

  ipcMain.handle("vortex:complete-teach-pick", (_event, payload) => {
    const prevPick = activeTeachPick;
    activeTeachPick = null;
    const cancelled = Boolean(payload?.cancelled);

    let physPoint = { x: 0, y: 0 };
    if (!cancelled) {
      let dipPoint = screen.getCursorScreenPoint();
      if (
        typeof payload?.clientX === "number" &&
        typeof payload?.clientY === "number" &&
        orbWindow &&
        !orbWindow.isDestroyed()
      ) {
        const bounds = orbWindow.getBounds();
        dipPoint = {
          x: Math.round(bounds.x + payload.clientX),
          y: Math.round(bounds.y + payload.clientY),
        };
      }
      physPoint = screen.dipToScreenPoint(dipPoint);
    }

    syncOrbMousePassThrough(true);
    if (orbWindow && !orbWindow.isDestroyed()) {
      orbWindow.setAlwaysOnTop(true, "floating");
    }
    if (prevPick?.shouldRestoreMain && mainWindow && !mainWindow.isDestroyed()) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.show();
      mainWindow.focus();
    }
    syncOrbVisibility();

    const resultPayload = {
      cancelled,
      x: physPoint.x,
      y: physPoint.y,
      goal: String(payload?.goal || prevPick?.goal || ""),
    };
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send("vortex:teach-click-result", resultPayload);
    }
    return resultPayload;
  });

  isLocked = getInitialStartupLockHint();
  createTray();
  createWindow(isLocked);
  createOrbWindow();
  applyWindowLockMode(isLocked, true);

  void ensureOllamaRunning();
  const ollamaKeepaliveTimer = setInterval(() => {
    if (!isLocked && !isQuitting) {
      void ensureOllamaRunning();
    }
  }, 45000);
  app.once("before-quit", () => clearInterval(ollamaKeepaliveTimer));
  await ensureBackendRunning();

  try {
    const initialStatus = await httpGetJson(`${API_ORIGIN}/api/security/status/`, 2000);
    latestSecurityStatus = initialStatus;
    const lockedFromApi = Boolean(initialStatus?.locked);
    if (lockedFromApi !== isLocked) {
      applyWindowLockMode(lockedFromApi, true);
    } else if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send("vortex:lock-state", {
        locked: isLocked,
        security: latestSecurityStatus,
      });
    }
  } catch {
    // Keep polling until backend status settles
  }

  startBackendSecurityPolling();

  screen.on("display-added", () => syncCoverWindows(isLocked));
  screen.on("display-removed", () => syncCoverWindows(isLocked));
  screen.on("display-metrics-changed", () => {
    syncCoverWindows(isLocked);
    if (orbWindow && !orbWindow.isDestroyed()) {
      orbWindow.setBounds(screen.getPrimaryDisplay().workArea);
    }
  });

  try {
    globalShortcut.register("CommandOrControl+Shift+Space", () => {
      if (isLocked) return;
      orbEnabled = true;
      orbPinnedAlways = true;
      syncOrbVisibility();
      if (orbWindow && !orbWindow.isDestroyed()) {
        syncOrbMousePassThrough(false);
        orbWindow.show();
        orbWindow.focus();
        orbWindow.webContents.send("vortex:orb-ask");
      }
      updateTrayMenu();
    });
    globalShortcut.register("CommandOrControl+Shift+A", () => {
      if (isLocked) return;
      orbEnabled = true;
      orbPinnedAlways = true;
      syncOrbVisibility();
      if (orbWindow && !orbWindow.isDestroyed()) {
        syncOrbMousePassThrough(false);
        orbWindow.show();
        orbWindow.focus();
        orbWindow.webContents.send("vortex:orb-snip");
      }
      updateTrayMenu();
    });
  } catch {
    // Ignore global shortcut registration failure
  }

  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createWindow(isLocked);
    }
  });
});

app.on("before-quit", () => {
  isQuitting = true;
  try {
    globalShortcut.unregisterAll();
  } catch {
    // Ignore shortcut teardown failures
  }
  if (pollTimer) clearInterval(pollTimer);
  if (blurRefocusTimer) clearTimeout(blurRefocusTimer);
  if (orbWindow && !orbWindow.isDestroyed()) {
    orbWindow.destroy();
    orbWindow = null;
  }
  syncCoverWindows(false);
  stopOwnedBackend();
  stopOwnedOllama();
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin" && isQuitting) {
    app.quit();
  }
});
