import { http } from "./http";

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || "http://localhost:8000/api").replace(/\/+$/, "");

export function getCameraStreamUrl(overlay = true) {
  return `${API_BASE_URL}/security/stream/?overlay=${overlay ? "1" : "0"}`;
}

export function getCameraFrameUrl(overlay = true) {
  return `${API_BASE_URL}/security/frame/?overlay=${overlay ? "1" : "0"}&ts=${Date.now()}`;
}

export async function fetchSecurityStatus() {
  const response = await http.get("/security/status/");
  return response.data;
}

export async function lockLaptopNow(reason = "manual_lock") {
  const response = await http.post("/security/lock/", { reason });
  return response.data;
}

export async function unlockWithBackupPin(pin) {
  const response = await http.post("/security/unlock-pin/", { pin });
  return response.data;
}

export async function performInitialSetupBypass() {
  const response = await http.post("/security/setup-bypass/", {});
  return response.data;
}

export async function setBackupPin({ newPin, currentPin = "" }) {
  const response = await http.post("/security/pin/set/", {
    new_pin: newPin,
    current_pin: currentPin,
  });
  return response.data;
}

export async function beginFaceEnrollment(resetStaging = true) {
  const response = await http.post("/security/enroll/begin/", {
    reset_staging: resetStaging,
  });
  return response.data;
}

export async function captureFaceSample(label = "front") {
  const response = await http.post("/security/enroll/sample/", { label });
  return response.data;
}

export async function completeFaceEnrollment(mode = "replace") {
  const response = await http.post("/security/enroll/complete/", { mode });
  return response.data;
}

export async function resetFaceProfile() {
  const response = await http.post("/security/face/reset/", {});
  return response.data;
}

export async function updateSecuritySettings(payload) {
  const response = await http.post("/security/settings/", payload);
  return response.data;
}
