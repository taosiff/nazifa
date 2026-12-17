let authToken = null;
let currentUser = null;
let activeExamSession = null;
let activeExamAnswers = {};
let examTimerInterval = null;

function toast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.style.display = "block";
  clearTimeout(window.__toastTimer);
  window.__toastTimer = setTimeout(() => { el.style.display = "none"; }, 3800);
}

async function api(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (authToken) headers["Authorization"] = `Bearer ${authToken}`;
  const req = { ...options, headers };
  if (req.body && !(req.body instanceof FormData)) {
    headers["Content-Type"] = "application/json";
    req.body = JSON.stringify(req.body);
  }
  const res = await fetch(path, req);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const detail = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail || res.statusText);
    toast(detail);
    throw new Error(detail);
  }
  return data;
}

// Theme toggle (Swiss Light / Slate Navy Dark)
const savedTheme = localStorage.getItem("cs_theme") || "light";
if (savedTheme === "dark") document.documentElement.setAttribute("data-theme", "dark");
document.getElementById("themeToggle").addEventListener("click", () => {
  const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
  document.documentElement.setAttribute("data-theme", next);
  localStorage.setItem("cs_theme", next);
});

// Mobile drawer toggle
document.getElementById("menuToggle").addEventListener("click", () => {
  document.getElementById("sidebar").classList.toggle("open");
});

async function loginAs(email, password) {
  const data = await api("/api/auth/login", { method: "POST", body: { email, password } });
  authToken = data.access_token;
  currentUser = data.user;
  document.getElementById("userBadge").textContent = `${currentUser.full_name} (${currentUser.role})`;
  document.getElementById("walletBadge").textContent = `Tokens: ${currentUser.wallet_balance ?? 0}`;
  document.getElementById("trustBadge").textContent = `Trust: ${currentUser.trust_score}/100`;
  refreshActiveTab();
}

function refreshActiveTab() {
  const active = document.querySelector(".nav-btn.active")?.dataset.tab || "dashboard";
  const loaders = {
    dashboard: loadDashboard,
    identity: loadIdentity,
    rentals: loadRentals,
    tutoring: loadTutoring,
    exams: loadExams,
    facilities: loadFacilities,
    transit: loadTransit,
    governance: loadGovernance,
  };
  if (loaders[active]) loaders[active]();
}

// Navigation
document.querySelectorAll(".nav-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".nav-btn").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".tab-section").forEach((s) => s.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById(`tab-${btn.dataset.tab}`).classList.add("active");
    document.getElementById("pageTitle").textContent = btn.textContent.trim();
    document.getElementById("sidebar").classList.remove("open");
    refreshActiveTab();
  });
});

document.getElementById("roleSwitcher").addEventListener("change", (e) => {
  const [email, pass] = e.target.value.split("|");
  loginAs(email, pass);
});

// 0. Dashboard
async function loadDashboard() {
  const [analytics, anns] = await Promise.all([
    api("/api/governance/analytics/executive"),
    api("/api/governance/announcements"),
  ]);
  const k = analytics.kpis;
  document.getElementById("kpiCards").innerHTML = `
    <div class="card kpi-card"><div class="kpi-label">Registered users / Verified IDs</div><div class="kpi-val">${k.total_users} / ${k.verified_ids}</div></div>
    <div class="card kpi-card"><div class="kpi-label">Active peer rentals</div><div class="kpi-val">${k.active_rentals}</div></div>
    <div class="card kpi-card"><div class="kpi-label">Held escrow tokens</div><div class="kpi-val">${k.held_escrow_tokens}</div></div>
    <div class="card kpi-card"><div class="kpi-label">Audit chain integrity</div><div class="kpi-val" style="color:${k.audit_chain_valid ? 'var(--color-success)' : 'var(--color-destructive)'}">${k.audit_chain_valid ? 'Verified' : 'Alert'}</div></div>
  `;
  document.getElementById("utilizationList").innerHTML = analytics.facility_utilization
    .map((f) => `
      <div style="margin-bottom:14px;">
        <div style="display:flex; justify-content:space-between; font-size:13px; margin-bottom:5px;">
          <span><strong>${f.facility_code}</strong> ${f.facility_name}</span>
          <span class="mono">${f.utilization_pct}% (${f.bookings_count})</span>
        </div>
        <div class="progress"><div class="progress-bar" style="width:${f.utilization_pct}%"></div></div>
      </div>
    `).join("");

  document.getElementById("announcementsList").innerHTML = anns
    .map((a) => `
      <div class="list-row" style="align-items:flex-start;">
        <div>
          <strong>${a.title}</strong>
          <div class="list-meta">${a.body}</div>
        </div>
        <span class="badge ${a.priority === 'urgent' ? 'err' : a.priority === 'high' ? 'warn' : 'info'}">${a.priority}</span>
      </div>
    `).join("");
}

// 1. Identity & RBAC
async function loadIdentity() {
  const [users, rbac] = await Promise.all([api("/api/auth/users"), api("/api/auth/rbac-matrix")]);
  document.getElementById("rbacSummary").innerHTML = `
    <div style="margin-bottom:10px; color:var(--color-foreground);"><strong>Allowed domains:</strong> ${rbac.allowed_email_domains.join(", ")}</div>
    ${Object.entries(rbac.roles).map(([r, perms]) => `<div style="margin-bottom:6px; display:flex; justify-content:space-between;"><span class="badge info">${r}</span><span>${perms.length} permissions</span></div>`).join("")}
  `;
  document.getElementById("usersTableBody").innerHTML = users
    .map((u) => `
      <tr>
        <td><strong>${u.full_name}</strong><div class="list-meta">${u.email}</div></td>
        <td><span class="badge info">${u.role}</span></td>
        <td><span class="badge ${u.id_verification_status === 'verified' ? 'ok' : 'warn'}">${u.id_verification_status}</span></td>
        <td><strong>${u.trust_score}</strong> / 100</td>
        <td>${u.flag_count} ${u.is_suspended ? '<span class="badge err">Suspended</span>' : ''}</td>
        <td style="white-space:nowrap;">
          ${u.id_verification_status !== 'verified' ? `<button class="btn sm success" type="button" onclick="verifyUserId(${u.id})">Verify ID</button>` : ''}
          <button class="btn sm secondary" type="button" onclick="flagUser(${u.id})">Flag</button>
        </td>
      </tr>
    `).join("");
}

document.getElementById("registerForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const body = Object.fromEntries(new FormData(e.target).entries());
  const res = await api("/api/auth/register", { method: "POST", body });
  toast(`Account registered. Verification code: ${res.verification_code_demo}`);
  e.target.reset();
  loadIdentity();
});

async function verifyUserId(uid) {
  await api(`/api/auth/digital-id/${uid}/review`, { method: "POST", body: { decision: "verified", notes: "Verified via portal" } });
  toast("Digital ID verified and trust score updated.");
  loadIdentity();
}

async function flagUser(uid) {
  await api(`/api/auth/users/${uid}/flag`, { method: "POST", body: { reason: "Manual compliance check", severity: "low" } });
  toast("User flagged and trust score recalculated.");
  loadIdentity();
}

// 2. P2P Rentals
async function loadRentals() {
  const [items, bookings] = await Promise.all([api("/api/rentals/items"), api("/api/rentals/bookings")]);
  document.getElementById("rentalCatalog").innerHTML = items
    .map((i) => `
      <div class="list-row">
        <div>
          <strong>${i.title}</strong> <span class="badge info">${i.category}</span>
          <div class="list-meta">Stock ${i.available_stock}/${i.total_stock}, Rate ${i.daily_rate}/day, Deposit ${i.security_deposit}</div>
        </div>
        <button class="btn sm" type="button" ${i.available_stock < 1 ? 'disabled' : ''} onclick="quickBookRental(${i.id})">Book 3 days</button>
      </div>
    `).join("");

  document.getElementById("rentalBookings").innerHTML = bookings.length
    ? bookings.map((b) => `
      <div class="list-row" style="flex-direction:column; align-items:stretch;">
        <div style="display:flex; justify-content:space-between; align-items:center;">
          <strong>#${b.id} ${b.item_title}</strong>
          <span class="badge ${b.status === 'active' ? 'ok' : b.status === 'disputed' ? 'err' : 'info'}">${b.status}</span>
        </div>
        <div class="list-meta">Handover PIN: <span class="mono">${b.handover_pin}</span>, Escrow deposit: ${b.security_deposit_amount}</div>
        <div style="display:flex; gap:8px; margin-top:6px;">
          ${b.status === 'reserved' ? `<button class="btn sm success" type="button" onclick="verifyPin(${b.id}, '${b.handover_pin}')">Verify PIN</button>` : ''}
          ${b.status === 'active' ? `<button class="btn sm" type="button" onclick="returnRental(${b.id})">Return and release deposit</button>` : ''}
        </div>
      </div>
    `).join("")
    : `<div class="list-meta">No active bookings yet. Select an item from the catalog to create a reservation with escrow protection.</div>`;
}

async function quickBookRental(itemId) {
  const res = await api("/api/rentals/bookings", {
    method: "POST",
    body: { item_id: itemId, start_date: "2026-12-18", end_date: "2026-12-20", quantity: 1 },
  });
  toast(`Booked. Handover PIN: ${res.handover_pin} (Escrow #${res.escrow_id})`);
  loadRentals();
}

async function verifyPin(bookingId, pin) {
  await api(`/api/rentals/bookings/${bookingId}/verify-pin`, { method: "POST", body: { pin } });
  toast("Handover PIN verified. Rental is now active.");
  loadRentals();
}

async function returnRental(bookingId) {
  await api(`/api/rentals/bookings/${bookingId}/return`, { method: "POST" });
  toast("Item returned and security deposit refunded from escrow.");
  loadRentals();
}

// 3. Peer Tutoring
async function loadTutoring() {
  const course = document.getElementById("tutorCourseFilter")?.value || "";
  const qs = course ? `?course_code=${encodeURIComponent(course)}` : "";
  const [tutors, sessions] = await Promise.all([api(`/api/tutoring/tutors${qs}`), api("/api/tutoring/sessions")]);
  document.getElementById("tutorsList").innerHTML = tutors
    .map((t) => `
      <div class="card" style="background:var(--color-surface-muted); margin-bottom:12px; padding:14px 16px;">
        <div style="display:flex; justify-content:space-between; align-items:center; gap:8px;">
          <strong>${t.tutor_name} (Rating ${t.avg_rating}/5, ${t.total_reviews} reviews)</strong>
          <span class="mono">${t.hourly_rate} tokens/hr</span>
        </div>
        <div class="list-meta" style="margin:6px 0 8px;">${t.bio}</div>
        <div style="margin-bottom:10px;">${t.course_codes.map((c) => `<span class="badge info" style="margin-right:4px;">${c}</span>`).join("")}</div>
        <div style="display:flex; gap:6px; flex-wrap:wrap;">
          ${t.slots.map((s) => `<button class="btn sm ${s.is_booked ? 'secondary' : ''}" type="button" ${s.is_booked ? 'disabled' : ''} onclick="bookTutorSlot(${t.id}, ${s.id}, '${t.course_codes[0] || 'CSE221'}')">${s.day_of_week} ${s.start_time}-${s.end_time}</button>`).join("")}
        </div>
      </div>
    `).join("") || `<div class="list-meta">No tutors match that course code.</div>`;

  document.getElementById("tutorSessionsList").innerHTML = sessions
    .map((s) => `
      <div class="list-row">
        <div><strong>${s.course_code}</strong> ${s.topic} (${s.session_date}) <span class="badge info">${s.status}</span></div>
        <div style="display:flex; gap:6px;">
          ${s.status === 'pending' ? `<button class="btn sm" type="button" onclick="confirmTutorSession(${s.id})">Confirm</button>` : ''}
          ${s.status === 'confirmed' ? `<button class="btn sm success" type="button" onclick="completeTutorSession(${s.id})">Complete session</button>` : ''}
        </div>
      </div>
    `).join("") || `<div class="list-meta">No tutoring sessions booked yet.</div>`;
}

async function bookTutorSlot(tutorId, slotId, courseCode) {
  await api("/api/tutoring/sessions", {
    method: "POST",
    body: { tutor_id: tutorId, slot_id: slotId, course_code: courseCode, topic: "Exam prep and problem solving", session_date: "2026-12-19" },
  });
  toast("Tutoring session booked and fee held in escrow.");
  loadTutoring();
}
async function confirmTutorSession(id) { await api(`/api/tutoring/sessions/${id}/confirm`, { method: "POST" }); loadTutoring(); }
async function completeTutorSession(id) { await api(`/api/tutoring/sessions/${id}/complete`, { method: "POST" }); toast("Session completed and tutor paid."); loadTutoring(); }

// 4. Examination Engine
async function loadExams() {
  const [exams, sessions, analytics] = await Promise.all([
    api("/api/exams"),
    api("/api/exams/sessions"),
    api(`/api/exams/analytics/student/${currentUser.id}`),
  ]);
  document.getElementById("examsList").innerHTML = exams
    .map((e) => `
      <div class="list-row">
        <div><strong>${e.title}</strong><div class="list-meta">${e.course_code}, ${e.question_count} questions, ${e.duration_minutes} minutes</div></div>
        <button class="btn sm" type="button" onclick="startExam(${e.id})">Start or resume</button>
      </div>
    `).join("");

  document.getElementById("weaknessBox").innerHTML = analytics.graded_exams
    ? analytics.topic_mastery.map((t) => `
        <div style="margin-bottom:10px;">
          <div style="display:flex; justify-content:space-between; font-size:13px; margin-bottom:4px;"><span>${t.name}</span><span class="mono">${t.mastery_pct}%</span></div>
          <div class="progress"><div class="progress-bar" style="width:${t.mastery_pct}%"></div></div>
        </div>
      `).join("") + `<div class="list-meta" style="margin-top:8px;">${analytics.recommendations[0]}</div>`
    : `<div class="list-meta">Complete an assessment to view topic and learning-outcome mastery.</div>`;

  document.getElementById("examSessionsList").innerHTML = sessions
    .map((s) => `
      <div class="list-row">
        <div>Session #${s.id}: <strong>${s.final_score}/${s.max_score}</strong> <span class="list-meta">(Objective ${s.objective_score}, AI Subjective ${s.subjective_score})</span></div>
        <div style="display:flex; gap:6px;"><span class="badge ${s.integrity_risk_score >= 45 ? 'err' : 'ok'}">Risk ${s.integrity_risk_score}</span> <span class="badge info">Similarity ${s.similarity_score}%</span></div>
      </div>
    `).join("") || `<div class="list-meta">No exam sessions recorded yet.</div>`;
}

async function startExam(examId) {
  const data = await api(`/api/exams/${examId}/start`, { method: "POST" });
  activeExamSession = data;
  activeExamAnswers = { ...(data.saved_answers || {}) };
  document.getElementById("examRunnerCard").style.display = "block";
  document.getElementById("examRunnerTitle").textContent = `${data.title}${data.resumed ? " (Resumed)" : ""}`;
  document.getElementById("antiCheatBadge").textContent = `Tab switches: ${data.tab_switch_count}`;

  document.getElementById("examQuestionsContainer").innerHTML = data.questions.map((q, idx) => {
    const saved = activeExamAnswers[String(q.id)];
    if (q.question_type === "mcq") {
      return `<div style="margin-bottom:16px;"><strong>Question ${idx + 1} (${q.difficulty}, ${q.learning_outcome}, ${q.max_points} pts):</strong> ${q.prompt}
        <div style="margin-top:8px;">${q.options.map((opt) => `<label style="display:flex;gap:8px;align-items:center;color:var(--color-foreground);margin:5px 0;cursor:pointer;"><input style="width:auto;min-height:auto;" type="radio" name="q_${q.id}" value="${opt}" ${saved === opt ? 'checked' : ''} onchange="activeExamAnswers['${q.id}']=this.value" /> ${opt}</label>`).join("")}</div></div>`;
    }
    if (q.question_type === "multi_select") {
      const arr = Array.isArray(saved) ? saved : [];
      return `<div style="margin-bottom:16px;"><strong>Question ${idx + 1} (Multi-select, ${q.max_points} pts):</strong> ${q.prompt}
        <div style="margin-top:8px;">${q.options.map((opt) => `<label style="display:flex;gap:8px;align-items:center;color:var(--color-foreground);margin:5px 0;cursor:pointer;"><input style="width:auto;min-height:auto;" type="checkbox" value="${opt}" ${arr.includes(opt) ? 'checked' : ''} onchange="toggleMulti(${q.id}, this.value, this.checked)" /> ${opt}</label>`).join("")}</div></div>`;
    }
    return `<div style="margin-bottom:16px;"><strong>Question ${idx + 1} (AI-evaluated response, ${q.max_points} pts):</strong> ${q.prompt}
      <textarea rows="3" style="margin-top:8px;" oninput="activeExamAnswers['${q.id}']=this.value" placeholder="Write your response...">${saved || ""}</textarea></div>`;
  }).join("");

  let rem = data.remaining_seconds;
  clearInterval(examTimerInterval);
  examTimerInterval = setInterval(() => {
    rem = Math.max(0, rem - 1);
    const m = String(Math.floor(rem / 60)).padStart(2, "0");
    const s = String(rem % 60).padStart(2, "0");
    document.getElementById("examTimer").textContent = `${m}:${s}`;
  }, 1000);
}

function toggleMulti(qid, val, checked) {
  const key = String(qid);
  const set = new Set(Array.isArray(activeExamAnswers[key]) ? activeExamAnswers[key] : []);
  if (checked) set.add(val); else set.delete(val);
  activeExamAnswers[key] = Array.from(set);
}

async function autosaveCurrentExam() {
  if (!activeExamSession) return;
  await api(`/api/exams/sessions/${activeExamSession.session_id}/autosave`, { method: "PUT", body: { answers: activeExamAnswers } });
  toast("Progress saved to auto-save queue.");
}

async function submitCurrentExam() {
  if (!activeExamSession) return;
  await autosaveCurrentExam();
  const res = await api(`/api/exams/sessions/${activeExamSession.session_id}/submit`, { method: "POST" });
  clearInterval(examTimerInterval);
  activeExamSession = null;
  document.getElementById("examRunnerCard").style.display = "none";
  toast(`Graded: ${res.final_score}/${res.max_score} (${res.percentage}%)`);
  loadExams();
}

document.addEventListener("visibilitychange", async () => {
  if (document.hidden && activeExamSession) {
    try {
      const res = await api(`/api/exams/sessions/${activeExamSession.session_id}/anti-cheat`, {
        method: "POST",
        body: { event_type: "tab_switch", details: "Browser tab switched during active exam" },
      });
      document.getElementById("antiCheatBadge").textContent = `Tab switches: ${res.tab_switch_count}`;
    } catch (_) {}
  }
});

// 5. Facilities
async function loadFacilities() {
  const [facs, eq] = await Promise.all([api("/api/facilities"), api("/api/facilities/equipment")]);
  document.getElementById("facilitiesList").innerHTML = facs
    .map((f) => `
      <div class="list-row">
        <div><strong>${f.code}</strong> ${f.name} (${f.building})<div class="list-meta">Capacity ${f.capacity}, Layout ${f.rows}x${f.cols}</div></div>
        <span class="badge ${f.currently_occupied ? 'warn' : 'ok'}">${f.currently_occupied ? 'Occupied' : 'Available'}</span>
      </div>
    `).join("");

  document.getElementById("equipmentList").innerHTML = eq.assets
    .map((a) => `
      <div class="list-row">
        <div><strong>${a.name}</strong> <span class="mono">${a.asset_tag}</span><div class="list-meta">Available ${a.available_qty}/${a.total_qty}, Late fee ${a.daily_late_fee}/day</div></div>
        <button class="btn sm" type="button" ${a.available_qty < 1 ? 'disabled' : ''} onclick="checkoutEq(${a.id})">Check out</button>
      </div>
    `).join("");
}

async function generateAttendanceQR() {
  const course = document.getElementById("qrCourseInput").value || "CSE470";
  const res = await api("/api/facilities/attendance/sessions", {
    method: "POST",
    body: { title: `${course} Live Attendance`, course_code: course, valid_minutes: 30 },
  });
  document.getElementById("qrDisplayBox").innerHTML = `
    <div style="display:flex; gap:14px; align-items:center; flex-wrap:wrap;">
      <img src="${res.qr_image_base64}" alt="Attendance QR code for ${course}" style="width:124px; height:124px; border-radius:8px; border:1px solid var(--color-border); background:#fff; padding:4px;" />
      <div>
        <div class="mono" style="margin-bottom:8px;">${res.qr_token}</div>
        <button class="btn sm success" type="button" onclick="checkInQR('${res.qr_token}')">Simulate QR check-in</button>
      </div>
    </div>
  `;
}

async function checkInQR(qr_token) {
  const res = await api("/api/facilities/attendance/check-in", { method: "POST", body: { qr_token } });
  toast(res.message);
}

async function generateDemoSeatPlan() {
  const facs = await api("/api/facilities");
  const lab = facs.find((f) => f.code === "LAB-402") || facs[0];
  const students = Array.from({ length: 18 }, (_, i) => `STU-${2201 + i}`);
  const plan = await api("/api/facilities/seat-plans/generate", {
    method: "POST",
    body: { exam_title: "CSE470 Final", course_code: "CSE470", facility_id: lab.id, student_ids: students, anti_cheat_spacing: true },
  });
  const gridHtml = plan.grid.flat().map((cell) =>
    cell ? `<div class="seat-cell filled"><strong>${cell.seat}</strong><br>${cell.student_id}</div>`
         : `<div class="seat-cell">Empty</div>`
  ).join("");
  document.getElementById("seatPlanBox").innerHTML = `<div class="seat-grid" style="grid-template-columns:repeat(${plan.cols}, 1fr);">${gridHtml}</div>`;
}

async function checkoutEq(assetId) {
  const res = await api("/api/facilities/equipment/checkout", { method: "POST", body: { asset_id: assetId, due_days: 3 } });
  toast(`Checked out ${res.asset_tag} (Loan #${res.loan_id})`);
  loadFacilities();
}

// 6. Campus Transit
async function loadTransit() {
  const [vehicles, alerts, routes] = await Promise.all([
    api("/api/transit/vehicles"),
    api("/api/transit/alerts"),
    api("/api/transit/routes"),
  ]);

  const svg = document.getElementById("campusMap");
  const project = (lat, lng) => {
    const x = 40 + ((lng - 90.397) / 0.020) * 440;
    const y = 225 - ((lat - 23.769) / 0.023) * 195;
    return [Math.max(20, Math.min(500, x)), Math.max(20, Math.min(240, y))];
  };
  let shapes = "";
  routes.forEach((r, idx) => {
    const color = idx === 0 ? "#60A5FA" : "#F59E0B";
    const pts = r.stops.map((s) => project(s.lat, s.lng));
    shapes += `<polyline points="${pts.map((p) => p.join(",")).join(" ")}" fill="none" stroke="${color}" stroke-width="2.5" stroke-dasharray="6,4" />`;
    r.stops.forEach((s, i) => {
      const [x, y] = pts[i];
      shapes += `<circle cx="${x}" cy="${y}" r="4.5" fill="#F8FAFC" stroke="${color}" stroke-width="2" />`;
      shapes += `<text x="${x + 7}" y="${y + 4}" fill="#E2E8F0" font-size="10" font-family="Plus Jakarta Sans, sans-serif">${s.name}</text>`;
    });
  });
  vehicles.forEach((v) => {
    const [x, y] = project(v.current_lat, v.current_lng);
    shapes += `<circle cx="${x}" cy="${y}" r="7.5" fill="${v.status === 'delayed' ? '#F59E0B' : '#10B981'}" stroke="#FFFFFF" stroke-width="2" />`;
    shapes += `<text x="${x - 28}" y="${y - 11}" fill="#FFFFFF" font-size="10" font-weight="600" font-family="JetBrains Mono, monospace">${v.plate_number}</text>`;
  });
  svg.innerHTML = shapes;

  document.getElementById("vehiclesList").innerHTML = vehicles.map((v) => `
    <div style="margin-bottom:12px;">
      <div style="display:flex; justify-content:space-between; font-size:13px; margin-bottom:4px;">
        <span><strong>${v.plate_number}</strong> (${v.route_code})</span>
        <span class="mono">${v.current_occupancy}/${v.capacity} <span class="badge ${v.status === 'on_route' ? 'ok' : 'warn'}">${v.crowding_level}</span></span>
      </div>
      <div class="progress"><div class="progress-bar" style="width:${v.occupancy_percent}%"></div></div>
    </div>
  `).join("");

  document.getElementById("transitAlertsBox").innerHTML = alerts.map((a) => `
    <div style="padding:10px 12px; background:var(--color-accent-bg); border:1px solid rgba(161,98,7,0.3); border-radius:8px; margin-bottom:8px; font-size:13px; color:var(--color-foreground);">
      <strong>${a.alert_type} (+${a.delay_minutes} min):</strong> ${a.message}
    </div>
  `).join("") || `<span class="badge ok">All routes operating on schedule</span>`;

  document.getElementById("transitEtasBox").innerHTML = vehicles.map((v) => `
    <div style="margin-bottom:14px;">
      <strong style="font-size:13.5px; display:block; margin-bottom:6px;">${v.route_name} (${v.plate_number})</strong>
      <div class="table-wrap">
        <table><thead><tr><th>Stop</th><th>Distance</th><th>ETA</th></tr></thead>
        <tbody>${v.stop_etas.map((e) => `<tr><td>${e.stop_name}</td><td class="mono">${e.distance_km} km</td><td class="mono"><strong>${e.eta_minutes} min</strong></td></tr>`).join("")}</tbody></table>
      </div>
    </div>
  `).join("");
}

// 7. Governance & Audit
async function loadGovernance() {
  const [ledger, props] = await Promise.all([
    api("/api/governance/ledger"),
    api("/api/governance/club-proposals"),
  ]);
  document.getElementById("ledgerEntriesBox").innerHTML = ledger.entries.slice(0, 8).map((e) => `
    <div class="list-row" style="flex-direction:column; align-items:stretch;">
      <div style="display:flex; justify-content:space-between; font-size:13px;">
        <span class="mono">${e.transaction_ref}</span>
        <strong>${e.amount} tokens</strong>
      </div>
      <div class="list-meta">${e.debit_account} to ${e.credit_account}: ${e.memo}</div>
    </div>
  `).join("");

  document.getElementById("proposalsBox").innerHTML = props.map((p) => `
    <div class="list-row">
      <div><strong>${p.event_title}</strong> (${p.club_name})<div class="list-meta">Budget ${p.budget_requested}, Expected ${p.expected_attendees} attendees</div></div>
      <span class="badge ${p.status === 'approved' ? 'ok' : p.status === 'pending' ? 'warn' : 'err'}">${p.status}</span>
    </div>
  `).join("");

  try {
    const audit = await api("/api/governance/audit-logs?limit=15");
    document.getElementById("auditChainStatus").textContent = audit.chain_integrity.valid
      ? `SHA-256 chain valid (${audit.chain_integrity.checked_entries} entries)`
      : "Chain integrity alert";
    document.getElementById("auditTableBody").innerHTML = audit.entries.map((l) => `
      <tr><td>${l.id}</td><td><span class="badge info">${l.actor_role}</span></td><td>${l.action}</td><td>${l.resource_type}:${l.resource_id || "-"}</td><td class="mono">${l.entry_hash.slice(0, 22)}...</td></tr>
    `).join("");
  } catch (_) {
    document.getElementById("auditChainStatus").textContent = "Admin permission required";
    document.getElementById("auditTableBody").innerHTML = `<tr><td colspan="5" class="list-meta">Switch to the Admin demo account to inspect the immutable audit log.</td></tr>`;
  }
}

loginAs("admin@university.edu", "admin123");
