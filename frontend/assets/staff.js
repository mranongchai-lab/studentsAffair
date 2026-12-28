import {
  apiFetch,
  buildQrDataUrl,
  downloadExcel,
  escapeHtml,
  examCardUrl,
  examStatusBadge,
  formatThaiDate,
  formatThaiDateLong,
  formatThaiDateTime,
  getToken,
  GROOMING_POINTS,
  renderChecksBadges,
  setToken,
  showToast,
  statusBadge,
  todayISO,
} from "./api.js";

const DEFAULT_CLASSES = [
  "ม.1/1", "ม.1/2", "ม.2/1", "ม.2/2", "ม.3/1",
  "ม.3/2", "ม.4/1", "ม.4/2", "ม.5/1", "ม.6/1",
];

const state = {
  user: null,
  classes: [...DEFAULT_CLASSES],
  rules: [],
  attRows: [],
  studentsCache: [],
};

const $ = (id) => document.getElementById(id);

function openModal(id) {
  $(id).classList.add("open");
}
function closeModal(id) {
  $(id).classList.remove("open");
}

document.querySelectorAll("[data-close-modal]").forEach((btn) => {
  btn.addEventListener("click", () => closeModal(btn.dataset.closeModal));
});

function populateClassSelects() {
  const opts = state.classes.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`).join("");
  const optsAll = `<option value="">ทุกห้องเรียน</option>${opts}`;

  $("att-class").innerHTML = opts;
  $("beh-class").innerHTML = opts;
  $("beh-filter-class").innerHTML = optsAll;
  $("stats-class").innerHTML = optsAll;
  $("stu-filter-class").innerHTML = optsAll;
  $("stu-print-class").innerHTML = optsAll;
  $("exam-filter-class").innerHTML = optsAll;
  $("exam-print-class").innerHTML = optsAll;
  $("class-datalist").innerHTML = opts;
}

function showLoginView() {
  state.user = null;
  $("app-view").classList.add("hidden");
  $("login-view").classList.remove("hidden");
}

function showAppView(user) {
  state.user = user;
  $("login-view").classList.add("hidden");
  $("app-view").classList.remove("hidden");
  const roleLabel = user.role === "admin" ? "Admin" : "ครู";
  $("user-badge").textContent = `${user.full_name} (${roleLabel})`;

  document.querySelectorAll(".admin-only").forEach((el) => {
    if (user.role === "admin") el.classList.remove("hidden");
    else el.classList.add("hidden");
  });
}

function switchTab(tabName) {
  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.tab === tabName);
  });
  document.querySelectorAll(".tab-panel").forEach((panel) => {
    panel.classList.toggle("hidden", panel.id !== `tab-${tabName}`);
  });

  if (tabName === "dashboard") loadDashboard();
  if (tabName === "attendance") loadAttendanceSheet();
  if (tabName === "behavior") {
    loadBehaviorStudents();
    loadBehaviorLogs(true);
  }
  if (tabName === "stats") loadStats();
  if (tabName === "daily") loadDailyReport();
  if (tabName === "exam") loadExamTab();
  if (tabName === "students" && state.user?.role === "admin") loadStudentsAdmin();
  if (tabName === "users" && state.user?.role === "admin") loadUsersAdmin();
}

/* ============================================================================
   1. DASHBOARD
   ============================================================================ */
async function loadDashboard() {
  try {
    const data = await apiFetch(`/api/dashboard?date=${todayISO()}`);
    $("kpi-students").textContent = Number(data.active_students || 0).toLocaleString("th-TH");
    $("kpi-today").textContent = Number(data.today_attendance || 0).toLocaleString("th-TH");
    $("kpi-today-sub").textContent =
      `เข้าร่วม ${data.today_present || 0} • ไม่เข้าร่วม ${data.today_absent || 0} • ลา ${(data.today_sick || 0) + (data.today_personal || 0)}`;
    $("kpi-att-total").textContent = Number(data.total_attendance || 0).toLocaleString("th-TH");
    $("kpi-beh-total").textContent = Number(data.total_behaviors || 0).toLocaleString("th-TH");
    $("kpi-beh-sub").textContent = `วันนี้ ${data.today_behaviors || 0} รายการ`;

    const clsList = data.classes || [];
    if (clsList.length > 0) {
      const merged = Array.from(new Set([...DEFAULT_CLASSES, ...clsList.map((c) => c.class_name)])).sort();
      state.classes = merged;
      populateClassSelects();
    }
    $("dash-classes").innerHTML = clsList.length
      ? clsList
          .map(
            (c) => `
          <div class="kpi-card" style="box-shadow:none; background:#f8fafc;">
            <div class="kpi-label">${escapeHtml(c.class_name)}</div>
            <div class="kpi-value" style="font-size:1.35rem;">${c.student_count} <span class="muted">คน</span></div>
          </div>`
          )
          .join("")
      : `<div class="empty-state">ยังไม่มีข้อมูลนักเรียนในฐานข้อมูล</div>`;
  } catch (err) {
    showToast(err.message, "error");
  }
}

/* ============================================================================
   2. ATTENDANCE
   ============================================================================ */
function renderAttendanceSummary() {
  const counts = { เข้าร่วม: 0, ไม่เข้าร่วม: 0, ลาป่วย: 0, ลากิจ: 0 };
  state.attRows.forEach((r) => {
    if (counts[r.status] !== undefined) counts[r.status] += 1;
  });
  $("att-summary-bar").textContent =
    `ทั้งหมด ${state.attRows.length} คน | เข้าร่วม ${counts["เข้าร่วม"]} • ไม่เข้าร่วม ${counts["ไม่เข้าร่วม"]} • ลาป่วย ${counts["ลาป่วย"]} • ลากิจ ${counts["ลากิจ"]}`;
}

function renderAttendanceTable() {
  const tbody = $("att-tbody");
  if (!state.attRows.length) {
    tbody.innerHTML = `<tr><td colspan="3" class="empty-state">ไม่พบนักเรียนในห้องนี้</td></tr>`;
    renderAttendanceSummary();
    return;
  }
  const pills = [
    { val: "เข้าร่วม", short: "เข้าร่วม" },
    { val: "ไม่เข้าร่วม", short: "ไม่เข้า" },
    { val: "ลาป่วย", short: "ป่วย" },
    { val: "ลากิจ", short: "กิจ" },
  ];
  tbody.innerHTML = state.attRows
    .map(
      (s, idx) => `
    <tr>
      <td class="nowrap" data-label="เลขประจำตัว"><strong>${escapeHtml(s.student_code)}</strong></td>
      <td data-label="ชื่อ-สกุล"><strong>${escapeHtml(s.full_name)}</strong></td>
      <td class="cell-block" data-label="">
        <div class="att-group" role="group" aria-label="สถานะของ ${escapeHtml(s.full_name)}">
          ${pills
            .map(
              (p) => `
            <button
              type="button"
              class="att-pill ${s.status === p.val ? "selected" : ""}"
              data-idx="${idx}"
              data-status="${p.val}"
              title="${p.val}"
            >${p.short}</button>`
            )
            .join("")}
        </div>
      </td>
    </tr>`
    )
    .join("");
  renderAttendanceSummary();
}

async function loadAttendanceSheet() {
  const cls = $("att-class").value;
  const dt = $("att-date").value || todayISO();
  const act = $("att-activity").value;
  if (!cls) return;

  $("att-tbody").innerHTML = `<tr><td colspan="3" class="empty-state">กำลังโหลดรายชื่อ...</td></tr>`;
  try {
    const data = await apiFetch(
      `/api/attendance?class_name=${encodeURIComponent(cls)}&date=${encodeURIComponent(dt)}&activity=${encodeURIComponent(act)}`
    );
    state.attRows = data.students || [];
    const badge = $("att-existing-badge");
    badge.classList.remove("hidden", "badge-green", "badge-gray");
    if (data.has_existing) {
      badge.classList.add("badge-green");
      badge.textContent = "มีบันทึกเดิมของวันนี้แล้ว (แก้ไขทับได้)";
    } else {
      badge.classList.add("badge-gray");
      badge.textContent = "ยังไม่ได้เช็คชื่อวันนี้";
    }
    renderAttendanceTable();
  } catch (err) {
    $("att-tbody").innerHTML = `<tr><td colspan="3" class="empty-state">${escapeHtml(err.message)}</td></tr>`;
    showToast(err.message, "error");
  }
}

$("att-tbody").addEventListener("click", (e) => {
  const btn = e.target.closest(".att-pill");
  if (!btn) return;
  const idx = Number(btn.dataset.idx);
  const status = btn.dataset.status;
  if (!Number.isNaN(idx) && state.attRows[idx]) {
    state.attRows[idx].status = status;
    btn.parentElement.querySelectorAll(".att-pill").forEach((b) => {
      b.classList.toggle("selected", b.dataset.status === status);
    });
    renderAttendanceSummary();
  }
});

$("btn-att-all-present").addEventListener("click", () => {
  state.attRows.forEach((r) => (r.status = "เข้าร่วม"));
  renderAttendanceTable();
});

$("btn-att-load").addEventListener("click", loadAttendanceSheet);
$("att-class").addEventListener("change", loadAttendanceSheet);
$("att-date").addEventListener("change", loadAttendanceSheet);
$("att-activity").addEventListener("change", loadAttendanceSheet);

$("btn-att-save").addEventListener("click", async () => {
  if (!state.attRows.length) return;
  const btn = $("btn-att-save");
  btn.disabled = true;
  try {
    const res = await apiFetch("/api/attendance/bulk", {
      method: "POST",
      body: JSON.stringify({
        record_date: $("att-date").value || todayISO(),
        class_name: $("att-class").value,
        activity: $("att-activity").value,
        records: state.attRows.map((r) => ({ student_code: r.student_code, status: r.status })),
      }),
    });
    showToast(res.message || "บันทึกเรียบร้อย", "success");
    await loadAttendanceSheet();
  } catch (err) {
    showToast(err.message, "error");
  } finally {
    btn.disabled = false;
  }
});

/* ============================================================================
   3. BEHAVIOR
   ============================================================================ */
async function loadBehaviorRules() {
  try {
    const data = await apiFetch("/api/behavior-rules");
    state.rules = data.rules || [];
    $("beh-rule").innerHTML = state.rules
      .map(
        (r) =>
          `<option value="${r.id}" data-points="${r.default_points}" data-title="${escapeHtml(r.title)}">${r.code ? `${r.code}. ` : ""}${escapeHtml(r.title)} (${r.default_points > 0 ? "+" : ""}${r.default_points} คะแนน)</option>`
      )
      .join("");
    if (state.rules.length) {
      $("beh-points").value = state.rules[0].default_points;
    }
  } catch (err) {
    showToast(err.message, "error");
  }
}

$("beh-rule").addEventListener("change", () => {
  const opt = $("beh-rule").selectedOptions[0];
  if (opt) $("beh-points").value = opt.dataset.points;
});

async function loadBehaviorStudents() {
  const cls = $("beh-class").value;
  if (!cls) return;
  try {
    const data = await apiFetch(`/api/students?class_name=${encodeURIComponent(cls)}`);
    const list = data.students || [];
    $("beh-student").innerHTML = list.length
      ? list
          .map((s) => `<option value="${escapeHtml(s.student_code)}">${escapeHtml(s.student_code)} — ${escapeHtml(s.full_name)}</option>`)
          .join("")
      : `<option value="">ไม่พบนักเรียนในห้องนี้</option>`;
  } catch (err) {
    showToast(err.message, "error");
  }
}

$("beh-class").addEventListener("change", loadBehaviorStudents);

const behTimelineState = {
  itemType: "behavior",
  offset: 0,
  limit: 50,
  total: 0,
  hasMore: false,
  items: [],
  userPickedTab: false,
};

function setBehaviorTabUI(tab) {
  behTimelineState.itemType = tab;
  document.querySelectorAll("[data-beh-tab]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.behTab === tab);
  });
}

function renderBehaviorTimelineRows() {
  const isAdmin = state.user?.role === "admin";
  const items = behTimelineState.items;
  $("beh-tbody").innerHTML = items.length
    ? items
        .map((item) => {
          const isBeh = item.item_type === "behavior";
          const typeBadge = isBeh
            ? `<span class="badge badge-amber">📝 พฤติกรรม</span>`
            : `<span class="badge badge-red">🚫 ไม่เข้าร่วม</span>`;

          let scoreCol = "";
          if (isBeh) {
            scoreCol = item.is_resolved
              ? `<span class="badge badge-green">✅ แก้ไขแล้ว (เดิม ${item.original_points})</span>`
              : `<span class="badge ${item.points < 0 ? "badge-red" : "badge-green"}">${item.points > 0 ? "+" : ""}${item.points} คะแนน</span>`;
          } else {
            scoreCol = item.is_resolved
              ? `<span class="badge badge-green">✅ ชดเชยแล้ว</span>`
              : `<span class="badge badge-red">ไม่เข้าร่วม</span>`;
          }

          const adminCell = isAdmin
            ? `<td class="text-center nowrap cell-actions" data-label="จัดการ">
                ${
                  !item.is_resolved
                    ? `<button type="button" class="btn btn-primary btn-sm btn-remediate-item"
                         data-type="${item.item_type}"
                         data-id="${item.record_id}"
                         data-label="${escapeHtml(`${item.full_name} — ${item.title} (${formatThaiDate(item.record_date)})`)}">✅ แก้ไขแล้ว</button>`
                    : ""
                }
                <button type="button" class="btn btn-danger btn-sm btn-del-timeline"
                  data-type="${item.item_type}"
                  data-id="${item.record_id}">ลบ</button>
              </td>`
            : "";

          return `
            <tr style="${item.is_resolved ? "background:#f0fdf4;" : ""}">
              <td class="nowrap" data-label="วันที่">${formatThaiDate(item.record_date)}</td>
              <td class="nowrap" data-label="ประเภท">${typeBadge}</td>
              <td class="nowrap" data-label="ห้อง">${escapeHtml(item.class_name)}</td>
              <td class="nowrap" data-label="เลขประจำตัว"><strong>${escapeHtml(item.student_code)}</strong></td>
              <td data-label="ชื่อ-สกุล">${escapeHtml(item.full_name)}</td>
              <td data-label="รายละเอียด">
                <div>
                  ${escapeHtml(item.title)}
                  ${item.note ? `<div class="muted" style="font-size:0.8rem;">หมายเหตุ: ${escapeHtml(item.note)}</div>` : ""}
                  ${item.is_resolved && item.resolved_note ? `<div style="font-size:0.8rem; color:#166534;">✅ ${escapeHtml(item.resolved_note)}</div>` : ""}
                </div>
              </td>
              <td class="text-right nowrap" data-label="คะแนน / สถานะ">${scoreCol}</td>
              ${adminCell}
            </tr>`;
        })
        .join("")
    : `<tr><td colspan="${isAdmin ? 8 : 7}" class="empty-state">ไม่พบข้อมูลตามเงื่อนไขที่เลือก</td></tr>`;

  const shown = items.length.toLocaleString("th-TH");
  const totalStr = Number(behTimelineState.total || 0).toLocaleString("th-TH");
  $("beh-pagination-info").textContent = `แสดง ${shown} จากทั้งหมด ${totalStr} รายการ`;

  const loadMoreBtn = $("btn-beh-load-more");
  if (behTimelineState.hasMore) {
    const remaining = Math.min(behTimelineState.limit, behTimelineState.total - items.length);
    loadMoreBtn.textContent = `โหลดเพิ่มอีก ${remaining} รายการ`;
    loadMoreBtn.classList.remove("hidden");
  } else {
    loadMoreBtn.classList.add("hidden");
  }
}

async function loadBehaviorLogs(reset = true) {
  if (reset) {
    behTimelineState.offset = 0;
    behTimelineState.items = [];
  }
  const cls = $("beh-filter-class").value;
  const search = $("beh-filter-search").value.trim();
  const startDate = $("beh-filter-start").value;
  const endDate = $("beh-filter-end").value;
  const includeResolved = $("beh-filter-resolved").checked;

  const params = new URLSearchParams({
    item_type: behTimelineState.itemType,
    include_resolved: String(includeResolved),
    limit: String(behTimelineState.limit),
    offset: String(behTimelineState.offset),
  });
  if (cls) params.set("class_name", cls);
  if (search) params.set("search", search);
  if (startDate) params.set("start_date", startDate);
  if (endDate) params.set("end_date", endDate);

  const isAdmin = state.user?.role === "admin";
  if (reset) {
    $("beh-tbody").innerHTML = `<tr><td colspan="${isAdmin ? 8 : 7}" class="empty-state">กำลังโหลดข้อมูล...</td></tr>`;
  } else {
    $("btn-beh-load-more").disabled = true;
  }

  try {
    const data = await apiFetch(`/api/behaviors/timeline?${params.toString()}`);
    const counts = data.counts || { behavior: 0, absence: 0, all: 0 };
    $("beh-cnt-behavior").textContent = Number(counts.behavior || 0).toLocaleString("th-TH");
    $("beh-cnt-absence").textContent = Number(counts.absence || 0).toLocaleString("th-TH");
    $("beh-cnt-all").textContent = Number(counts.all || 0).toLocaleString("th-TH");

    const newItems = data.items || [];
    behTimelineState.items = reset ? newItems : [...behTimelineState.items, ...newItems];
    behTimelineState.total = Number(data.total || 0);
    behTimelineState.hasMore = Boolean(data.has_more);
    behTimelineState.offset = behTimelineState.items.length;

    renderBehaviorTimelineRows();
  } catch (err) {
    if (reset) {
      $("beh-tbody").innerHTML = `<tr><td colspan="${isAdmin ? 8 : 7}" class="empty-state">${escapeHtml(err.message)}</td></tr>`;
    }
    showToast(err.message, "error");
  } finally {
    $("btn-beh-load-more").disabled = false;
  }
}

document.querySelectorAll("[data-beh-tab]").forEach((btn) => {
  btn.addEventListener("click", () => {
    behTimelineState.userPickedTab = true;
    setBehaviorTabUI(btn.dataset.behTab);
    loadBehaviorLogs(true);
  });
});

$("beh-filter-class").addEventListener("change", () => loadBehaviorLogs(true));
$("beh-filter-start").addEventListener("change", () => loadBehaviorLogs(true));
$("beh-filter-end").addEventListener("change", () => loadBehaviorLogs(true));
$("beh-filter-resolved").addEventListener("change", () => loadBehaviorLogs(true));
$("btn-beh-refresh").addEventListener("click", () => loadBehaviorLogs(true));
$("btn-beh-load-more").addEventListener("click", () => loadBehaviorLogs(false));

$("beh-filter-search").addEventListener("input", () => {
  clearTimeout(window._behSearchTimer);
  window._behSearchTimer = setTimeout(() => {
    const q = $("beh-filter-search").value.trim();
    if (q && !behTimelineState.userPickedTab && behTimelineState.itemType === "behavior") {
      setBehaviorTabUI("all");
    } else if (!q && !behTimelineState.userPickedTab) {
      setBehaviorTabUI("behavior");
    }
    loadBehaviorLogs(true);
  }, 280);
});

$("btn-beh-clear-filters").addEventListener("click", () => {
  $("beh-filter-class").value = "";
  $("beh-filter-search").value = "";
  $("beh-filter-start").value = "";
  $("beh-filter-end").value = "";
  $("beh-filter-resolved").checked = false;
  behTimelineState.userPickedTab = false;
  setBehaviorTabUI("behavior");
  loadBehaviorLogs(true);
});

$("beh-tbody").addEventListener("click", async (e) => {
  const remBtn = e.target.closest(".btn-remediate-item");
  if (remBtn) {
    $("remediate-type").value = remBtn.dataset.type;
    $("remediate-id").value = remBtn.dataset.id;
    $("remediate-item-desc").textContent = remBtn.dataset.label;
    $("remediate-note").value =
      remBtn.dataset.type === "absence"
        ? "บำเพ็ญประโยชน์ชดเชยกิจกรรมแล้ว"
        : "บำเพ็ญประโยชน์แก้ไขพฤติกรรมแล้ว";
    openModal("modal-remediate");
    return;
  }

  const delBtn = e.target.closest(".btn-del-timeline");
  if (!delBtn) return;
  const isAbsence = delBtn.dataset.type === "absence";
  const msg = isAbsence
    ? "ยืนยันลบรายการ 'ไม่เข้าร่วม' ถาวร? (แนะนำใช้ปุ่ม 'แก้ไขแล้ว' สำหรับการบำเพ็ญประโยชน์ และใช้ 'ลบ' เฉพาะกรณีบันทึกผิดพลาด)"
    : "ยืนยันลบรายการพฤติกรรมนี้ถาวร?";
  if (!confirm(msg)) return;
  try {
    const endpoint = isAbsence
      ? `/api/attendance/${delBtn.dataset.id}`
      : `/api/behaviors/${delBtn.dataset.id}`;
    await apiFetch(endpoint, { method: "DELETE" });
    showToast("ลบรายการเรียบร้อยแล้ว", "success");
    loadBehaviorLogs(true);
  } catch (err) {
    showToast(err.message, "error");
  }
});

$("remediate-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const type = $("remediate-type").value;
  const id = $("remediate-id").value;
  const note = $("remediate-note").value.trim();
  try {
    const endpoint =
      type === "absence"
        ? `/api/attendance/${id}/remediate`
        : `/api/behaviors/${id}/clear`;
    const res = await apiFetch(endpoint, {
      method: "POST",
      body: JSON.stringify({ note }),
    });
    showToast(res.message, "success");
    closeModal("modal-remediate");
    loadBehaviorLogs(true);
  } catch (err) {
    showToast(err.message, "error");
  }
});

$("beh-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const opt = $("beh-rule").selectedOptions[0];
  try {
    const res = await apiFetch("/api/behaviors", {
      method: "POST",
      body: JSON.stringify({
        student_code: $("beh-student").value,
        record_date: $("beh-date").value || todayISO(),
        rule_id: opt ? Number(opt.value) : null,
        behavior_text: opt ? opt.dataset.title : "",
        points: Number($("beh-points").value),
        note: $("beh-note").value.trim() || null,
      }),
    });
    showToast(res.message || "บันทึกพฤติกรรมเรียบร้อย", "success");
    $("beh-note").value = "";
    loadBehaviorLogs();
  } catch (err) {
    showToast(err.message, "error");
  }
});

/* ============================================================================
   4. STATISTICS
   ============================================================================ */
function buildStatsQuery() {
  const params = new URLSearchParams();
  if ($("stats-class").value) params.set("class_name", $("stats-class").value);
  if ($("stats-activity").value) params.set("activity", $("stats-activity").value);
  if ($("stats-start").value) params.set("start_date", $("stats-start").value);
  if ($("stats-end").value) params.set("end_date", $("stats-end").value);
  return params.toString();
}

async function loadStats() {
  $("stats-tbody").innerHTML = `<tr><td colspan="10" class="empty-state">กำลังคำนวณสถิติ...</td></tr>`;
  try {
    const data = await apiFetch(`/api/reports/stats?${buildStatsQuery()}`);
    const rows = data.rows || [];
    $("stats-tbody").innerHTML = rows.length
      ? rows
          .map(
            (r) => `
          <tr>
            <td class="nowrap">${escapeHtml(r.class_name)}</td>
            <td class="nowrap">${escapeHtml(r.student_code)}</td>
            <td>${escapeHtml(r.full_name)}</td>
            <td class="text-right">${r.total_days}</td>
            <td class="text-right" style="color:var(--success);font-weight:600;">${r.present_count}</td>
            <td class="text-right" style="color:var(--danger);font-weight:600;">${r.absent_count}</td>
            <td class="text-right">${r.sick_count}</td>
            <td class="text-right">${r.personal_count}</td>
            <td class="text-right nowrap">
              <span class="badge ${Number(r.absent_percent) >= 20 ? "badge-red" : "badge-gray"}">${Number(r.absent_percent).toFixed(1)}%</span>
            </td>
            <td class="text-right nowrap">
              <span class="badge ${Number(r.behavior_points) < 0 ? "badge-red" : "badge-green"}">${r.behavior_points}</span>
            </td>
          </tr>`
          )
          .join("")
      : `<tr><td colspan="10" class="empty-state">ไม่พบข้อมูลตามเงื่อนไขที่เลือก</td></tr>`;
  } catch (err) {
    $("stats-tbody").innerHTML = `<tr><td colspan="10" class="empty-state">${escapeHtml(err.message)}</td></tr>`;
    showToast(err.message, "error");
  }
}

$("btn-stats-load").addEventListener("click", loadStats);
$("btn-export-stats").addEventListener("click", async () => {
  try {
    await downloadExcel(`/api/reports/export/excel?type=stats&${buildStatsQuery()}`, "student_stats.xlsx");
    showToast("ดาวน์โหลดไฟล์ Excel เรียบร้อย", "success");
  } catch (err) {
    showToast(err.message, "error");
  }
});

/* ============================================================================
   5. DAILY REPORT
   ============================================================================ */
async function loadDailyReport() {
  const dt = $("daily-date").value || todayISO();
  const act = $("daily-activity").value;
  const qs = `date=${encodeURIComponent(dt)}${act ? `&activity=${encodeURIComponent(act)}` : ""}`;
  $("daily-class-heading").textContent = `สรุปแยกตามห้องเรียน (ทั้งหมด) — วันที่ ${formatThaiDateLong(dt)}`;
  $("daily-class-tbody").innerHTML = `<tr><td colspan="9" class="empty-state">กำลังโหลดรายงาน...</td></tr>`;
  try {
    const data = await apiFetch(`/api/reports/daily?${qs}`);
    const s = data.summary || {};
    $("daily-summary-cards").innerHTML = `
      <div class="kpi-card kpi-green"><div class="kpi-label">เข้าร่วม</div><div class="kpi-value">${s.present || 0}</div></div>
      <div class="kpi-card kpi-red"><div class="kpi-label">ไม่เข้าร่วม</div><div class="kpi-value">${s.absent || 0}</div></div>
      <div class="kpi-card kpi-amber"><div class="kpi-label">ลาป่วย</div><div class="kpi-value">${s.sick || 0}</div></div>
      <div class="kpi-card kpi-blue"><div class="kpi-label">ลากิจ</div><div class="kpi-value">${s.personal || 0}</div></div>
    `;

    const completed = data.completed_classes || [];
    const pending = data.pending_classes || [];
    const compInfo = data.class_completion || {
      total_classes: completed.length + pending.length,
      completed_count: completed.length,
      pending_count: pending.length,
    };

    $("daily-completed-count").textContent = `${compInfo.completed_count}/${compInfo.total_classes} ห้อง`;
    $("daily-pending-count").textContent = `${compInfo.pending_count}/${compInfo.total_classes} ห้อง`;

    $("daily-completed-pills").innerHTML = completed.length
      ? completed
          .map(
            (c) =>
              `<span class="badge badge-green">${escapeHtml(c.class_name)} (${c.unique_students_checked}/${c.total_students} คน)</span>`
          )
          .join("")
      : `<span class="muted">ยังไม่มีห้องที่ดำเนินการในวันที่ ${formatThaiDate(dt)}</span>`;

    $("daily-pending-pills").innerHTML = pending.length
      ? pending
          .map((c) => `<span class="badge badge-red">${escapeHtml(c.class_name)} (${c.total_students} คน)</span>`)
          .join("")
      : `<span style="color:#166534; font-weight:600;">🎉 ดำเนินการครบทุกห้องเรียนแล้ว!</span>`;

    const allClassRows = [...completed, ...pending].sort((a, b) =>
      String(a.class_name).localeCompare(String(b.class_name), "th")
    );
    $("daily-class-tbody").innerHTML = allClassRows.length
      ? allClassRows
          .map(
            (r) => `
          <tr style="${r.is_completed ? "" : "background:#fef2f2;"}">
            <td class="nowrap"><strong>${escapeHtml(r.class_name)}</strong></td>
            <td class="nowrap">
              <span class="badge ${r.is_completed ? "badge-green" : "badge-red"}">
                ${r.is_completed ? "✅ ดำเนินการแล้ว" : "⏳ ยังไม่ได้ดำเนินการ"}
              </span>
            </td>
            <td class="text-right">${r.total_students}</td>
            <td>${r.activities ? escapeHtml(r.activities) : `<span class="muted">-</span>`}</td>
            <td class="text-right">${r.checked_count}</td>
            <td class="text-right" style="color:var(--success);font-weight:600;">${r.present}</td>
            <td class="text-right" style="color:var(--danger);font-weight:600;">${r.absent}</td>
            <td class="text-right">${r.sick}</td>
            <td class="text-right">${r.personal}</td>
          </tr>`
          )
          .join("")
      : `<tr><td colspan="9" class="empty-state">ไม่พบข้อมูลห้องเรียน</td></tr>`;

    const nonPresent = data.non_present_students || [];
    $("daily-absent-tbody").innerHTML = nonPresent.length
      ? nonPresent
          .map(
            (r) => `
          <tr>
            <td class="nowrap" data-label="ห้อง">${escapeHtml(r.class_name)}</td>
            <td class="nowrap" data-label="เลขประจำตัว"><strong>${escapeHtml(r.student_code)}</strong></td>
            <td data-label="ชื่อ-สกุล">${escapeHtml(r.full_name)}</td>
            <td data-label="กิจกรรม">${escapeHtml(r.activity)}</td>
            <td data-label="สถานะ">${statusBadge(r.status)}</td>
          </tr>`
          )
          .join("")
      : `<tr><td colspan="5" class="empty-state">ไม่มีนักเรียนขาดหรือลาในวันนี้</td></tr>`;
  } catch (err) {
    showToast(err.message, "error");
  }
}

$("btn-daily-load").addEventListener("click", loadDailyReport);
$("daily-date").addEventListener("change", loadDailyReport);
$("daily-activity").addEventListener("change", loadDailyReport);
$("btn-export-daily").addEventListener("click", async () => {
  const dt = $("daily-date").value || todayISO();
  const act = $("daily-activity").value;
  try {
    await downloadExcel(
      `/api/reports/export/excel?type=daily&date=${encodeURIComponent(dt)}${act ? `&activity=${encodeURIComponent(act)}` : ""}`,
      `daily_report_${dt}.xlsx`
    );
    showToast("ดาวน์โหลดไฟล์ Excel เรียบร้อย", "success");
  } catch (err) {
    showToast(err.message, "error");
  }
});

/* ============================================================================
   5.5 EXAM PERMISSIONS, 6-POINT CHECK, SPECIAL OVERRIDE & A4 QR PRINT
   ============================================================================ */
let examRowsCache = [];
let examSettingsCache = null;
let currentInspectIdx = -1;

function showIneligiblePopup(card) {
  $("ineligible-student-text").textContent = `${card.full_name} (${card.student_code} • ${card.class_name})`;
  $("ineligible-detail-box").innerHTML = `
    <div>สัดส่วนเข้าร่วมกิจกรรม: <strong>${Number(card.participation_percent).toFixed(2)}%</strong> (ไม่เข้าร่วม ${Number(card.absent_percent).toFixed(2)}%)</div>
    <div>เกณฑ์ขั้นต่ำที่กำหนด: <strong>≥ ${Number(card.min_participation_percent).toFixed(0)}%</strong></div>
    <div style="margin-top:0.4rem; font-size:0.86rem;">ไม่สามารถอนุมัติเข้าสอบได้ จนกว่าผู้ดูแลระบบ (Admin) จะอนุมัติสิทธิ์กรณีพิเศษหลังทำกิจกรรมชดเชย</div>
  `;
  openModal("modal-ineligible");
}

async function loadExamSettings() {
  try {
    const data = await apiFetch("/api/exam/settings");
    examSettingsCache = data.settings;
    $("exam-header-title").textContent = examSettingsCache.exam_title || "ระบบตรวจระเบียบและสิทธิ์เข้าห้องสอบ";
    const rangeText =
      examSettingsCache.start_date || examSettingsCache.end_date
        ? ` • ช่วงวันที่ ${examSettingsCache.start_date ? formatThaiDate(examSettingsCache.start_date) : "เริ่มต้น"} – ${examSettingsCache.end_date ? formatThaiDate(examSettingsCache.end_date) : "ปัจจุบัน"}`
        : "";
    const minPct = Number(examSettingsCache.min_participation_percent ?? 60);
    $("exam-rule-summary").textContent = `เกณฑ์เข้าร่วมขั้นต่ำ ≥ ${minPct}% (ไม่เข้าร่วมไม่เกิน ${(100 - minPct).toFixed(0)}%)${rangeText}`;
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function loadExamPermissions() {
  const cls = $("exam-filter-class").value;
  const st = $("exam-filter-status").value;
  const search = $("exam-search").value.trim();
  const params = new URLSearchParams();
  if (cls) params.set("class_name", cls);
  if (st) params.set("status", st);
  if (search) params.set("search", search);

  $("exam-tbody").innerHTML = `<tr><td colspan="7" class="empty-state">กำลังโหลดข้อมูลสิทธิ์เข้าสอบ...</td></tr>`;
  try {
    const data = await apiFetch(`/api/exam/permissions?${params.toString()}`);
    const s = data.summary || {};
    $("exam-kpi-total").textContent = s.total ?? 0;
    $("exam-kpi-permitted").textContent = s.permitted ?? 0;
    $("exam-kpi-pending").textContent = s.pending ?? 0;
    $("exam-kpi-blocked").textContent = (s.ineligible ?? 0) + (s.denied ?? 0);
    $("exam-kpi-override-sub").textContent = s.override_count ? `อนุมัติกรณีพิเศษแล้ว ${s.override_count} คน` : "ไม่ถึงเกณฑ์ 60%";

    const isAdmin = state.user?.role === "admin";
    examRowsCache = data.rows || [];
    $("exam-tbody").innerHTML = examRowsCache.length
      ? examRowsCache
          .map(
            (r, idx) => `
          <tr>
            <td class="nowrap" data-label="ห้อง">${escapeHtml(r.class_name)}</td>
            <td class="nowrap" data-label="เลขประจำตัว"><strong>${escapeHtml(r.student_code)}</strong></td>
            <td data-label="ชื่อ-สกุล">
              <div>
                <strong>${escapeHtml(r.full_name)}</strong>
                ${r.override_approved ? `<div class="muted" style="font-size:0.78rem;color:#92400e;">🔓 อนุมัติพิเศษ: ${escapeHtml(r.override_reason || "")}</div>` : ""}
              </div>
            </td>
            <td class="text-right nowrap" data-label="% เข้าร่วม">
              <span class="badge ${Number(r.participation_percent) >= Number(r.min_participation_percent) ? "badge-green" : r.override_approved ? "badge-amber" : "badge-red"}">
                ${Number(r.participation_percent).toFixed(1)}%
              </span>
            </td>
            <td data-label="ผลตรวจ 6 จุด">${renderChecksBadges(r.checks)}</td>
            <td class="nowrap" data-label="สถานะเข้าสอบ">${examStatusBadge(r.effective_status)}</td>
            <td class="text-center nowrap cell-actions" data-label="จัดการ">
              ${isAdmin ? `<button type="button" class="btn btn-primary btn-sm btn-inspect-open" data-idx="${idx}">ตรวจระเบียบ</button>` : ""}
              <a href="${examCardUrl(r.student_code)}" target="_blank" rel="noopener" class="btn btn-secondary btn-sm">บัตร QR</a>
            </td>
          </tr>`
          )
          .join("")
      : `<tr><td colspan="7" class="empty-state">ไม่พบรายชื่อตามเงื่อนไขที่เลือก</td></tr>`;
  } catch (err) {
    $("exam-tbody").innerHTML = `<tr><td colspan="7" class="empty-state">${escapeHtml(err.message)}</td></tr>`;
    showToast(err.message, "error");
  }
}

async function loadExamTab() {
  await loadExamSettings();
  await loadExamPermissions();
}

function renderInspectModal(idx, triggerPopup = true) {
  const card = examRowsCache[idx];
  if (!card) return;
  currentInspectIdx = idx;

  $("modal-inspect-title").textContent = `${card.full_name}`;
  $("inspect-sub").textContent = `เลขประจำตัว ${card.student_code} • ชั้น ${card.class_name} • เข้าร่วม ${Number(card.participation_percent).toFixed(2)}% (ไม่เข้าร่วม ${Number(card.absent_percent).toFixed(2)}%)`;
  $("inspect-student-code").value = card.student_code;
  $("inspect-note").value = card.note || "";
  $("inspect-card-link").href = examCardUrl(card.student_code);

  const banner = $("inspect-activity-banner");
  if (!card.is_activity_eligible) {
    banner.innerHTML = `
      <div class="ineligible-box" style="margin:0; text-align:left;">
        <strong>⛔ ไม่มีสิทธิ์สอบ (กิจกรรมไม่ถึง ${Number(card.min_participation_percent).toFixed(0)}%)</strong>
        <div style="font-size:0.86rem;">เข้าร่วม ${Number(card.participation_percent).toFixed(2)}% — ต้องให้ Admin กด "อนุมัติสิทธิ์สอบกรณีพิเศษ" ก่อนจึงจะอนุญาตเข้าห้องสอบได้</div>
      </div>`;
  } else if (card.override_approved) {
    banner.innerHTML = `
      <div style="background:#fffbeb; border:1px solid #fcd34d; border-radius:10px; padding:0.7rem 0.9rem; color:#92400e; font-size:0.88rem;">
        <strong>🔓 ได้รับอนุมัติสิทธิ์สอบกรณีพิเศษ</strong> โดย ${escapeHtml(card.override_approver_name || "Admin")}<br/>
        เหตุผล: ${escapeHtml(card.override_reason || "-")}
      </div>`;
  } else {
    banner.innerHTML = `
      <div style="background:#f0fdf4; border:1px solid #86efac; border-radius:10px; padding:0.65rem 0.9rem; color:#166534; font-size:0.88rem;">
        <strong>✅ ผ่านเกณฑ์กิจกรรม (${Number(card.participation_percent).toFixed(2)}% ≥ ${Number(card.min_participation_percent).toFixed(0)}%)</strong>
        ${card.approver_name ? ` • ตรวจล่าสุดโดย ${escapeHtml(card.approver_name)} (${formatThaiDateTime(card.approved_at)})` : ""}
      </div>`;
  }

  const c = card.checks || {};
  $("inspect-checks-grid").innerHTML = GROOMING_POINTS.map((p) => {
    const checked = Boolean(c[p.key]);
    return `
      <label class="check-toggle ${checked ? "checked" : ""}">
        <input type="checkbox" name="chk-${p.key}" data-key="${p.key}" ${checked ? "checked" : ""} />
        <span>${p.label}</span>
      </label>`;
  }).join("");

  $("btn-inspect-all-permit").disabled = !card.is_activity_eligible;
  $("btn-inspect-prev").disabled = idx <= 0;
  $("btn-inspect-next").disabled = idx >= examRowsCache.length - 1;

  if (state.user?.role === "admin") {
    $("inspect-admin-override-bar").classList.remove("hidden");
    $("btn-open-override").textContent = card.override_approved
      ? "🔓 แก้ไข / ยกเลิกการอนุมัติกรณีพิเศษ (Admin)"
      : "🔓 อนุมัติสิทธิ์สอบกรณีพิเศษ (Admin — ผ่านการชดเชยกิจกรรม)";
  }

  openModal("modal-inspect");
  if (triggerPopup && !card.is_activity_eligible) {
    showIneligiblePopup(card);
  }
}

$("inspect-checks-grid").addEventListener("change", (e) => {
  const input = e.target.closest("input[type='checkbox']");
  if (!input) return;
  input.closest(".check-toggle").classList.toggle("checked", input.checked);
});

function readInspectChecks() {
  const out = {};
  GROOMING_POINTS.forEach((p) => {
    const inp = $("inspect-checks-grid").querySelector(`input[data-key="${p.key}"]`);
    out[p.key] = Boolean(inp && inp.checked);
  });
  return out;
}

async function submitInspection(status, checkAll = false) {
  const code = $("inspect-student-code").value;
  const checks = checkAll
    ? { hair: true, shirt: true, pants: true, shoes: true, belt: true, nails: true }
    : readInspectChecks();
  try {
    const res = await apiFetch(`/api/exam/permissions/${encodeURIComponent(code)}`, {
      method: "PUT",
      body: JSON.stringify({
        checks,
        status,
        note: $("inspect-note").value.trim() || null,
      }),
    });
    showToast(res.message, "success");
    await loadExamPermissions();
    const newIdx = examRowsCache.findIndex((r) => r.student_code === code);
    if (newIdx >= 0) renderInspectModal(newIdx, false);
    else closeModal("modal-inspect");
  } catch (err) {
    showToast(err.message, "error");
  }
}

$("btn-inspect-all-permit").addEventListener("click", () => submitInspection("permitted", true));
$("btn-inspect-save-pending").addEventListener("click", () => submitInspection("pending", false));
$("btn-inspect-deny").addEventListener("click", () => submitInspection("denied", false));
$("btn-inspect-prev").addEventListener("click", () => {
  if (currentInspectIdx > 0) renderInspectModal(currentInspectIdx - 1, true);
});
$("btn-inspect-next").addEventListener("click", () => {
  if (currentInspectIdx < examRowsCache.length - 1) renderInspectModal(currentInspectIdx + 1, true);
});

$("exam-tbody").addEventListener("click", (e) => {
  const btn = e.target.closest(".btn-inspect-open");
  if (!btn) return;
  if (state.user?.role !== "admin") {
    showToast("เฉพาะผู้ดูแลระบบ (Admin) เท่านั้นที่บันทึกผลตรวจอนุญาตเข้าสอบได้", "error");
    return;
  }
  renderInspectModal(Number(btn.dataset.idx), true);
});

$("btn-open-override").addEventListener("click", () => {
  const card = examRowsCache[currentInspectIdx];
  if (!card) return;
  $("override-student-code").value = card.student_code;
  $("override-student-label").textContent = `${card.full_name} (${card.student_code} • ${card.class_name}) — เข้าร่วมปัจจุบัน ${Number(card.participation_percent).toFixed(2)}%`;
  $("override-reason").value = card.override_reason || "";
  $("btn-override-revoke").classList.toggle("hidden", !card.override_approved);
  openModal("modal-override");
});

$("override-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const code = $("override-student-code").value;
  try {
    const res = await apiFetch(`/api/exam/permissions/${encodeURIComponent(code)}/override`, {
      method: "POST",
      body: JSON.stringify({ approve: true, reason: $("override-reason").value.trim() }),
    });
    showToast(res.message, "success");
    closeModal("modal-override");
    await loadExamPermissions();
    const newIdx = examRowsCache.findIndex((r) => r.student_code === code);
    if (newIdx >= 0) renderInspectModal(newIdx, false);
  } catch (err) {
    showToast(err.message, "error");
  }
});

$("btn-override-revoke").addEventListener("click", async () => {
  const code = $("override-student-code").value;
  if (!confirm("ยืนยันยกเลิกการอนุมัติสิทธิ์สอบกรณีพิเศษ?")) return;
  try {
    const res = await apiFetch(`/api/exam/permissions/${encodeURIComponent(code)}/override`, {
      method: "POST",
      body: JSON.stringify({ approve: false, reason: "" }),
    });
    showToast(res.message, "info");
    closeModal("modal-override");
    await loadExamPermissions();
    const newIdx = examRowsCache.findIndex((r) => r.student_code === code);
    if (newIdx >= 0) renderInspectModal(newIdx, false);
  } catch (err) {
    showToast(err.message, "error");
  }
});

$("exam-filter-class").addEventListener("change", loadExamPermissions);
$("exam-filter-status").addEventListener("change", loadExamPermissions);
$("exam-search").addEventListener("input", () => {
  clearTimeout(window._examSearchTimer);
  window._examSearchTimer = setTimeout(loadExamPermissions, 250);
});

$("btn-export-exam").addEventListener("click", async () => {
  const cls = $("exam-filter-class").value;
  const qs = cls ? `&class_name=${encodeURIComponent(cls)}` : "";
  try {
    await downloadExcel(`/api/reports/export/excel?type=exam${qs}`, "exam_permissions.xlsx");
    showToast("ดาวน์โหลดไฟล์สิทธิ์เข้าสอบเรียบร้อย", "success");
  } catch (err) {
    showToast(err.message, "error");
  }
});

$("btn-exam-settings").addEventListener("click", () => {
  const cfg = examSettingsCache || {};
  $("cfg-exam-title").value = cfg.exam_title || "สอบปลายภาคเรียน ปีการศึกษา 2569";
  $("cfg-min-pct").value = cfg.min_participation_percent ?? 60;
  $("cfg-start-date").value = cfg.start_date || "";
  $("cfg-end-date").value = cfg.end_date || "";
  $("cfg-activity").value = cfg.activity_filter || "";
  openModal("modal-exam-settings");
});

$("exam-settings-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const sDate = $("cfg-start-date").value;
  const eDate = $("cfg-end-date").value;
  try {
    const res = await apiFetch("/api/exam/settings", {
      method: "PATCH",
      body: JSON.stringify({
        exam_title: $("cfg-exam-title").value.trim(),
        min_participation_percent: Number($("cfg-min-pct").value),
        start_date: sDate || null,
        end_date: eDate || null,
        clear_dates: !sDate && !eDate,
        activity_filter: $("cfg-activity").value,
      }),
    });
    showToast(res.message, "success");
    closeModal("modal-exam-settings");
    await loadExamTab();
  } catch (err) {
    showToast(err.message, "error");
  }
});

$("btn-exam-reset").addEventListener("click", async () => {
  if (!confirm("ยืนยันรีเซ็ตผลตรวจระเบียบ 6 จุดและการอนุมัติทั้งหมดเพื่อเริ่มรอบการสอบใหม่?")) return;
  try {
    const res = await apiFetch("/api/exam/reset", { method: "POST" });
    showToast(res.message, "success");
    await loadExamPermissions();
  } catch (err) {
    showToast(err.message, "error");
  }
});

/* Subview switcher: Exam List vs Print A4 QR Cards (lazy-rendered!) */
async function renderPrintA4Cards() {
  const cls = $("exam-print-class").value;
  const grid = $("exam-a4-grid");
  grid.innerHTML = `<div class="empty-state">กำลังสร้างบัตร QR Code...</div>`;
  try {
    const qs = cls ? `?class_name=${encodeURIComponent(cls)}` : "";
    const data = await apiFetch(`/api/exam/permissions${qs}`);
    const rows = data.rows || [];
    const title = examSettingsCache?.exam_title || "บัตรอนุญาตเข้าห้องสอบ";
    grid.innerHTML = rows.length
      ? rows
          .map((r) => {
            const url = examCardUrl(r.student_code);
            const qrSrc = buildQrDataUrl(url);
            return `
              <div class="qr-print-card">
                <div style="font-size:0.78rem; font-weight:700; color:var(--primary-dark);">โรงเรียนเทพอุดมวิทยา</div>
                <div style="font-size:0.78rem; color:var(--text-muted);">${escapeHtml(title)}</div>
                ${qrSrc ? `<img src="${qrSrc}" alt="QR บัตรเข้าสอบ ${escapeHtml(r.student_code)}" />` : ""}
                <div style="font-weight:700; font-size:0.98rem;">${escapeHtml(r.full_name)}</div>
                <div style="font-size:0.86rem;">เลขประจำตัว <strong>${escapeHtml(r.student_code)}</strong> • ชั้น <strong>${escapeHtml(r.class_name)}</strong></div>
                <div style="font-size:0.75rem; color:var(--text-muted);">สแกน QR Code เพื่อตรวจสอบสิทธิ์และผลตรวจระเบียบ</div>
              </div>`;
          })
          .join("")
      : `<div class="empty-state">ไม่พบนักเรียนในห้องที่เลือก</div>`;
  } catch (err) {
    grid.innerHTML = `<div class="empty-state">${escapeHtml(err.message)}</div>`;
  }
}

$("subtab-exam-list").addEventListener("click", () => {
  $("subtab-exam-list").classList.add("active");
  $("subtab-exam-print").classList.remove("active");
  $("exam-view-list").classList.remove("hidden");
  $("exam-view-print").classList.add("hidden");
});

$("subtab-exam-print").addEventListener("click", () => {
  $("subtab-exam-print").classList.add("active");
  $("subtab-exam-list").classList.remove("active");
  $("exam-view-print").classList.remove("hidden");
  $("exam-view-list").classList.add("hidden");
  renderPrintA4Cards();
});

$("exam-print-class").addEventListener("change", renderPrintA4Cards);
$("btn-print-qr-a4").addEventListener("click", () => window.print());

/* ============================================================================
   6. ADMIN — STUDENTS & 4-DIGIT PIN MANAGEMENT
   ============================================================================ */
async function loadStudentsAdmin() {
  const cls = $("stu-filter-class").value;
  const search = $("stu-search").value.trim();
  const params = new URLSearchParams({ include_inactive: "true" });
  if (cls) params.set("class_name", cls);
  if (search) params.set("search", search);

  try {
    const data = await apiFetch(`/api/students?${params.toString()}`);
    state.studentsCache = data.students || [];
    $("stu-tbody").innerHTML = state.studentsCache.length
      ? state.studentsCache
          .map(
            (s) => `
          <tr>
            <td class="nowrap" data-label="ห้อง">${escapeHtml(s.class_name)}</td>
            <td class="nowrap" data-label="เลขประจำตัว"><strong>${escapeHtml(s.student_code)}</strong></td>
            <td data-label="ชื่อ-สกุล"><strong>${escapeHtml(s.full_name)}</strong></td>
            <td class="nowrap" data-label="รหัสยืนยัน 4 หลัก"><span class="pin-code">${escapeHtml(s.verify_code || "----")}</span></td>
            <td data-label="สถานะ"><span class="badge ${s.is_active ? "badge-green" : "badge-gray"}">${s.is_active ? "กำลังศึกษา" : "ปิดใช้งาน"}</span></td>
            <td class="text-center nowrap cell-actions" data-label="จัดการ">
              <button type="button" class="btn btn-secondary btn-sm btn-edit-stu" data-code="${escapeHtml(s.student_code)}">แก้ไข</button>
              <button type="button" class="btn btn-secondary btn-sm btn-reset-pin" data-code="${escapeHtml(s.student_code)}">สุ่ม PIN</button>
              <button type="button" class="btn btn-secondary btn-sm btn-toggle-stu" data-code="${escapeHtml(s.student_code)}" data-active="${s.is_active}">${s.is_active ? "ปิด" : "เปิด"}</button>
            </td>
          </tr>`
          )
          .join("")
      : `<tr><td colspan="6" class="empty-state">ไม่พบข้อมูลนักเรียน</td></tr>`;
  } catch (err) {
    showToast(err.message, "error");
  }
}

$("stu-filter-class").addEventListener("change", loadStudentsAdmin);
$("stu-search").addEventListener("input", () => {
  clearTimeout(window._stuSearchTimer);
  window._stuSearchTimer = setTimeout(loadStudentsAdmin, 250);
});

$("btn-open-add-student").addEventListener("click", () => {
  $("stu-mode").value = "create";
  $("modal-student-title").textContent = "เพิ่มนักเรียนใหม่";
  $("stu-code").value = "";
  $("stu-code").readOnly = false;
  $("stu-name").value = "";
  $("stu-class").value = $("stu-filter-class").value || "ม.1/1";
  $("stu-pin").value = "";
  openModal("modal-student");
});

$("stu-tbody").addEventListener("click", async (e) => {
  const editBtn = e.target.closest(".btn-edit-stu");
  if (editBtn) {
    const s = state.studentsCache.find((x) => x.student_code === editBtn.dataset.code);
    if (!s) return;
    $("stu-mode").value = "edit";
    $("modal-student-title").textContent = `แก้ไขข้อมูลนักเรียน (${s.student_code})`;
    $("stu-code").value = s.student_code;
    $("stu-code").readOnly = true;
    $("stu-name").value = s.full_name;
    $("stu-class").value = s.class_name;
    $("stu-pin").value = s.verify_code || "";
    openModal("modal-student");
    return;
  }

  const pinBtn = e.target.closest(".btn-reset-pin");
  if (pinBtn) {
    if (!confirm(`ยืนยันสุ่มรหัสยืนยัน 4 หลักใหม่ให้รหัส ${pinBtn.dataset.code}?`)) return;
    try {
      const res = await apiFetch(`/api/students/${encodeURIComponent(pinBtn.dataset.code)}/reset-pin`, { method: "POST" });
      showToast(res.message, "success");
      loadStudentsAdmin();
    } catch (err) {
      showToast(err.message, "error");
    }
    return;
  }

  const toggleBtn = e.target.closest(".btn-toggle-stu");
  if (toggleBtn) {
    const isActive = toggleBtn.dataset.active === "true";
    try {
      await apiFetch(`/api/students/${encodeURIComponent(toggleBtn.dataset.code)}`, {
        method: "PATCH",
        body: JSON.stringify({ is_active: !isActive }),
      });
      showToast("เปลี่ยนสถานะนักเรียนเรียบร้อย", "success");
      loadStudentsAdmin();
    } catch (err) {
      showToast(err.message, "error");
    }
  }
});

$("student-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const mode = $("stu-mode").value;
  const code = $("stu-code").value.trim();
  const payload = {
    full_name: $("stu-name").value.trim(),
    class_name: $("stu-class").value.trim(),
  };
  const pin = $("stu-pin").value.trim();
  if (pin) payload.verify_code = pin;

  try {
    if (mode === "create") {
      const res = await apiFetch("/api/students", {
        method: "POST",
        body: JSON.stringify({ student_code: code, ...payload }),
      });
      showToast(res.message, "success");
    } else {
      const res = await apiFetch(`/api/students/${encodeURIComponent(code)}`, {
        method: "PATCH",
        body: JSON.stringify(payload),
      });
      showToast(res.message, "success");
    }
    closeModal("modal-student");
    loadStudentsAdmin();
  } catch (err) {
    showToast(err.message, "error");
  }
});

$("btn-export-pins").addEventListener("click", async () => {
  const cls = $("stu-filter-class").value;
  const qs = cls ? `&class_name=${encodeURIComponent(cls)}` : "";
  try {
    await downloadExcel(`/api/reports/export/excel?type=pins${qs}`, "parent_pins.xlsx");
    showToast("ดาวน์โหลดไฟล์รหัสยืนยัน 4 หลักเรียบร้อย", "success");
  } catch (err) {
    showToast(err.message, "error");
  }
});

/* Subview: Print A4 Student PIN Cut-out Cards by Classroom */
function reportPortalUrl(studentCode, verifyCode = "") {
  const url = new URL("./report.html", window.location.href);
  url.searchParams.set("code", studentCode);
  if (verifyCode) url.searchParams.set("pin", verifyCode);
  return url.toString();
}

async function renderStudentPinA4Cards() {
  const cls = $("stu-print-class").value;
  const layout = $("stu-print-layout").value || "8";
  const container = $("stu-pin-a4-container");
  container.innerHTML = `<div class="empty-state">กำลังสร้างบัตรรหัสผู้ปกครอง (A4)...</div>`;

  try {
    const params = new URLSearchParams({ include_inactive: "false" });
    if (cls) params.set("class_name", cls);
    const data = await apiFetch(`/api/students?${params.toString()}`);
    const list = data.students || [];

    if (!list.length) {
      container.innerHTML = `<div class="empty-state">ไม่พบรายชื่อนักเรียนที่กำลังศึกษาในห้องนี้</div>`;
      return;
    }

    // Group students by classroom so printing "ทุกห้องเรียน" cleanly page-breaks per class
    const grouped = new Map();
    list.forEach((s) => {
      if (!grouped.has(s.class_name)) grouped.set(s.class_name, []);
      grouped.get(s.class_name).push(s);
    });

    const layoutCls = layout === "6" ? "layout-6" : "layout-8";
    const sectionsHtml = [];
    grouped.forEach((stuList, className) => {
      const cardsHtml = stuList
        .map((s) => {
          const qrSrc = buildQrDataUrl(reportPortalUrl(s.student_code, s.verify_code || ""));
          return `
            <div class="pin-cut-card">
              <div>
                <div class="pin-card-school">โรงเรียนเทพอุดมวิทยา • งานกิจการนักเรียน</div>
                <div class="pin-card-name">${escapeHtml(s.full_name)}</div>
                <div class="pin-card-class">ชั้น ${escapeHtml(s.class_name)} • บัตรแจ้งรหัสตรวจสอบสถิติผู้ปกครอง</div>
                <div class="pin-card-creds">
                  <div class="pin-cred-box">
                    <div class="pin-cred-label">เลขประจำตัว</div>
                    <div class="pin-cred-val">${escapeHtml(s.student_code)}</div>
                  </div>
                  <div class="pin-cred-box pin-highlight">
                    <div class="pin-cred-label">รหัสยืนยัน 4 หลัก</div>
                    <div class="pin-cred-val">${escapeHtml(s.verify_code || "----")}</div>
                  </div>
                </div>
              </div>
              <div class="pin-card-qr">
                ${qrSrc ? `<img src="${qrSrc}" alt="QR ตรวจสอบสถิติ ${escapeHtml(s.student_code)}" />` : ""}
                <span>สแกนตรวจสถิติ<br/>และสิทธิ์เข้าสอบ</span>
              </div>
              <div class="pin-card-foot">
                <span>✂️ ตัดตามเส้นประ • โปรดเก็บรักษา QR และรหัส 4 หลักเป็นความลับ</span>
                <span>ปีการศึกษา 2569</span>
              </div>
            </div>`;
        })
        .join("");

      sectionsHtml.push(`
        <div class="pin-class-section">
          <div class="pin-class-heading">
            <span>บัตรแจ้งรหัสผู้ปกครอง — ชั้น ${escapeHtml(className)}</span>
            <span style="font-size:0.84rem; font-weight:500;">จำนวน ${stuList.length} คน</span>
          </div>
          <div class="pin-a4-grid ${layoutCls}">${cardsHtml}</div>
        </div>`);
    });

    container.innerHTML = sectionsHtml.join("");
  } catch (err) {
    container.innerHTML = `<div class="empty-state">${escapeHtml(err.message)}</div>`;
    showToast(err.message, "error");
  }
}

$("btn-open-print-pins").addEventListener("click", () => {
  $("stu-print-class").value = $("stu-filter-class").value || "";
  $("stu-view-list").classList.add("hidden");
  $("stu-view-print").classList.remove("hidden");
  renderStudentPinA4Cards();
});

$("btn-back-stu-list").addEventListener("click", () => {
  $("stu-view-print").classList.add("hidden");
  $("stu-view-list").classList.remove("hidden");
});

$("stu-print-class").addEventListener("change", renderStudentPinA4Cards);
$("stu-print-layout").addEventListener("change", renderStudentPinA4Cards);
$("btn-print-pins-a4").addEventListener("click", () => window.print());

/* ============================================================================
   7. ADMIN — USERS / TEACHERS MANAGEMENT
   ============================================================================ */
let usersCache = [];

async function loadUsersAdmin() {
  try {
    const data = await apiFetch("/api/users");
    usersCache = data.users || [];
    $("user-tbody").innerHTML = usersCache
      .map(
        (u) => `
      <tr>
        <td class="nowrap" data-label="ชื่อผู้ใช้"><strong>${escapeHtml(u.username)}</strong></td>
        <td data-label="ชื่อ-สกุล">${escapeHtml(u.full_name)}</td>
        <td data-label="สิทธิ์"><span class="badge ${u.role === "admin" ? "badge-blue" : "badge-green"}">${u.role === "admin" ? "Admin" : "ครูผู้สอน"}</span></td>
        <td data-label="สถานะ"><span class="badge ${u.is_active ? "badge-green" : "badge-gray"}">${u.is_active ? "ใช้งานอยู่" : "ระงับ"}</span></td>
        <td class="text-center nowrap cell-actions" data-label="จัดการ">
          <button type="button" class="btn btn-secondary btn-sm btn-edit-usr" data-id="${u.id}">แก้ไข / รีเซ็ตรหัส</button>
          ${
            u.id !== state.user?.id
              ? `<button type="button" class="btn btn-secondary btn-sm btn-toggle-usr" data-id="${u.id}" data-active="${u.is_active}">${u.is_active ? "ระงับ" : "เปิดใช้"}</button>`
              : ""
          }
        </td>
      </tr>`
      )
      .join("");
  } catch (err) {
    showToast(err.message, "error");
  }
}

$("btn-open-add-user").addEventListener("click", () => {
  $("usr-id").value = "";
  $("modal-user-title").textContent = "เพิ่มบัญชีครู / Admin ใหม่";
  $("usr-username").value = "";
  $("usr-username").readOnly = false;
  $("usr-fullname").value = "";
  $("usr-role").value = "teacher";
  $("usr-password").value = "";
  $("usr-password").required = true;
  $("usr-password-label").textContent = "รหัสผ่าน (อย่างน้อย 6 ตัวอักษร)";
  openModal("modal-user");
});

$("user-tbody").addEventListener("click", async (e) => {
  const editBtn = e.target.closest(".btn-edit-usr");
  if (editBtn) {
    const u = usersCache.find((x) => String(x.id) === editBtn.dataset.id);
    if (!u) return;
    $("usr-id").value = u.id;
    $("modal-user-title").textContent = `แก้ไขบัญชี: ${u.username}`;
    $("usr-username").value = u.username;
    $("usr-username").readOnly = true;
    $("usr-fullname").value = u.full_name;
    $("usr-role").value = u.role;
    $("usr-password").value = "";
    $("usr-password").required = false;
    $("usr-password-label").textContent = "ตั้งรหัสผ่านใหม่ (เว้นว่างหากไม่เปลี่ยน)";
    openModal("modal-user");
    return;
  }

  const toggleBtn = e.target.closest(".btn-toggle-usr");
  if (toggleBtn) {
    const isActive = toggleBtn.dataset.active === "true";
    try {
      await apiFetch(`/api/users/${toggleBtn.dataset.id}`, {
        method: "PATCH",
        body: JSON.stringify({ is_active: !isActive }),
      });
      showToast("อัปเดตสถานะบัญชีเรียบร้อย", "success");
      loadUsersAdmin();
    } catch (err) {
      showToast(err.message, "error");
    }
  }
});

$("user-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const id = $("usr-id").value;
  try {
    if (!id) {
      const res = await apiFetch("/api/users", {
        method: "POST",
        body: JSON.stringify({
          username: $("usr-username").value.trim().toLowerCase(),
          full_name: $("usr-fullname").value.trim(),
          role: $("usr-role").value,
          password: $("usr-password").value,
        }),
      });
      showToast(res.message, "success");
    } else {
      const payload = {
        full_name: $("usr-fullname").value.trim(),
        role: $("usr-role").value,
      };
      if ($("usr-password").value) payload.new_password = $("usr-password").value;
      const res = await apiFetch(`/api/users/${id}`, {
        method: "PATCH",
        body: JSON.stringify(payload),
      });
      showToast(res.message, "success");
    }
    closeModal("modal-user");
    loadUsersAdmin();
  } catch (err) {
    showToast(err.message, "error");
  }
});

/* ============================================================================
   8. AUTH EVENTS & BOOTSTRAP
   ============================================================================ */
$("login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const errEl = $("login-error");
  const btn = $("login-submit");
  errEl.classList.add("hidden");
  btn.disabled = true;

  try {
    const data = await apiFetch("/api/auth/login", {
      method: "POST",
      noAuth: true,
      body: JSON.stringify({
        username: $("login-username").value.trim(),
        password: $("login-password").value,
      }),
    });
    setToken(data.token);
    await initAuthenticatedApp(data.user);
    showToast(`ยินดีต้อนรับ ${data.user.full_name}`, "success");
  } catch (err) {
    errEl.textContent = err.message;
    errEl.classList.remove("hidden");
  } finally {
    btn.disabled = false;
  }
});

$("btn-logout").addEventListener("click", () => {
  setToken("");
  showLoginView();
  showToast("ออกจากระบบแล้ว", "info");
});

$("btn-change-pw").addEventListener("click", () => {
  $("pw-current").value = "";
  $("pw-new").value = "";
  openModal("modal-password");
});

$("pw-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    const res = await apiFetch("/api/auth/change-password", {
      method: "POST",
      body: JSON.stringify({
        current_password: $("pw-current").value,
        new_password: $("pw-new").value,
      }),
    });
    showToast(res.message, "success");
    closeModal("modal-password");
  } catch (err) {
    showToast(err.message, "error");
  }
});

$("btn-refresh-dash").addEventListener("click", loadDashboard);

document.querySelectorAll(".nav-btn").forEach((btn) => {
  btn.addEventListener("click", () => switchTab(btn.dataset.tab));
});

window.addEventListener("tuv:unauthorized", () => {
  showLoginView();
  showToast("เซสชันหมดอายุ กรุณาเข้าสู่ระบบอีกครั้ง", "error");
});

async function initAuthenticatedApp(user) {
  showAppView(user);
  const today = todayISO();
  $("att-date").value = today;
  $("beh-date").value = today;
  $("daily-date").value = today;
  populateClassSelects();
  await Promise.all([loadDashboard(), loadBehaviorRules()]);
}

(async function boot() {
  const token = getToken();
  if (!token) {
    showLoginView();
    return;
  }
  try {
    const data = await apiFetch("/api/auth/me");
    await initAuthenticatedApp(data.user);
  } catch {
    setToken("");
    showLoginView();
  }
})();
