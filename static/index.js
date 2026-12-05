/* ===============================
   API HELPER FUNCTIONS
   =============================== */
async function fetchAllShipments() {
  const res = await fetch("/api/shipments", { cache: "no-store" });
  if (!res.ok) {
    throw new Error(
      res.status === 401
        ? "Staff sign-in required. Please sign in again."
        : `Failed to load shipments from server (${res.status}).`
    );
  }
  return await res.json();
}

async function fetchShipmentById(trackingId) {
  const res = await fetch(`/api/shipments/${encodeURIComponent(trackingId)}`, {
    cache: "no-store"
  });
  if (res.status === 404) {
    return null;
  }
  if (!res.ok) {
    throw new Error("Error looking up shipment.");
  }
  return await res.json();
}

/* ===============================
   CUSTOMER TRACKING PAGE (index.html)
   =============================== */
const trackForm = document.getElementById("track-form");
if (trackForm) {
  const trackingInput = document.getElementById("tracking-input");
  const errorMessage = document.getElementById("error-message");
  const resultCard = document.getElementById("result-card");
  const resTrackingId = document.getElementById("res-tracking-id");
  const resStatusBadge = document.getElementById("res-status-badge");
  const resOrigin = document.getElementById("res-origin");
  const resDestination = document.getElementById("res-destination");
  const resSender = document.getElementById("res-sender");
  const resReceiver = document.getElementById("res-receiver");
  const resDescription = document.getElementById("res-description");
  const timelineList = document.getElementById("timeline-list");

  function renderShipmentResult(shipment) {
    errorMessage.classList.add("hidden");
    resultCard.classList.remove("hidden");

    resTrackingId.textContent = shipment.trackingId;
    resStatusBadge.textContent = shipment.currentStatus;

    if (shipment.currentStatus.toLowerCase() === "delivered") {
      resStatusBadge.classList.add("delivered");
    } else {
      resStatusBadge.classList.remove("delivered");
    }

    resOrigin.textContent = shipment.origin;
    resDestination.textContent = shipment.destination;
    resSender.textContent = shipment.sender;
    resReceiver.textContent = shipment.receiver;
    resDescription.textContent = shipment.description;

    timelineList.innerHTML = "";
    const orderedEvents = [...shipment.events].reverse();
    orderedEvents.forEach((ev) => {
      const li = document.createElement("li");
      li.innerHTML = `
        <div class="timeline-status">${escapeHtml(ev.status)}</div>
        <div class="timeline-meta">${escapeHtml(ev.location)} • ${escapeHtml(ev.timestamp)}</div>
        ${ev.note ? `<div class="timeline-meta">${escapeHtml(ev.note)}</div>` : ""}
      `;
      timelineList.appendChild(li);
    });
  }

  trackForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const query = trackingInput.value.trim().toUpperCase();
    if (!query) return;

    try {
      const match = await fetchShipmentById(query);

      if (!match) {
        resultCard.classList.add("hidden");
        errorMessage.textContent = `No shipment found for "${query}". Try DYE-1001 or create one in the Staff Portal.`;
        errorMessage.classList.remove("hidden");
        return;
      }

      renderShipmentResult(match);
    } catch (err) {
      resultCard.classList.add("hidden");
      errorMessage.textContent = "Unable to connect to tracking server. Make sure the backend is running.";
      errorMessage.classList.remove("hidden");
    }
  });
}

/* ===============================
   STAFF PORTAL PAGE (admin.html)
   =============================== */
const createShipmentForm = document.getElementById("create-shipment-form");
if (createShipmentForm) {
  const updateStatusForm = document.getElementById("update-status-form");
  const selectShipment = document.getElementById("update-tracking-id");
  const shipmentsTbody = document.getElementById("shipments-tbody");
  const shipmentsFeedback = document.getElementById("shipments-feedback");
  const createFeedback = document.getElementById("create-feedback");
  const updateFeedback = document.getElementById("update-feedback");

  async function refreshAdminUI(selectedCode = null) {
    try {
      const shipments = await fetchAllShipments();

      selectShipment.innerHTML = "";
      shipments.forEach((s) => {
        const opt = document.createElement("option");
        opt.value = s.trackingId;
        opt.textContent = `${s.trackingId} (${s.origin} → ${s.destination})`;
        if (selectedCode && s.trackingId === selectedCode) {
          opt.selected = true;
        }
        selectShipment.appendChild(opt);
      });

      shipmentsTbody.innerHTML = "";
      shipments.forEach((s) => {
        const tr = document.createElement("tr");
        tr.innerHTML = `
          <td><span class="code-pill">${escapeHtml(s.trackingId)}</span></td>
          <td>${escapeHtml(s.origin)} → ${escapeHtml(s.destination)}</td>
          <td>${escapeHtml(s.currentStatus)}</td>
          <td>${escapeHtml(s.lastLocation)}</td>
          <td><button type="button" class="btn-delete" data-tracking-id="${escapeHtml(s.trackingId)}">Delete</button></td>
        `;
        shipmentsTbody.appendChild(tr);
      });
      if (shipments.length === 0) {
        shipmentsTbody.innerHTML = '<tr><td class="shipments-empty" colspan="5">No active shipments.</td></tr>';
      }
      shipmentsFeedback.textContent = "";
      shipmentsFeedback.classList.remove("error");
    } catch (err) {
      shipmentsFeedback.textContent = `Could not load Active Shipments: ${err.message}`;
      shipmentsFeedback.classList.add("error");
    }
  }

  shipmentsTbody.addEventListener("click", async (event) => {
    const button = event.target.closest("button[data-tracking-id]");
    if (!button) return;

    const trackingId = button.dataset.trackingId;
    if (!window.confirm(`Permanently delete shipment ${trackingId} and its tracking history? This cannot be undone.`)) {
      return;
    }

    shipmentsFeedback.textContent = "";
    shipmentsFeedback.classList.remove("error");
    button.disabled = true;

    try {
      const response = await fetch(`/api/shipments/${encodeURIComponent(trackingId)}`, {
        method: "DELETE"
      });

      if (!response.ok) {
        const data = await response.json();
        throw new Error(data.detail || `Failed to delete shipment (${response.status}).`);
      }

      button.closest("tr").remove();
      await refreshAdminUI();
      shipmentsFeedback.textContent = `Shipment ${trackingId} and its tracking history were permanently deleted.`;
    } catch (error) {
      shipmentsFeedback.textContent = error.message;
      shipmentsFeedback.classList.add("error");
      button.disabled = false;
    }
  });

  createShipmentForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    createFeedback.classList.remove("error");

    const rawCode = document.getElementById("tracking-code").value.trim().toUpperCase();
    const sender = document.getElementById("sender-name").value.trim();
    const receiver = document.getElementById("receiver-name").value.trim();
    const origin = document.getElementById("origin").value.trim();
    const destination = document.getElementById("destination").value.trim();
    const description = document.getElementById("description").value.trim();

    try {
      const res = await fetch("/api/shipments", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          tracking_id: rawCode || null,
          sender,
          receiver,
          origin,
          destination,
          description
        })
      });

      const rawText = await res.text();
      let data = {};
      if (rawText) {
        data = JSON.parse(rawText);
      }

      if (!res.ok) {
        createFeedback.textContent = data.detail || `Failed to create shipment (${res.status}).`;
        createFeedback.classList.add("error");
        return;
      }

      await refreshAdminUI(data.trackingId);
      createShipmentForm.reset();
      createFeedback.textContent = `Shipment created! Tracking code: ${data.trackingId}`;
    } catch (err) {
      createFeedback.textContent = `Error: ${err.message}`;
      createFeedback.classList.add("error");
    }
  });

  updateStatusForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    updateFeedback.classList.remove("error");

    const trackingId = selectShipment.value;
    const status = document.getElementById("new-status").value;
    const location = document.getElementById("event-location").value.trim();
    const note = document.getElementById("event-note").value.trim();

    try {
      const res = await fetch(`/api/shipments/${encodeURIComponent(trackingId)}/events`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          status,
          location,
          note
        })
      });

      const rawText = await res.text();
      let data = {};
      if (rawText) {
        data = JSON.parse(rawText);
      }

      if (!res.ok) {
        updateFeedback.textContent = data.detail || `Failed to update shipment (${res.status}).`;
        updateFeedback.classList.add("error");
        return;
      }

      await refreshAdminUI(trackingId);
      document.getElementById("event-location").value = "";
      document.getElementById("event-note").value = "";
      updateFeedback.textContent = `Updated ${trackingId} to "${status}" at ${location}.`;
    } catch (err) {
      updateFeedback.textContent = `Error: ${err.message}`;
      updateFeedback.classList.add("error");
    }
  });

  refreshAdminUI();
}

const staffLoginForm = document.getElementById("staff-login-form");
if (staffLoginForm) {
  const passcodeInput = document.getElementById("staff-passcode");
  const loginFeedback = document.getElementById("login-feedback");

  staffLoginForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    loginFeedback.textContent = "";
    loginFeedback.classList.remove("error");

    try {
      const response = await fetch("/api/staff/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ passcode: passcodeInput.value })
      });

      if (!response.ok) {
        loginFeedback.textContent = "That passcode is not correct. Please try again.";
        loginFeedback.classList.add("error");
        passcodeInput.select();
        return;
      }

      window.location.assign("/admin.html");
    } catch (error) {
      loginFeedback.textContent = "Unable to contact the server. Please try again.";
      loginFeedback.classList.add("error");
    }
  });
}

const staffLogoutButton = document.getElementById("staff-logout");
if (staffLogoutButton) {
  staffLogoutButton.addEventListener("click", async () => {
    try {
      const response = await fetch("/api/staff/logout", { method: "POST" });
      if (!response.ok) {
        throw new Error("Sign out failed.");
      }
      window.location.replace("/staff-login.html");
    } catch (error) {
      window.alert("Unable to sign out. Please try again.");
    }
  });
}

function escapeHtml(str) {
  return String(str)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}