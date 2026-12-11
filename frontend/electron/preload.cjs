const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("vortexDesktop", {
  platform: process.platform,
  versions: process.versions,
  openSystemSettings: (section) => ipcRenderer.invoke("vortex:open-system-settings", section),
  getStartupSettings: () => ipcRenderer.invoke("vortex:get-startup-settings"),
  setOpenAtLogin: (enabled) => ipcRenderer.invoke("vortex:set-open-at-login", Boolean(enabled)),
  syncLockState: (locked) => ipcRenderer.invoke("vortex:sync-lock-state", Boolean(locked)),
  minimizeToTray: () => ipcRenderer.invoke("vortex:minimize-to-tray"),
  minimizeWindow: () => ipcRenderer.invoke("vortex:minimize-window"),
  toggleFullscreen: () => ipcRenderer.invoke("vortex:toggle-fullscreen"),
  quitApp: () => ipcRenderer.invoke("vortex:quit-app"),
  onLockStatePush: (callback) => {
    const handler = (_event, payload) => callback(payload);
    ipcRenderer.on("vortex:lock-state", handler);
    return () => ipcRenderer.removeListener("vortex:lock-state", handler);
  },
  syncOrbState: (payload) => ipcRenderer.send("vortex:orb-state", payload),
  setOrbIgnoreMouse: (ignore) => ipcRenderer.send("vortex:orb-ignore-mouse", Boolean(ignore)),
  focusOrbWindow: () => ipcRenderer.invoke("vortex:orb-focus"),
  onOrbState: (callback) => {
    const handler = (_event, payload) => callback(payload);
    ipcRenderer.on("vortex:orb-state-push", handler);
    return () => ipcRenderer.removeListener("vortex:orb-state-push", handler);
  },
  onOrbAsk: (callback) => {
    const handler = () => callback();
    ipcRenderer.on("vortex:orb-ask", handler);
    return () => ipcRenderer.removeListener("vortex:orb-ask", handler);
  },
  onOrbSnip: (callback) => {
    const handler = () => callback();
    ipcRenderer.on("vortex:orb-snip", handler);
    return () => ipcRenderer.removeListener("vortex:orb-snip", handler);
  },
  setOrbCaptureHidden: (hidden) => ipcRenderer.invoke("vortex:set-orb-capture-hidden", Boolean(hidden)),
  sendOrbCommand: (action) => ipcRenderer.invoke("vortex:orb-command", action),
  onOrbCommand: (callback) => {
    const handler = (_event, action) => callback(action);
    ipcRenderer.on("vortex:orb-command-push", handler);
    return () => ipcRenderer.removeListener("vortex:orb-command-push", handler);
  },
  focusMainWindow: () => ipcRenderer.invoke("vortex:focus-main"),
  toggleOrbWindow: (visible) => ipcRenderer.invoke("vortex:toggle-orb", visible),
  startTeachPick: (payload) => ipcRenderer.invoke("vortex:start-teach-pick", payload),
  onTeachPick: (callback) => {
    const handler = (_event, payload) => callback(payload);
    ipcRenderer.on("vortex:orb-teach-pick", handler);
    return () => ipcRenderer.removeListener("vortex:orb-teach-pick", handler);
  },
  completeTeachPick: (payload) => ipcRenderer.invoke("vortex:complete-teach-pick", payload),
  onTeachClickResult: (callback) => {
    const handler = (_event, payload) => callback(payload);
    ipcRenderer.on("vortex:teach-click-result", handler);
    return () => ipcRenderer.removeListener("vortex:teach-click-result", handler);
  },
});
