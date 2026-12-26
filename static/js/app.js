// EduTrack Student Management System — Client-side helpers

document.addEventListener("DOMContentLoaded", () => {
  // Mobile sidebar toggle
  const menuBtn = document.getElementById("menuToggle");
  const sidebar = document.getElementById("sidebar");
  if (menuBtn && sidebar) {
    menuBtn.addEventListener("click", () => sidebar.classList.toggle("open"));
    document.addEventListener("click", (e) => {
      if (
        window.innerWidth <= 768 &&
        sidebar.classList.contains("open") &&
        !sidebar.contains(e.target) &&
        !menuBtn.contains(e.target)
      ) {
        sidebar.classList.remove("open");
      }
    });
  }

  // Dismissible flash alerts
  document.querySelectorAll(".alert-close").forEach((btn) => {
    btn.addEventListener("click", () => btn.closest(".alert")?.remove());
  });

  // Auto-dismiss info/success alerts after 6 seconds
  setTimeout(() => {
    document.querySelectorAll(".alert-success, .alert-info").forEach((el) => {
      el.style.transition = "opacity 0.35s ease";
      el.style.opacity = "0";
      setTimeout(() => el.remove(), 350);
    });
  }, 6000);

  // Real-time live dashboard polling (every 5 seconds on Admin dashboard)
  const liveDash = document.querySelector("[data-live-dashboard='admin']");
  if (liveDash) {
    const escapeHtml = (str) =>
      String(str ?? "").replace(/[&<>"']/g, (c) => (
        { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
      ));

    const fmtMoney = (sym, val) => `${sym}${Math.round(val).toLocaleString()}`;

    const refreshLive = async () => {
      try {
        const res = await fetch("/api/live/stats", { headers: { "Accept": "application/json" } });
        if (!res.ok) return;
        const data = await res.json();
        if (data.role !== "admin") return;

        const setTxt = (id, val) => {
          const el = document.getElementById(id);
          if (el) el.textContent = val;
        };
        setTxt("liveClock", `• ${data.server_time}`);
        setTxt("statTotalStudents", data.total_students);
        setTxt("statActiveStudents", data.active_students);
        setTxt("statTotalCourses", data.total_courses);
        setTxt("statTotalTeachers", data.total_teachers);
        setTxt("statAvgAttendance", `${data.avg_attendance}%`);
        setTxt("statPendingFees", fmtMoney(data.currency, data.pending_fees));
        setTxt("statCollectedFees", fmtMoney(data.currency, data.collected_fees));

        const tbody = document.getElementById("liveActivityBody");
        if (tbody && Array.isArray(data.logs)) {
          if (data.logs.length === 0) {
            tbody.innerHTML = '<tr><td colspan="4" class="empty-state">No activity recorded yet.</td></tr>';
          } else {
            tbody.innerHTML = data.logs
              .map(
                (l) => `
                <tr>
                  <td><strong>${escapeHtml(l.action)}</strong></td>
                  <td>${escapeHtml(l.details || "—")}</td>
                  <td>${escapeHtml(l.actor_name)} <span class="badge badge-neutral" style="text-transform:capitalize;">${escapeHtml(l.actor_role)}</span></td>
                  <td class="mono" style="color:var(--text-muted);">${escapeHtml(l.created_at)}</td>
                </tr>`
              )
              .join("");
          }
        }
      } catch (_err) {
        // Silently ignore transient network hiccups
      }
    };

    refreshLive();
    setInterval(refreshLive, 5000);
  }

  // Delete confirmation modal
  const deleteModal = document.getElementById("confirmDeleteModal");
  const deleteForm = document.getElementById("confirmDeleteForm");
  const deleteMsg = document.getElementById("confirmDeleteMsg");
  document.querySelectorAll("[data-delete-url]").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (!deleteModal || !deleteForm) return;
      deleteForm.action = btn.dataset.deleteUrl;
      if (deleteMsg) {
        deleteMsg.textContent = btn.dataset.deleteMsg || "Are you sure you want to delete this record? This action cannot be undone.";
      }
      deleteModal.classList.add("open");
    });
  });
  document.querySelectorAll("[data-close-modal]").forEach((btn) => {
    btn.addEventListener("click", () => {
      btn.closest(".modal-backdrop")?.classList.remove("open");
    });
  });

  // Payment modal on fees list
  const payModal = document.getElementById("payModal");
  const payForm = document.getElementById("payForm");
  const payTitle = document.getElementById("payModalTitle");
  const payAmount = document.getElementById("payAmountInput");
  document.querySelectorAll("[data-pay-url]").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (!payModal || !payForm) return;
      payForm.action = btn.dataset.payUrl;
      if (payTitle) payTitle.textContent = `Record Payment — ${btn.dataset.payInv}`;
      if (payAmount) payAmount.value = btn.dataset.payBalance || "";
      payModal.classList.add("open");
    });
  });

  // Bulk attendance "Mark all Present/Absent/Late"
  document.querySelectorAll("[data-mark-all]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const targetVal = btn.dataset.markAll;
      document.querySelectorAll(`input[type="radio"][value="${targetVal}"]`).forEach((radio) => {
        radio.checked = true;
      });
    });
  });

  // Live marks -> total & letter grade preview on Grades Entry page
  const gradeScale = [
    [80, "A+", "4.00", "badge-success"],
    [75, "A", "3.75", "badge-success"],
    [70, "A-", "3.50", "badge-success"],
    [65, "B+", "3.25", "badge-info"],
    [60, "B", "3.00", "badge-info"],
    [55, "B-", "2.75", "badge-indigo"],
    [50, "C+", "2.50", "badge-warning"],
    [45, "C", "2.25", "badge-warning"],
    [40, "D", "2.00", "badge-warning"],
    [0, "F", "0.00", "badge-danger"],
  ];

  document.querySelectorAll(".grade-row").forEach((row) => {
    const inputs = row.querySelectorAll(".mark-input");
    const totalEl = row.querySelector(".live-total");
    const letterEl = row.querySelector(".live-letter");
    const gpEl = row.querySelector(".live-gp");

    const recalc = () => {
      let sum = 0;
      inputs.forEach((inp) => {
        const val = parseFloat(inp.value);
        if (!Number.isNaN(val)) sum += val;
      });
      sum = Math.round(Math.max(0, Math.min(100, sum)) * 100) / 100;
      if (totalEl) totalEl.textContent = sum.toFixed(1);
      for (const [min, letter, gp, cls] of gradeScale) {
        if (sum >= min) {
          if (letterEl) {
            letterEl.textContent = letter;
            letterEl.className = `badge live-letter ${cls}`;
          }
          if (gpEl) gpEl.textContent = gp;
          break;
        }
      }
    };

    inputs.forEach((inp) => inp.addEventListener("input", recalc));
  });

  // Role-based registration dynamic fields
  const roleForm = document.getElementById("roleRegisterForm");
  if (roleForm) {
    const syncRoleFields = () => {
      const checked = roleForm.querySelector('input[name="role"]:checked');
      const role = checked ? checked.value : "student";
      roleForm.querySelectorAll("[data-role-field]").forEach((group) => {
        const allowed = group.dataset.roleField.split(/\s+/);
        const visible = allowed.includes(role);
        group.style.display = visible ? "flex" : "none";
      });
      roleForm.querySelectorAll("[data-required-for]").forEach((inp) => {
        inp.required = inp.dataset.requiredFor === role;
      });
    };
    roleForm.querySelectorAll('input[name="role"]').forEach((r) => {
      r.addEventListener("change", syncRoleFields);
    });
    syncRoleFields();
  }

  // Toggle optional login password field on student/teacher forms
  const createLoginCheck = document.getElementById("create_login");
  const pwWrapper = document.getElementById("loginPasswordGroup");
  if (createLoginCheck && pwWrapper) {
    const sync = () => {
      pwWrapper.style.display = createLoginCheck.checked ? "flex" : "none";
    };
    createLoginCheck.addEventListener("change", sync);
    sync();
  }
});
