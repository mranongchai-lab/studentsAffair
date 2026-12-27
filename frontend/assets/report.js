import {
  apiFetch,
  escapeHtml,
  examCardUrl,
  examStatusBadge,
  formatThaiDate,
  renderChecksBadges,
  statusBadge,
} from "./api.js";

const $ = (id) => document.getElementById(id);
let allAttendance = [];

$("btn-close-ineligible").addEventListener("click", () => {
  $("modal-ineligible").classList.remove("open");
});

function renderAttendanceRows(filterActivity = "") {
  const rows = filterActivity
    ? allAttendance.filter((r) => r.activity === filterActivity)
    : allAttendance;

  $("res-att-tbody").innerHTML = rows.length
    ? rows
        .map(
          (r) => `
        <tr>
          <td>
            <div style="font-weight: 600;">${formatThaiDate(r.record_date)}</div>
            <div class="muted" style="font-size: 0.82rem;">${escapeHtml(r.activity)}</div>
          </td>
          <td class="text-center nowrap">${statusBadge(r.status)}</td>
        </tr>`
        )
        .join("")
    : `<tr><td colspan="2" class="empty-state">ไม่พบข้อมูลเช็คชื่อตามกิจกรรมที่เลือก</td></tr>`;
}

$("res-activity-filter").addEventListener("change", (e) => {
  renderAttendanceRows(e.target.value);
});

$("btn-print-report").addEventListener("click", () => window.print());

async function runParentSearch(studentCode, verifyCode) {
  const errEl = $("p-error");
  const btn = $("p-submit-btn");
  errEl.classList.add("hidden");
  btn.disabled = true;
  btn.textContent = "กำลังค้นหา...";

  try {
    const data = await apiFetch("/api/public/parent-report", {
      method: "POST",
      noAuth: true,
      body: JSON.stringify({
        student_code: studentCode.trim(),
        verify_code: verifyCode.trim(),
      }),
    });

    const stu = data.student;
    const att = data.attendance_summary;
    const beh = data.behavior_summary;

    $("res-student-name").textContent = stu.full_name;
    $("res-student-meta").textContent = `เลขประจำตัว ${stu.student_code} • ชั้น ${stu.class_name} • เช็คชื่อสะสมทั้งหมด ${att.total} ครั้ง`;

    $("res-present").textContent = att.present;
    $("res-absent").textContent = att.absent;
    $("res-absent-pct").textContent = `ร้อยละ ${Number(att.absent_percent).toFixed(2)}%`;
    $("res-sick").textContent = att.sick;
    $("res-personal").textContent = att.personal;

    const pts = Number(beh.total_points || 0);
    const banner = $("res-behavior-banner");
    banner.classList.remove("good", "warn");
    if (pts < 0) {
      banner.classList.add("warn");
      $("res-behavior-desc").textContent = `พบประวัติพฤติกรรม ${beh.count} รายการ กรุณาติดตามร่วมกับครูประจำชั้น`;
    } else {
      banner.classList.add("good");
      $("res-behavior-desc").textContent =
        pts > 0 ? "ยอดเยี่ยม! มีคะแนนพฤติกรรมเชิงบวกสะสม" : "เยี่ยมมาก! ไม่พบประวัติการทำผิดระเบียบ";
    }
    $("res-behavior-points").textContent = pts > 0 ? `+${pts}` : String(pts);

    // Exam Eligibility + 6-Point Grooming + Popup when < 60%
    const exam = data.exam;
    if (exam) {
      $("res-exam-card").classList.remove("hidden");
      $("res-exam-title").textContent = exam.exam_title || "สิทธิ์เข้าห้องสอบและผลตรวจระเบียบ 6 จุด";
      $("res-exam-sub").textContent =
        `สัดส่วนเข้าร่วมกิจกรรม ${Number(exam.participation_percent).toFixed(2)}% (เกณฑ์ขั้นต่ำ ≥ ${Number(exam.min_participation_percent).toFixed(0)}%)`;
      $("res-exam-badge").innerHTML = examStatusBadge(exam.effective_status);
      $("res-exam-card-link").href = examCardUrl(stu.student_code);
      $("res-exam-checks").innerHTML = renderChecksBadges(exam.checks);

      const ovEl = $("res-exam-override");
      if (exam.override_approved) {
        ovEl.classList.remove("hidden");
        ovEl.textContent = `🔓 ได้รับอนุมัติสิทธิ์สอบกรณีพิเศษ: ${exam.override_reason || "-"}`;
      } else {
        ovEl.classList.add("hidden");
      }

      if (exam.effective_status === "ineligible") {
        $("ineligible-student-text").textContent = `${stu.full_name} (${stu.student_code} • ${stu.class_name})`;
        $("ineligible-detail-box").innerHTML = `
          <div>สัดส่วนเข้าร่วมกิจกรรม: <strong>${Number(exam.participation_percent).toFixed(2)}%</strong> (ไม่เข้าร่วม ${Number(exam.absent_percent).toFixed(2)}%)</div>
          <div>เกณฑ์ขั้นต่ำที่กำหนด: <strong>≥ ${Number(exam.min_participation_percent).toFixed(0)}%</strong></div>
          <div style="margin-top:0.45rem; font-size:0.88rem;">กรุณาติดต่อครูประจำชั้นหรือกลุ่มงานกิจการนักเรียนเพื่อทำกิจกรรมชดเชย</div>
        `;
        $("modal-ineligible").classList.add("open");
      }
    } else {
      $("res-exam-card").classList.add("hidden");
    }

    allAttendance = data.attendance_history || [];
    const distinctActivities = Array.from(new Set(allAttendance.map((r) => r.activity).filter(Boolean)));
    $("res-activity-filter").innerHTML =
      `<option value="">ทุกกิจกรรม (${allAttendance.length})</option>` +
      distinctActivities.map((a) => `<option value="${escapeHtml(a)}">${escapeHtml(a)}</option>`).join("");
    renderAttendanceRows("");

    const behRows = data.behavior_history || [];
    $("res-beh-tbody").innerHTML = behRows.length
      ? behRows
          .map(
            (b) => `
          <tr>
            <td class="nowrap">${formatThaiDate(b.record_date)}</td>
            <td>
              ${escapeHtml(b.behavior_text)}
              ${b.note ? `<div class="muted" style="font-size: 0.8rem;">${escapeHtml(b.note)}</div>` : ""}
            </td>
            <td class="text-right nowrap">
              <span class="badge ${b.points < 0 ? "badge-red" : "badge-green"}">${b.points > 0 ? "+" : ""}${b.points}</span>
            </td>
          </tr>`
          )
          .join("")
      : `<tr><td colspan="3" class="empty-state">เยี่ยมมาก! ไม่พบประวัติการทำผิดระเบียบ</td></tr>`;

    $("result-section").classList.remove("hidden");
  } catch (err) {
    $("result-section").classList.add("hidden");
    errEl.textContent = err.message;
    errEl.classList.remove("hidden");
  } finally {
    btn.disabled = false;
    btn.textContent = "🔍 ค้นหาข้อมูล";
  }
}

$("parent-search-form").addEventListener("submit", (e) => {
  e.preventDefault();
  runParentSearch($("p-student-code").value, $("p-verify-code").value);
});

// Instant auto-lookup when scanned from the printed A4 parent QR card (?code=2940&pin=XXXX)
const urlParams = new URLSearchParams(window.location.search);
const presetCode = (urlParams.get("code") || "").trim();
const presetPin = (urlParams.get("pin") || "").trim();

if (presetCode) {
  $("p-student-code").value = presetCode;
  if (/^[0-9]{4}$/.test(presetPin)) {
    $("p-verify-code").value = presetPin;
    // Strip ?code=...&pin=... from the browser URL bar immediately so PIN does not stay in screenshots/history
    window.history.replaceState({}, "", window.location.pathname);
    runParentSearch(presetCode, presetPin);
  } else {
    $("p-verify-code").focus();
  }
}
