// Shared place picker + the Load flow. Loaded after api.js on every page that can load spools.
// SS.loadSpool(id) posts /load and, when the server asks, lets the user pick:
//   choose_target    -> which print-from slot to feed from
//   choose_displaced -> where the spool already in that slot goes (swap / a slot / a shelf / unplace)
(function () {
  const SS = window.SS;

  function spoolName(spool) {
    if (!spool) return "";
    return spool.label || spool.colour_name || "Spool " + spool.id;
  }

  function dialog() {
    let d = document.getElementById("place-dialog");
    if (d) return d;
    d = SS.el("dialog", { id: "place-dialog", class: "place-dialog" });
    document.body.append(d);
    return d;
  }

  function clear(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
  }

  function choiceButton(text, sub, onClick, disabled) {
    const b = SS.el("button", { type: "button", class: "btn place-choice" });
    b.append(SS.el("span", { class: "place-choice-main" }, text));
    if (sub) b.append(SS.el("span", { class: "meta" }, sub));
    if (disabled) b.disabled = true;
    else b.addEventListener("click", onClick);
    return b;
  }

  function slotSub(slot) {
    return slot.spool ? spoolName(slot.spool) + (slot.feeding ? " (feeding)" : "") : "Empty";
  }

  // Generic picker. screens = function(render, finish) that draws into the dialog.
  function openPicker(title, message, draw) {
    const d = dialog();
    return new Promise((resolve) => {
      let done = false;
      function finish(value) {
        if (done) return;
        done = true;
        d.close();
        resolve(value);
      }
      function render(subtitle, buttons, back) {
        clear(d);
        d.append(SS.el("h2", {}, title));
        if (message) d.append(SS.el("p", { class: "meta" }, message));
        if (subtitle) d.append(SS.el("h3", {}, subtitle));
        const list = SS.el("div", { class: "place-list" });
        buttons.forEach((b) => list.append(b));
        d.append(list);
        const actions = SS.el("div", { class: "dialog-actions" });
        if (back) actions.append(SS.el("button", { type: "button", class: "btn", onclick: back }, "Back"));
        actions.append(SS.el("button", { type: "button", class: "btn", onclick: () => finish(null) }, "Cancel"));
        d.append(actions);
      }
      d.onclose = () => finish(null);
      draw(render, finish);
      if (!d.open) d.showModal();
    });
  }

  // Pick one of a flat list of slots (the allowed print-from slots).
  SS.pickSlot = function (title, message, slots) {
    return openPicker(title, message, (render, finish) => {
      render(
        "",
        slots.map((slot) => choiceButton(slot.label || slot.name, slotSub(slot), () => finish({ id: slot.id })))
      );
    });
  };

  // Pick anywhere in storage: groups -> slots (slotless groups are one tap), plus standalone
  // slots and any extra choices (e.g. Swap, Unplace). Occupied slots are disabled unless
  // allowOccupied. Resolves {mode:"slot",id} | {mode:"group",id} | extra.value | null.
  SS.pickPlace = function (title, message, places, extras, allowOccupied) {
    const groups = (places && places.groups) || [];
    const standalone = (places && places.standalone) || [];
    return openPicker(title, message, (render, finish) => {
      function top() {
        const buttons = (extras || []).map((x) => choiceButton(x.label, x.sub || "", () => finish(x.value)));
        groups.forEach((g) => {
          if (g.slotless) {
            buttons.push(choiceButton(g.name, (g.slots || []).length + " spool(s) - no slots", () =>
              finish({ mode: "group", id: g.id })
            ));
          } else {
            const free = (g.slots || []).filter((s) => !s.spool).length;
            buttons.push(choiceButton(g.name, free + " of " + (g.slots || []).length + " free", () => groupScreen(g)));
          }
        });
        standalone.forEach((s) => {
          buttons.push(choiceButton(s.label || s.name, slotSub(s), () => finish({ mode: "slot", id: s.id }),
            Boolean(s.spool) && !allowOccupied));
        });
        if (!buttons.length) buttons.push(SS.el("p", { class: "meta" }, "No storage set up yet - add it on the Storage page."));
        render("", buttons);
      }
      function groupScreen(g) {
        render(
          g.name,
          (g.slots || []).map((s) =>
            choiceButton(s.label || s.name, slotSub(s), () => finish({ mode: "slot", id: s.id }),
              Boolean(s.spool) && !allowOccupied)
          ),
          top
        );
      }
      top();
    });
  };

  function printerNote(printer) {
    if (!printer || printer.ok || printer.skipped) return "";
    return "Loaded - but the printer's filament setting wasn't changed: " + (printer.message || "printer not reachable");
  }

  // Full Load flow. Resolves the final server answer, or null if the user cancelled.
  SS.loadSpool = async function (spoolId) {
    let body = {};
    for (let step = 0; step < 4; step += 1) {
      const r = await SS.api("/api/spools/" + spoolId + "/load", { method: "POST", body });
      if (r.status === "loaded") {
        const note = printerNote(r.printer);
        if (note) SS.showError(note);
        return r;
      }
      if (r.status === "choose_target") {
        const pick = await SS.pickSlot(
          "Load " + spoolName(r.spool),
          "Which slot will it feed the printer from?",
          r.options || []
        );
        if (!pick) return null;
        body = { target_slot_id: pick.id };
        continue;
      }
      if (r.status === "choose_displaced") {
        const extras = [];
        if (r.can_swap) {
          extras.push({
            label: "Swap",
            sub: spoolName(r.occupant) + " goes to " + ((r.spool.place && r.spool.place.label) || "its old place"),
            value: { mode: "swap" },
          });
        }
        extras.push({ label: "Unplace", sub: "Don't track where it goes", value: { mode: "unplace" } });
        const pick = await SS.pickPlace(
          "Where does " + spoolName(r.occupant) + " go?",
          (r.target && r.target.label ? r.target.label : "That slot") + " is taken by " + spoolName(r.occupant) + ".",
          r.places,
          extras,
          false
        );
        if (!pick) return null;
        body = { target_slot_id: r.target.id, displaced: pick };
        continue;
      }
      throw new Error("Unexpected answer from the server");
    }
    throw new Error("Load needed too many steps");
  };
})();
