"""Tests for site/js/dashboard_helpers.js – exercises every exported DH function via Node."""
import subprocess
from pathlib import Path

HELPERS = Path(__file__).parent.parent / "site" / "js" / "dashboard_helpers.js"

_PREAMBLE = """
globalThis.window = globalThis;
globalThis.document = {
  createElement: (tag) => ({
    tagName: tag, style: {}, className: "", children: [],
    append: function(...args) { this.children.push(...args); },
    setAttribute: function(k, v) { this[k] = v; },
    addEventListener: function() {},
    disabled: false, value: "", textContent: "",
  }),
  createTextNode: (t) => ({ nodeType: 3, text: t }),
};
globalThis.SS = {
  el: (tag, attrs = {}, ...children) => {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (k === "class") node.className = v;
      else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
      else node.setAttribute(k, v);
    }
    for (const c of children) node.append(c);
    return node;
  },
  api: async () => { throw new Error("no network"); },
  grams: (g) => g == null ? "?" : Math.round(g) + " g",
  showError: () => {},
  clearError: () => {},
};
"""


def _run(code: str) -> str:
    src = _PREAMBLE + HELPERS.read_text() + code
    r = subprocess.run(["node", "-e", src], capture_output=True, text=True, timeout=15)
    if r.returncode != 0:
        raise AssertionError(f"JS assertion failed:\n{r.stderr}")
    return r.stdout.strip()


def test_normalizeSlot():
    out = _run("""
const DH = window.DH;
let r = DH.normalizeSlot({slot_no:1, present:true, spool:{id:1}, needs_match:false, colour_hex:"#FF0000", label:"1A"});
if (r.n !== 1) throw new Error("n");
if (r.present !== true) throw new Error("present");
if (r.spool === null) throw new Error("spool");
if (r.needs_match !== false) throw new Error("needs_match");
if (r.colour_hex !== "#FF0000") throw new Error("colour_hex");
if (r.label !== "1A") throw new Error("label");
r = DH.normalizeSlot(null);
if (r.present !== false) throw new Error("null present");
if (r.spool !== null) throw new Error("null spool");
r = DH.normalizeSlot({slot_no:2, present:true, spool:null, needs_match:true});
if (r.needs_match !== true) throw new Error("nm true");
if (r.present !== true) throw new Error("nm present");
console.log("OK");
""")
    assert out == "OK"


def test_collectSlotNumbers():
    out = _run("""
const DH = window.DH;
let r = DH.collectSlotNumbers([{slot_no:1},{slot_no:2},{slot_no:3}]);
if (JSON.stringify(r) !== "[1,2,3,0]") throw new Error("arr: "+JSON.stringify(r));
r = DH.collectSlotNumbers({"1":{},"3":{}});
if (JSON.stringify(r) !== "[1,3,0]") throw new Error("obj: "+JSON.stringify(r));
r = DH.collectSlotNumbers([]);
if (JSON.stringify(r) !== "[0]") throw new Error("empty: "+JSON.stringify(r));
r = DH.collectSlotNumbers([{slot_no:0},{slot_no:1}]);
if (JSON.stringify(r) !== "[1,0]") throw new Error("zero last: "+JSON.stringify(r));
console.log("OK");
""")
    assert out == "OK"


def test_remainingG():
    out = _run("""
const DH = window.DH;
if (DH.remainingG({spool:{remaining_g:500}}) !== 500) throw new Error("basic");
if (DH.remainingG({spool:{remaining_grams:300}}) !== 300) throw new Error("grams key");
if (DH.remainingG({spool:{}}) !== 0) throw new Error("empty");
if (DH.remainingG({spool:null}) !== 0) throw new Error("null spool");
if (DH.remainingG({}) !== 0) throw new Error("no spool");
console.log("OK");
""")
    assert out == "OK"


def test_isLow():
    out = _run("""
const DH = window.DH;
if (DH.isLow({spool:{low:true, remaining_g:500}}) !== true) throw new Error("low flag");
if (DH.isLow({spool:{remaining_g:50, low_threshold_g:100}}) !== true) throw new Error("below");
if (DH.isLow({spool:{remaining_g:200, low_threshold_g:100}}) !== false) throw new Error("above");
if (DH.isLow({spool:{remaining_g:50}}) !== false) throw new Error("no threshold");
console.log("OK");
""")
    assert out == "OK"


def test_neededItems():
    out = _run("""
const DH = window.DH;
if (DH.neededItems(null).length !== 0) throw new Error("null");
let arr = [{slot_no:1, needed_g:10}];
if (DH.neededItems(arr) !== arr) throw new Error("array passthrough");
let r = DH.neededItems({"1":12.5,"2":8});
if (r.length !== 2) throw new Error("obj len");
if (r[0].slot_no !== "1" || r[0].needed_g !== 12.5) throw new Error("obj[0]");
r = DH.neededItems({"1":{needed_g:5, label:"Slot 1A"}});
if (r[0].slot_no !== "1") throw new Error("nested slot_no");
if (r[0].needed_g !== 5) throw new Error("nested needed_g");
console.log("OK");
""")
    assert out == "OK"


def test_debounce():
    out = _run("""
const DH = window.DH;
let calls = 0;
const fn = () => { calls++; };
DH.debounce(fn, 50);
DH.debounce(fn, 50);
DH.debounce(fn, 50);
if (calls !== 0) throw new Error("called too early: " + calls);
setTimeout(() => {
  if (calls !== 1) throw new Error("expected 1 call after debounce, got " + calls);
  console.log("OK");
}, 120);
""")
    assert out == "OK"


def test_emptyCard():
    out = _run("""
const DH = window.DH;
const card = DH.emptyCard(3, "1C");
if (card.className !== "card slot empty") throw new Error("class: " + card.className);
if (card.children.length !== 2) throw new Error("children: " + card.children.length);
console.log("OK");
""")
    assert out == "OK"


def test_assignRow():
    out = _run("""
const DH = window.DH;
let reloaded = false;
const row = DH.assignRow(2, [{id:10, label:"Test Spool"}], async () => { reloaded = true; });
if (row.className !== "slot-assign") throw new Error("class: " + row.className);
if (row.children.length !== 2) throw new Error("children: " + row.children.length);
const select = row.children[0];
if (select.tagName !== "select") throw new Error("first child not select");
const btn = row.children[1];
if (btn.tagName !== "button") throw new Error("second child not button");
// empty spools -> disabled
const row2 = DH.assignRow(1, [], null);
if (row2.children[0].disabled !== true) throw new Error("select should be disabled");
if (row2.children[1].disabled !== true) throw new Error("button should be disabled");
console.log("OK");
""")
    assert out == "OK"
