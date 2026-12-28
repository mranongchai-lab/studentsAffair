/** Shared API client, Thai Buddhist Era formatting, and Toast helper. */

const THAI_MONTHS_SHORT = [
  "ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.",
  "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค.",
];

const THAI_MONTHS_LONG = [
  "มกราคม", "กุมภาพันธ์", "มีนาคม", "เมษายน", "พฤษภาคม", "มิถุนายน",
  "กรกฎาคม", "สิงหาคม", "กันยายน", "ตุลาคม", "พฤศจิกายน", "ธันวาคม",
];

export function formatThaiDate(isoDate) {
  if (!isoDate) return "-";
  const parts = String(isoDate).slice(0, 10).split("-");
  if (parts.length !== 3) return isoDate;
  const yearBE = Number(parts[0]) + 543;
  const monthIdx = Number(parts[1]) - 1;
  const day = Number(parts[2]);
  if (Number.isNaN(yearBE) || monthIdx < 0 || monthIdx > 11) return isoDate;
  return `${day} ${THAI_MONTHS_SHORT[monthIdx]} ${yearBE}`;
}

export function formatThaiDateLong(isoDate) {
  if (!isoDate) return "-";
  const parts = String(isoDate).slice(0, 10).split("-");
  if (parts.length !== 3) return isoDate;
  const yearBE = Number(parts[0]) + 543;
  const monthIdx = Number(parts[1]) - 1;
  const day = Number(parts[2]);
  if (Number.isNaN(yearBE) || monthIdx < 0 || monthIdx > 11) return isoDate;
  return `${day} ${THAI_MONTHS_LONG[monthIdx]} ${yearBE}`;
}

export function formatThaiDateTime(isoTimestamp) {
  if (!isoTimestamp) return "-";
  const d = new Date(isoTimestamp);
  if (Number.isNaN(d.getTime())) return String(isoTimestamp);
  const bkk = new Date(d.getTime() + 7 * 3600 * 1000);
  const day = bkk.getUTCDate();
  const month = THAI_MONTHS_SHORT[bkk.getUTCMonth()];
  const yearBE = bkk.getUTCFullYear() + 543;
  const hh = String(bkk.getUTCHours()).padStart(2, "0");
  const mm = String(bkk.getUTCMinutes()).padStart(2, "0");
  return `${day} ${month} ${yearBE} เวลา ${hh}:${mm} น.`;
}

export const GROOMING_POINTS = [
  { key: "hair", label: "ผม" },
  { key: "shirt", label: "เสื้อ" },
  { key: "pants", label: "กางเกง" },
  { key: "shoes", label: "รองเท้า" },
  { key: "belt", label: "เข็มขัด" },
  { key: "nails", label: "เล็บ" },
];

export function renderChecksBadges(checks) {
  const c = checks || {};
  return `<div class="checks-inline">${GROOMING_POINTS.map((p) => {
    const ok = Boolean(c[p.key]);
    return `<span class="check-pill ${ok ? "pass" : "fail"}">${ok ? "✓" : "·"} ${p.label}</span>`;
  }).join("")}</div>`;
}

export function examStatusBadge(effectiveStatus) {
  const map = {
    permitted: { cls: "badge-green", text: "อนุญาตเข้าสอบ" },
    pending: { cls: "badge-amber", text: "รอตรวจระเบียบ" },
    denied: { cls: "badge-red", text: "ไม่อนุญาตเข้าสอบ" },
    ineligible: { cls: "badge-red", text: "ไม่มีสิทธิ์สอบ (<60%)" },
  };
  const item = map[effectiveStatus] || { cls: "badge-gray", text: effectiveStatus || "-" };
  return `<span class="badge ${item.cls}">${item.text}</span>`;
}

export function buildQrDataUrl(text) {
  if (typeof window.qrcode !== "function") return "";
  const qr = window.qrcode(0, "M");
  qr.addData(text);
  qr.make();
  return qr.createDataURL(6, 4);
}

export function examCardUrl(studentCode) {
  const url = new URL("./exam-card.html", window.location.href);
  url.searchParams.set("id", studentCode);
  return url.toString();
}

export function todayISO() {
  const now = new Date();
  const offset = now.getTimezoneOffset();
  const local = new Date(now.getTime() - offset * 60000);
  return local.toISOString().slice(0, 10);
}

export function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function statusBadge(status) {
  const map = {
    "เข้าร่วม": "badge-green",
    "ชดเชยแล้ว": "badge-green",
    "ไม่เข้าร่วม": "badge-red",
    "ลาป่วย": "badge-amber",
    "ลากิจ": "badge-blue",
  };
  const cls = map[status] || "badge-gray";
  return `<span class="badge ${cls}">${escapeHtml(status)}</span>`;
}

export function showToast(message, type = "info") {
  let container = document.getElementById("toast-container");
  if (!container) {
    container = document.createElement("div");
    container.id = "toast-container";
    container.className = "toast-container";
    document.body.appendChild(container);
  }
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = message;
  container.appendChild(el);
  setTimeout(() => {
    el.remove();
  }, 3600);
}

export function getToken() {
  return localStorage.getItem("tuv_auth_token") || "";
}

export function setToken(token) {
  if (token) localStorage.setItem("tuv_auth_token", token);
  else localStorage.removeItem("tuv_auth_token");
}

export function apiUrl(path) {
  return `${window.APP_CONFIG.getApiBaseUrl()}${path}`;
}

export async function apiFetch(path, options = {}) {
  const headers = {
    "Content-Type": "application/json",
    ...(options.headers || {}),
  };
  const token = getToken();
  if (token && !options.noAuth) {
    headers.Authorization = `Bearer ${token}`;
  }

  let res;
  try {
    res = await fetch(apiUrl(path), { ...options, headers });
  } catch {
    throw new Error("ไม่สามารถเชื่อมต่อเซิร์ฟเวอร์ API ได้ กรุณาตรวจสอบอินเทอร์เน็ตหรือ URL ของ Railway");
  }

  if (res.status === 401 && !options.noAuth) {
    setToken("");
    window.dispatchEvent(new CustomEvent("tuv:unauthorized"));
  }

  const contentType = res.headers.get("content-type") || "";
  const isJson = contentType.includes("application/json");
  const data = isJson ? await res.json() : null;

  if (!res.ok) {
    const msg =
      (data && (typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail))) ||
      `เกิดข้อผิดพลาด (HTTP ${res.status})`;
    throw new Error(msg);
  }
  return data;
}

export async function downloadExcel(path, fallbackFilename = "report.xlsx") {
  const token = getToken();
  const res = await fetch(apiUrl(path), {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!res.ok) {
    let msg = `ส่งออกไฟล์ไม่สำเร็จ (HTTP ${res.status})`;
    try {
      const err = await res.json();
      if (err.detail) msg = err.detail;
    } catch { /* ignore */ }
    throw new Error(msg);
  }
  const blob = await res.blob();
  const cd = res.headers.get("content-disposition") || "";
  const m = cd.match(/filename="?([^"]+)"?/);
  const filename = m ? m[1] : fallbackFilename;

  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}
