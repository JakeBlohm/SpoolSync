// Shared place picker + the Load flow. Loaded after api.js on every page that can load spools.
// SS.loadSpool(id) posts /load and, when the server asks, lets the user pick:
//   choose_target    -> which print-from slot to feed from
//   choose_displaced -> where the spool already in that slot goes (swap / a slot / a shelf / unplace)
(function () {
  const SS = window.SS;

  function spoolName(spool) {
    if (!spool) return "";
    return SS.spoolName(spool);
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

  // Two-step place chooser: first Location (Unplaced / CFS / groups / standalone slots), then -
  // for the CFS or a group with slots - a second dropdown for the slot. current = spool.place (or null).
  // Returns {element, value()} where value() is the body for POST /api/spools/{id}/move:
  // {slot_id} | {slot_id: null, group_id} (slotless group) | {slot_id: null, cfs_slot} (a CFS
  // slot, swaps with its spool) | {slot_id: null} (unplaced).
  SS.placeSelect = function (storage, current, spoolId) {
    const groups = (storage && storage.groups) || [];
    const standalone = (storage && storage.standalone) || [];
    const cfs = (storage && storage.cfs) || []; // the printer's CFS slots: {slot_no, label, spool}
    const wrap = SS.el("div", { class: "place-select" });
    const locLabel = SS.el("label", {}, "Location");
    const loc = SS.el("select", {});
    locLabel.append(loc);
    const slotLabel = SS.el("label", {}, "Slot");
    const slot = SS.el("select", {});
    slotLabel.append(slot);
    wrap.append(locLabel, slotLabel);

    function occupantText(s) {
      if (!s.spool || s.spool.id === spoolId) return "empty";
      return spoolName(s.spool) + " (swap)";
    }

    loc.append(SS.el("option", { value: "none" }, "Unplaced"));
    if (cfs.length) {
      const free = cfs.filter((s) => !s.spool).length;
      loc.append(SS.el("option", { value: "cfs" }, "CFS - " + free + " of " + cfs.length + " free"));
    }
    groups.forEach((g) => {
      const n = (g.slots || []).length;
      const extra = g.slotless ? n + " spool(s)" : (g.slots || []).filter((s) => !s.spool).length + " of " + n + " free";
      loc.append(SS.el("option", { value: "g:" + g.id }, g.name + " - " + extra));
    });
    standalone.forEach((s) => {
      loc.append(SS.el("option", { value: "s:" + s.id }, (s.label || s.name) + " - " + occupantText(s)));
    });

    function groupById(id) {
      return groups.find((g) => g.id === id);
    }

    function fillSlots(group, selectedId) {
      while (slot.firstChild) slot.removeChild(slot.firstChild);
      (group.slots || []).forEach((s) => {
        slot.append(SS.el("option", { value: String(s.id) }, (s.label || s.name) + " - " + occupantText(s)));
      });
      const firstEmpty = (group.slots || []).find((s) => !s.spool || s.spool.id === spoolId);
      const pick = selectedId || (firstEmpty && firstEmpty.id);
      if (pick) slot.value = String(pick);
    }

    function fillCfs(selectedNo) {
      while (slot.firstChild) slot.removeChild(slot.firstChild);
      cfs.forEach((s) => {
        slot.append(SS.el("option", { value: "c:" + s.slot_no }, (s.label || "CFS " + s.slot_no) + " - " + occupantText(s)));
      });
      const firstEmpty = cfs.find((s) => !s.spool || s.spool.id === spoolId);
      const pick = selectedNo || (firstEmpty && firstEmpty.slot_no);
      if (pick) slot.value = "c:" + pick;
    }

    function sync(selected) {
      const v = loc.value;
      if (v === "cfs") {
        slotLabel.hidden = false;
        fillCfs(selected);
        return;
      }
      const g = v.startsWith("g:") ? groupById(Number(v.slice(2))) : null;
      slotLabel.hidden = !(g && !g.slotless);
      if (g && !g.slotless) fillSlots(g, selected);
    }

    // preselect where the spool is now
    const curSlot = current && current.kind === "storage" ? current.slot_id : null;
    const curCfs = current && current.kind === "cfs" && cfs.length ? current.slot_no : null;
    if (curCfs) {
      loc.value = "cfs";
      sync(curCfs);
    } else if (curSlot) {
      const inStandalone = standalone.find((s) => s.id === curSlot);
      const inGroup = groups.find((g) => (g.slots || []).some((s) => s.id === curSlot));
      if (inStandalone) loc.value = "s:" + curSlot;
      else if (inGroup) loc.value = "g:" + inGroup.id;
    }
    if (!curCfs) sync(curSlot);
    loc.addEventListener("change", () => sync(null));

    return {
      element: wrap,
      value() {
        const v = loc.value;
        if (v === "cfs") return { slot_id: null, cfs_slot: Number(String(slot.value).slice(2)) || null };
        if (v.startsWith("s:")) return { slot_id: Number(v.slice(2)) };
        if (v.startsWith("g:")) {
          const g = groupById(Number(v.slice(2)));
          if (g && g.slotless) return { slot_id: null, group_id: g.id };
          return { slot_id: Number(slot.value) || null };
        }
        return { slot_id: null };
      },
      // true if the choice differs from where the spool is now
      changed() {
        const v = this.value();
        if (v.cfs_slot) return v.cfs_slot !== curCfs;
        if (curCfs) return true; // in the CFS now, going elsewhere
        if (v.group_id) return !(current && current.kind === "storage" && groupById(v.group_id) &&
          (groupById(v.group_id).slots || []).some((s) => s.id === current.slot_id));
        return (v.slot_id || null) !== (curSlot || null);
      },
    };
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
        else if (r.pending) SS.showInfo("Ready to load " + spoolName(r.spool) + " - press Load on the printer and feed it. SpoolSync notices when it's loaded.");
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
