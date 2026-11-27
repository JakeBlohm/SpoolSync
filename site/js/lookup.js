// Filament database lookup (SpoolmanDB): type "sunlu matte petg black", pick a result.
// SS.filamentLookup({ onPick(row), placeholder }) -> element
(function () {
  const SS = window.SS;

  SS.filamentLookup = function (opts) {
    const o = opts || {};
    const box = SS.el("div", { class: "lookup" });
    const input = SS.el("input", {
      type: "search",
      class: "lookup-input",
      placeholder: o.placeholder || "Look up a filament - e.g. sunlu matte petg black",
      autocomplete: "off",
    });
    const list = SS.el("div", { class: "lookup-list", role: "listbox" });
    list.hidden = true;
    box.append(input, list);
    let timer = null;
    let seq = 0;

    function close() {
      list.hidden = true;
    }

    async function search() {
      const q = input.value.trim();
      if (q.length < 2) {
        list.textContent = "";
        close();
        return;
      }
      const mine = ++seq;
      let rows = [];
      try {
        rows = o.lines
          ? await SS.api("/api/catalog/lines?q=" + encodeURIComponent(q))
          : await SS.api("/api/catalog/search?limit=40&q=" + encodeURIComponent(q));
      } catch (err) {
        SS.showError(err.message);
        return;
      }
      if (mine !== seq) return;
      list.textContent = "";
      if (!rows.length) {
        list.append(SS.el("div", { class: "lookup-empty meta" }, "Nothing found - try fewer words (brand + material + colour)."));
      }
      rows.forEach((r) => {
        const item = SS.el("button", { type: "button", class: "lookup-item", role: "option" });
        if (o.lines) {
          const dots = SS.el("div", { class: "lookup-dots" });
          (r.hexes || []).forEach((h) => {
            const d = SS.el("span", {});
            d.style.background = h;
            dots.append(d);
          });
          const t = SS.el("div", { class: "lookup-text" });
          t.append(SS.el("div", { class: "lookup-title" }, r.name), SS.el("div", { class: "meta" }, [
            r.colours + " colour" + (r.colours === 1 ? "" : "s"),
            r.net_weight_g ? r.net_weight_g + " g" : "",
            r.spool_weight_g ? "spool " + Math.round(r.spool_weight_g) + " g" : "",
            r.nozzle_temp ? r.nozzle_temp + "°" + (r.bed_temp ? " / " + r.bed_temp + "°" : "") : "",
          ].filter(Boolean).join(" · ")));
          item.append(dots, t);
          item.addEventListener("click", () => {
            close();
            input.value = r.name;
            if (o.onPick) o.onPick(r);
          });
          list.append(item);
          return;
        }
        const chip = SS.swatch({ colour_hex: r.colour_hex, colour_name: r.colour_name, finish: r.finish }, "md");
        if (r.colour_hexes && r.colour_hexes.length > 1) {
          chip.style.background = "linear-gradient(135deg," + r.colour_hexes.join(",") + ")";
        }
        const text = SS.el("div", { class: "lookup-text" });
        text.append(
          SS.el("div", { class: "lookup-title" }, r.preset_name + " · " + r.colour_name),
          SS.el("div", { class: "meta" }, [
            r.net_weight_g ? r.net_weight_g + " g" : "",
            r.spool_weight_g ? "spool " + Math.round(r.spool_weight_g) + " g" : "",
            r.nozzle_temp ? r.nozzle_temp + "°" + (r.bed_temp ? " / " + r.bed_temp + "°" : "") : "",
            r.finish ? SS.cap(r.finish) : "",
          ].filter(Boolean).join(" · "))
        );
        item.append(chip, text);
        item.addEventListener("click", () => {
          close();
          input.value = r.preset_name + " " + r.colour_name;
          if (o.onPick) o.onPick(r);
        });
        list.append(item);
      });
      list.hidden = false;
    }

    input.addEventListener("input", () => {
      clearTimeout(timer);
      timer = setTimeout(search, 200);
    });
    input.addEventListener("focus", () => {
      if (list.childNodes.length && input.value.trim().length >= 2) list.hidden = false;
    });
    input.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && !list.hidden) {
        e.preventDefault();
        e.stopPropagation();
        close();
      }
      if (e.key === "Enter") {
        e.preventDefault();
        const first = list.querySelector(".lookup-item");
        if (first) first.click();
      }
    });
    document.addEventListener("click", (e) => {
      if (!box.contains(e.target)) close();
    });
    box.reset = () => {
      input.value = "";
      list.textContent = "";
      close();
    };
    return box;
  };
})();

// Colour chooser for one preset: every colour the filament comes in (from the database) plus
// the user's own saved colours, and "Not listed" to make a new one (saved to the preset as "user").
// SS.colourChooser() -> element with .load(presetId, current) and .value() -> {hex, name, finish, newColour}
(function () {
  const SS = window.SS;

  SS.colourChooser = function () {
    const root = SS.el("div", { class: "colour-chooser" });
    const head = SS.el("div", { class: "cc-head meta" });
    const grid = SS.el("div", { class: "cc-grid" });
    const custom = SS.el("div", { class: "cc-custom" });
    custom.hidden = true;
    const hex = SS.el("input", { type: "color", value: "#000000" });
    const name = SS.el("input", { type: "text", placeholder: "Colour name" });
    const finish = SS.el("select", {});
    SS.FINISHES.forEach((f) => finish.append(SS.el("option", { value: f }, f ? SS.cap(f) : "Plain / auto")));
    const styleSel = SS.el("select", {});
    SS.COLOUR_STYLES.forEach(([v, label]) => styleSel.append(SS.el("option", { value: v }, label)));
    const extra = SS.el("div", { class: "cc-extra" });   // 2nd..6th colour for multi-colour
    const preview = SS.el("span", { class: "cc-preview" });
    let extraInputs = [];
    function addExtra(value) {
      if (extraInputs.length >= 5) return;
      const i = SS.el("input", { type: "color", value: value || "#ffffff", title: "Colour " + (extraInputs.length + 2) });
      i.addEventListener("input", drawPreview);
      extraInputs.push(i);
      extra.insertBefore(i, addBtn);
      syncExtra();
    }
    const addBtn = SS.el("button", { type: "button", class: "btn small" }, "＋ colour");
    const delBtn = SS.el("button", { type: "button", class: "btn small" }, "－");
    addBtn.addEventListener("click", () => addExtra());
    delBtn.addEventListener("click", () => {
      const min = styleSel.value === "multi" ? 0 : 1;
      if (extraInputs.length > min) { extraInputs.pop().remove(); syncExtra(); }
    });
    extra.append(SS.el("span", { class: "meta" }, "More colours:"), addBtn, delBtn, preview);
    function customHexes() { return [hex.value, ...extraInputs.map((i) => i.value)]; }
    function drawPreview() {
      preview.textContent = "";
      preview.append(SS.swatch({ colour_hex: hex.value, colour_style: styleSel.value, colours: customHexes() }, "md"));
    }
    function syncExtra() {
      const multi = styleSel.value !== "";
      extra.hidden = !multi;
      if (multi && styleSel.value !== "multi" && extraInputs.length < 1) addExtra();
      addBtn.disabled = extraInputs.length >= 5;
      drawPreview();
    }
    styleSel.addEventListener("change", syncExtra);
    const save = SS.el("input", { type: "checkbox" });
    save.checked = true;
    save.defaultChecked = true; // survives form.reset()
    const row = SS.el("div", { class: "colour-row" });
    const l1 = SS.el("label", {}, "Colour");
    l1.append(hex);
    const l2 = SS.el("label", {}, "Name");
    l2.append(name);
    row.append(l1, l2);
    const l3 = SS.el("label", {}, "Finish");
    l3.append(finish);
    const l5 = SS.el("label", {}, "Colour type");
    l5.append(styleSel);
    const l4 = SS.el("label", { class: "check-row" });
    l4.append(save, " Save this colour to the filament (tagged user) so it's in the list next time");
    custom.append(row, l5, extra, l3, l4);
    hex.addEventListener("input", drawPreview);
    root.append(head, grid, custom);

    let selected = null; // {hex, name, finish, source}
    let presetId = null;
    hex.addEventListener("input", () => {
      name.placeholder = SS.colourName(hex.value) || "Colour name";
    });

    function tile(c, label) {
      const b = SS.el("button", { type: "button", class: "cc-tile", title: c.name + (c.hex ? " · " + c.hex : "") });
      const chip = SS.swatch({ colour_hex: c.hex, colour_name: c.name, finish: c.finish,
        colour_style: c.style || "", colours: c.hexes }, "md");
      b.append(chip, SS.el("span", { class: "cc-name" }, label || c.name));
      if (c.source === "user") b.append(SS.el("span", { class: "badge muted cc-tag" }, "user"));
      b.addEventListener("click", () => choose(c, b));
      return b;
    }

    function choose(c, b) {
      grid.querySelectorAll(".cc-tile").forEach((t) => t.classList.toggle("on", t === b));
      if (c === "custom") {
        selected = null;
        custom.hidden = false;
        name.focus();
        return;
      }
      custom.hidden = true;
      selected = c;
    }

    root.load = async function (id, current) {
      presetId = id;
      grid.textContent = "";
      head.textContent = "Loading colours…";
      selected = null;
      custom.hidden = true;
      let data = { colours: [], user: [], line: "" };
      try {
        if (id) data = await SS.api("/api/presets/" + id + "/colours");
      } catch (err) {
        SS.showError(err.message);
      }
      const all = [...data.user, ...data.colours];
      head.textContent = data.line
        ? data.colours.length + " colours from the database for " + data.line + (data.user.length ? " · " + data.user.length + " of yours" : "")
        : all.length
          ? "Your colours for this filament"
          : "This filament isn't linked to the database - add the colour yourself (or link it on the Presets page).";
      let chosenTile = null;
      const cur = current && current.hex ? current : null;
      all.forEach((c) => {
        const t = tile(c);
        grid.append(t);
        if (cur && !chosenTile && c.hex.toLowerCase() === cur.hex.toLowerCase() &&
            (c.style || "") === (cur.style || "") &&
            (!cur.name || c.name.toLowerCase() === cur.name.toLowerCase() || c.source === "database")) {
          chosenTile = [c, t];
        }
      });
      if (cur && !chosenTile) {
        const c = { hex: cur.hex, name: cur.name || SS.colourName(cur.hex), finish: cur.finish || "",
          style: cur.style || "", hexes: cur.hexes, source: "current" };
        const t = tile(c, (c.name || "Current") + " (now)");
        grid.prepend(t);
        chosenTile = [c, t];
      }
      const add = SS.el("button", { type: "button", class: "cc-tile cc-add" }, SS.el("span", { class: "cc-plus" }, "＋"), SS.el("span", { class: "cc-name" }, "Not listed"));
      add.addEventListener("click", () => choose("custom", add));
      grid.append(add);
      hex.value = cur ? cur.hex.toLowerCase() : "#000000";
      name.value = "";
      finish.value = "";
      styleSel.value = "";
      extraInputs.forEach((i) => i.remove());
      extraInputs = [];
      syncExtra();
      name.placeholder = SS.colourName(hex.value) || "Colour name";
      if (chosenTile) choose(chosenTile[0], chosenTile[1]);
      else if (!all.length) choose("custom", add);
    };

    root.value = function () {
      if (selected) {
        const style = selected.style || "";
        return { hex: selected.hex, name: selected.name, finish: selected.finish || "", style,
          hexes: style ? (selected.hexes || [selected.hex]) : [], newColour: false };
      }
      if (custom.hidden) return null;
      const style = styleSel.value;
      return { hex: hex.value, name: name.value.trim() || SS.colourName(hex.value), finish: finish.value,
        style, hexes: style ? customHexes() : [], newColour: save.checked };
    };

    // save a "Not listed" colour to the preset (when asked) - call after the spool is saved
    root.commit = async function () {
      const v = root.value();
      if (v && v.newColour && presetId) {
        await SS.api("/api/presets/" + presetId + "/colours", { method: "POST",
          body: { name: v.name, hex: v.hex, finish: v.finish, style: v.style, hexes: v.hexes } });
      }
    };
    return root;
  };
})();
