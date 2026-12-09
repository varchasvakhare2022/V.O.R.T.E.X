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
});
