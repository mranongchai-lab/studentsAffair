import {
  apiFetch,
  buildQrDataUrl,
  escapeHtml,
  examCardUrl,
  formatThaiDateTime,
  getToken,
  GROOMING_POINTS,
  renderChecksBadges,
  showToast,
} from "./api.js";

const $ = (id) => document.getElementById(id);

let currentCard = null;
let staffUser = null;
let currentQrDataUrl = "";

$("btn-close-ineligible").addEventListener("click", () => {
  $("modal-ineligible").classList.remove("open");
});

function showIneligiblePopup(card) {
  $("ineligible-student-text").textContent = `${card.full_name} (${card.student_code} • ${card.class_name})`;
  $("ineligible-detail-box").innerHTML = `
    <div>สัดส่วนเข้าร่วมกิจกรรม: <strong>${Number(card.participation_percent).toFixed(2)}%</strong> (ไม่เข้าร่วม ${Number(card.absent_percent).toFixed(2)}%)</div>
    <div>เกณฑ์ขั้นต่ำที่กำหนด: <strong>≥ ${Number(card.min_participation_percent).toFixed(0)}%</strong></div>
    <div style="margin-top:0.45rem; font-size:0.88rem;">กรุณาติดต่อครูประจำชั้นหรือกลุ่มงานกิจการนักเรียนเพื่อดำเนินการกิจกรรมชดเชย</div>
  `;
  $("modal-ineligible").classList.add("open");
}

function renderCard(card, triggerPopup = true) {
  currentCard = card;
  $("card-error").classList.add("hidden");
  $("card-container").classList.remove("hidden");

  const statusLabels = {
    permitted: "✅ อนุญาตเข้าห้องสอบ",
    pending: "⏳ รอตรวจระเบียบ 6 จุด",
    ineligible: "⛔ ไม่มีสิทธิ์สอบ (กิจกรรมไม่ถึงเกณฑ์)",
    denied: "❌ ไม่อนุญาตเข้าห้องสอบ",
  };

  const banner = $("card-status-banner");
  banner.className = `exam-status-banner ${card.effective_status || "pending"}`;
  $("card-exam-title").textContent = card.exam_title || "บัตรอนุญาตเข้าห้องสอบ";
  $("card-status-text").textContent = statusLabels[card.effective_status] || card.effective_status;
  $("card-part-pct").textContent = `${Number(card.participation_percent).toFixed(1)}%`;

  $("card-student-name").textContent = card.full_name;
  $("card-student-meta").textContent = `เลขประจำตัว ${card.student_code} • ชั้น ${card.class_name} • ไม่เข้าร่วม ${Number(card.absent_percent).toFixed(2)}% (${card.absent_count}/${card.total_days} ครั้ง)`;

  const ovBox = $("card-override-info");
  if (card.override_approved) {
    ovBox.classList.remove("hidden");
    ovBox.innerHTML = `
      <strong>🔓 ได้รับอนุมัติสิทธิ์สอบกรณีพิเศษ</strong> โดย ${escapeHtml(card.override_approver_name || "Admin")}<br/>
      เหตุผล: ${escapeHtml(card.override_reason || "-")}
      ${card.override_at ? `<div style="font-size:0.8rem; opacity:0.85;">เมื่อ ${formatThaiDateTime(card.override_at)}</div>` : ""}
    `;
  } else {
    ovBox.classList.add("hidden");
  }

  $("card-checks-display").innerHTML = renderChecksBadges(card.checks);

  const approverParts = [];
  if (card.approver_name) approverParts.push(`ผู้ตรวจระเบียบ: ${card.approver_name}`);
  if (card.approved_at) approverParts.push(`อัปเดตเมื่อ: ${formatThaiDateTime(card.approved_at)}`);
  if (card.note) approverParts.push(`หมายเหตุ: ${card.note}`);
  $("card-approver-info").textContent = approverParts.length ? approverParts.join(" • ") : "ยังไม่ได้รับการตรวจระเบียบ";

  const shareUrl = examCardUrl(card.student_code);
  currentQrDataUrl = buildQrDataUrl(shareUrl);
  if (currentQrDataUrl) {
    $("card-qr-img").src = currentQrDataUrl;
    $("card-qr-img").alt = `QR บัตรเข้าสอบของ ${card.full_name} (${card.student_code})`;
  }

  renderStaffControls(card);

  if (triggerPopup && card.effective_status === "ineligible") {
    showIneligiblePopup(card);
  }
}

function renderStaffControls(card) {
  if (!staffUser || staffUser.role !== "admin") {
    $("staff-inspect-box").classList.add("hidden");
    const guestBox = $("guest-login-box");
    guestBox.classList.remove("hidden");
    if (staffUser && staffUser.role !== "admin") {
      guestBox.innerHTML = `<p class="muted" style="margin:0;">เข้าสู่ระบบในสิทธิ์ <strong>${escapeHtml(staffUser.full_name)} (ครู)</strong> — ดูข้อมูลได้อย่างเดียว (เฉพาะผู้ดูแลระบบ Admin เท่านั้นที่บันทึกการตรวจอนุญาตเข้าสอบได้)</p>`;
    }
    return;
  }

  $("guest-login-box").classList.add("hidden");
  $("staff-inspect-box").classList.remove("hidden");
  $("staff-user-label").textContent = `ผู้ใช้งาน: ${staffUser.full_name} (Admin)`;

  const c = card.checks || {};
  $("card-staff-checks").innerHTML = GROOMING_POINTS.map((p) => {
    const checked = Boolean(c[p.key]);
    return `
      <label class="check-toggle ${checked ? "checked" : ""}">
        <input type="checkbox" data-key="${p.key}" ${checked ? "checked" : ""} />
        <span>${p.label}</span>
      </label>`;
  }).join("");

  $("card-staff-note").value = card.note || "";
  $("btn-card-permit").disabled = !card.is_activity_eligible;

  $("card-admin-override").classList.remove("hidden");
  $("card-override-reason").value = card.override_reason || "";
  $("btn-card-override-revoke").classList.toggle("hidden", !card.override_approved);
}

$("card-staff-checks").addEventListener("change", (e) => {
  const inp = e.target.closest("input[type='checkbox']");
  if (!inp) return;
  inp.closest(".check-toggle").classList.toggle("checked", inp.checked);
});

function readChecks() {
  const out = {};
  GROOMING_POINTS.forEach((p) => {
    const inp = $("card-staff-checks").querySelector(`input[data-key="${p.key}"]`);
    out[p.key] = Boolean(inp && inp.checked);
  });
  return out;
}

async function saveCardStatus(status, checkAll = false) {
  if (!currentCard) return;
  const checks = checkAll
    ? { hair: true, shirt: true, pants: true, shoes: true, belt: true, nails: true }
    : readChecks();
  try {
    const res = await apiFetch(`/api/exam/permissions/${encodeURIComponent(currentCard.student_code)}`, {
      method: "PUT",
      body: JSON.stringify({
        checks,
        status,
        note: $("card-staff-note").value.trim() || null,
      }),
    });
    showToast(res.message, "success");
    renderCard(res.card, false);
  } catch (err) {
    showToast(err.message, "error");
  }
}

$("btn-card-permit").addEventListener("click", () => saveCardStatus("permitted", true));
$("btn-card-pending").addEventListener("click", () => saveCardStatus("pending", false));
$("btn-card-deny").addEventListener("click", () => saveCardStatus("denied", false));

$("btn-card-override-approve").addEventListener("click", async () => {
  if (!currentCard) return;
  const reason = $("card-override-reason").value.trim();
  if (!reason) {
    showToast("กรุณาระบุเหตุผลการอนุมัติกรณีพิเศษ", "error");
    return;
  }
  try {
    const res = await apiFetch(`/api/exam/permissions/${encodeURIComponent(currentCard.student_code)}/override`, {
      method: "POST",
      body: JSON.stringify({ approve: true, reason }),
    });
    showToast(res.message, "success");
    renderCard(res.card, false);
  } catch (err) {
    showToast(err.message, "error");
  }
});

$("btn-card-override-revoke").addEventListener("click", async () => {
  if (!currentCard) return;
  if (!confirm("ยืนยันยกเลิกการอนุมัติสิทธิ์สอบกรณีพิเศษ?")) return;
  try {
    const res = await apiFetch(`/api/exam/permissions/${encodeURIComponent(currentCard.student_code)}/override`, {
      method: "POST",
      body: JSON.stringify({ approve: false, reason: "" }),
    });
    showToast(res.message, "info");
    renderCard(res.card, false);
  } catch (err) {
    showToast(err.message, "error");
  }
});

$("btn-download-qr").addEventListener("click", () => {
  if (!currentQrDataUrl || !currentCard) return;
  const a = document.createElement("a");
  a.href = currentQrDataUrl;
  a.download = `QR_${currentCard.student_code}.png`;
  document.body.appendChild(a);
  a.click();
  a.remove();
});

$("btn-copy-link").addEventListener("click", async () => {
  if (!currentCard) return;
  try {
    await navigator.clipboard.writeText(examCardUrl(currentCard.student_code));
    showToast("คัดลอกลิงก์บัตรเข้าสอบแล้ว", "success");
  } catch {
    showToast("ไม่สามารถคัดลอกลิงก์ได้", "error");
  }
});

$("btn-print-card").addEventListener("click", () => window.print());

async function loadCardByCode(code) {
  const clean = (code || "").trim();
  if (!clean) return;
  $("card-code-input").value = clean;
  $("card-error").classList.add("hidden");
  try {
    const data = await apiFetch(`/api/public/exam-card/${encodeURIComponent(clean)}`, { noAuth: true });
    renderCard(data.card, true);
  } catch (err) {
    $("card-container").classList.add("hidden");
    $("card-error").textContent = err.message;
    $("card-error").classList.remove("hidden");
  }
}

$("card-lookup-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const code = $("card-code-input").value.trim();
  if (!code) return;
  const url = new URL(window.location.href);
  url.searchParams.set("id", code);
  window.history.replaceState({}, "", url.toString());
  loadCardByCode(code);
});

(async function boot() {
  if (getToken()) {
    try {
      const me = await apiFetch("/api/auth/me");
      staffUser = me.user;
    } catch {
      staffUser = null;
    }
  }
  const id = new URLSearchParams(window.location.search).get("id");
  if (id) {
    await loadCardByCode(id);
  }
})();
