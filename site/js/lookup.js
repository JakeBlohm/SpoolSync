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
        rows = await SS.api("/api/catalog/search?limit=40&q=" + encodeURIComponent(q));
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
