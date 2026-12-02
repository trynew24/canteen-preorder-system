const $d = (id) => document.getElementById(id);

function deskCard(o, canHandOver) {
  return `<article class="order">
    <div class="order-head"><span class="order-id">${esc(o.order_id)}</span>${statusBadge(o.status)}</div>
    <div class="muted">${esc(o.student_name)} (${esc(o.login_id)}) · ${esc(o.slot)} (${esc(o.slot_date)}) · <strong>${esc(o.pickup_desk)}</strong></div>
    <ul>${o.items.map((i) => `<li>${i.quantity} × ${esc(i.dish_name)}</li>`).join("")}</ul>
    ${canHandOver ? `<div class="order-actions"><button class="btn btn-primary btn-sm" type="button" data-handover="${esc(o.order_id)}">Mark picked up</button></div>` : ""}
  </article>`;
}

async function refreshDesk() {
  try {
    const d = await api("/api/desk/ready");
    $d("desk-ready").innerHTML = d.ready.length
      ? d.ready.map((o) => deskCard(o, true)).join("")
      : '<p class="empty">No orders waiting for pickup.</p>';
    $d("desk-picked").innerHTML = d.picked_up.length
      ? d.picked_up.map((o) => deskCard(o, false)).join("")
      : '<p class="empty">No orders picked up yet.</p>';
    $d("desk-updated").textContent = "Updated " + new Date().toLocaleTimeString();
  } catch (e) { $d("desk-updated").textContent = e.message; }
}

$d("verify-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const box = $d("verify-result"), input = $d("verify-token");
  try {
    const d = await api("/api/admin/verify", { token: input.value });
    box.className = "verify-result ok";
    box.textContent = `${d.order.order_id} handed over to ${d.order.student_name}: ` +
      d.order.items.map((i) => i.quantity + " × " + i.dish_name).join(", ") + ".";
    input.value = "";
  } catch (err) { box.className = "verify-result bad"; box.textContent = err.message; }
  input.focus();
  refreshDesk();
});

document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-handover]");
  if (!b) return;
  try {
    const d = await api("/api/admin/verify", { token: b.dataset.handover });
    toast(`${d.order.order_id} handed over to ${d.order.student_name}.`);
  } catch (err) { toast(err.message, true); }
  refreshDesk();
});

refreshDesk();
setInterval(() => { if (!document.hidden) refreshDesk(); }, 4000);
