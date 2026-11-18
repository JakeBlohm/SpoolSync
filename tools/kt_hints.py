#!/usr/bin/env python3
"""kt_hints.py - turn Kotlin 'Unresolved reference: X' errors into the correct import.

Usage: python3 tools/kt_hints.py <gradle.log>
Prints one 'KT HINT:' line per unresolved name, e.g.
  KT HINT: Alignment -> import androidx.compose.ui.Alignment
  KT HINT: menuAnchor -> member of androidx.compose.material3.ExposedDropdownMenuBoxScope: ...
Looks names up in an index of every jar in ~/.gradle/caches (+ the SDK android.jar), built
once and cached in ~/.cache/kt_hints/. Read-only; never edits code. Always exits 0.
"""
import glob, hashlib, json, os, re, struct, sys, zipfile

CACHE = os.path.expanduser("~/.cache/kt_hints")


def jars():
    g = os.path.expanduser("~/.gradle/caches")
    out = [p for p in glob.glob(f"{g}/transforms-*/**/*.jar", recursive=True)
           + glob.glob(f"{g}/modules-2/files-2.1/**/*.jar", recursive=True)
           if not p.endswith(("lint.jar", "-sources.jar", "-javadoc.jar"))]
    sdk = os.environ.get("ANDROID_HOME") or os.path.expanduser("~/Android/Sdk")
    out += sorted(glob.glob(f"{sdk}/platforms/android-*/android.jar"))[-1:]
    return sorted(set(out))


def parse_class(data):
    """-> (class_name, access, [(method_name, access)]) or None."""
    if data[:4] != b"\xca\xfe\xba\xbe":
        return None
    i, n = 10, struct.unpack(">H", data[8:10])[0]
    utf, cls, k = {}, {}, 1
    while k < n:
        tag = data[i]
        if tag == 1:
            ln = struct.unpack(">H", data[i + 1:i + 3])[0]
            utf[k] = data[i + 3:i + 3 + ln].decode("utf-8", "replace"); i += 3 + ln
        elif tag == 7:
            cls[k] = struct.unpack(">H", data[i + 1:i + 3])[0]; i += 3
        elif tag in (8, 16, 19, 20):
            i += 3
        elif tag == 15:
            i += 4
        elif tag in (3, 4, 9, 10, 11, 12, 17, 18):
            i += 5
        elif tag in (5, 6):
            i += 9; k += 1
        else:
            return None
        k += 1
    acc, this = struct.unpack(">HH", data[i:i + 4]); i += 6
    ni = struct.unpack(">H", data[i:i + 2])[0]; i += 2 + 2 * ni

    def members(i):
        cnt = struct.unpack(">H", data[i:i + 2])[0]; i += 2; res = []
        for _ in range(cnt):
            a, nm, _d, na = struct.unpack(">HHHH", data[i:i + 8]); i += 8
            for _ in range(na):
                i += 6 + struct.unpack(">I", data[i + 2:i + 6])[0]
            res.append((utf.get(nm, ""), a))
        return i, res
    i, _fields = members(i)
    _, methods = members(i)
    return utf.get(cls.get(this), ""), acc, methods


def add(idx, name, hint):
    lst = idx.setdefault(name, [])
    if hint not in lst and len(lst) < 8:
        lst.append(hint)


def build(paths):
    idx = {}
    for p in paths:
        try:
            z = zipfile.ZipFile(p)
        except Exception:
            continue
        for e in z.namelist():
            if not e.endswith(".class") or e.startswith(("META-INF", "java/", "javax/", "sun/")):
                continue
            try:
                r = parse_class(z.read(e))
            except Exception:
                continue
            if not r or not r[0]:
                continue
            cname, acc, methods = r
            if not acc & 0x0001 or acc & 0x1000:  # public, not synthetic
                continue
            pkg, _, simple = cname.rpartition("/")
            parts = simple.split("$")
            if any(not s or s[0].isdigit() for s in parts):
                continue
            fq = (pkg.replace("/", ".") + "." + ".".join(parts)).lstrip(".")
            if parts[-1] not in ("Companion", "DefaultImpls", "WhenMappings"):
                add(idx, parts[-1], "import " + fq)
            facade = len(parts) == 1 and simple.endswith("Kt")
            scope = parts[-1].endswith("Scope")
            android = pkg.startswith("android/")
            for m, macc in methods:
                if not macc & 0x0001 or macc & 0x1000 or "$" in m or m.startswith("<"):
                    continue
                m = m.split("-")[0]  # Compose mangles inline-class params: Foo-_5eSR_E
                if not m:
                    continue
                names = [m]
                if re.match(r"get[A-Z]", m):
                    names.append(m[3].lower() + m[4:])
                    names.append(m[3:])  # extension val like Icons.Filled.Add -> getAdd
                for nm in names:
                    if facade and macc & 0x0008:
                        add(idx, nm, "import " + pkg.replace("/", ".") + "." + nm)
                    elif (scope or android) and not macc & 0x0008:
                        add(idx, nm, "member of " + fq)
    return idx


def load_index():
    paths = jars()
    sig = hashlib.sha1("\n".join(f"{p}:{os.path.getmtime(p)}" for p in paths).encode()).hexdigest()
    f = os.path.join(CACHE, "index.json")
    try:
        d = json.load(open(f))
        if d.get("sig") == sig:
            return d["idx"]
    except Exception:
        pass
    idx = build(paths)
    os.makedirs(CACHE, exist_ok=True)
    json.dump({"sig": sig, "idx": idx}, open(f, "w"))
    return idx


def rank(h):
    if ".icons.filled." in h:
        return (-1, len(h))
    order = ("import androidx.compose", "member of androidx.compose", "import android.",
             "import androidx.", "import kotlinx.", "import kotlin.")
    for i, pre in enumerate(order):
        if h.startswith(pre):
            return (i, len(h))
    return (len(order), len(h))


def main():
    text = open(sys.argv[1], errors="replace").read() if len(sys.argv) > 1 else sys.stdin.read()
    names = []
    for n in re.findall(r"Unresolved reference: `?([A-Za-z_]\w*)", text):
        if n not in names:
            names.append(n)
    if not names:
        return
    try:
        idx = load_index()
    except Exception as e:
        print(f"(kt_hints: index failed: {e})")
        return
    for n in names[:15]:
        hints = sorted(idx.get(n, []), key=rank)
        if not hints:
            print(f"KT HINT: {n} -> not in any dependency jar: it is a typo, a name you must "
                  f"define yourself, or an API that does not exist - do not just re-import it")
            continue
        h = hints[0]
        if h.startswith("member of"):
            scope = h.split()[-1]
            parent = scope.rsplit(".", 1)[-1].removesuffix("Scope")
            if scope.endswith("Scope"):
                print(f"KT HINT: {n} -> {h}: call it only inside the {parent} {{ ... }} lambda, "
                      f"with NO import (delete any 'import ...{n}' line)")
            else:
                print(f"KT HINT: {n} -> {h}: call it on an instance of that class, "
                      f"with NO import of {n}")
        else:
            alts = ", ".join(x for x in hints[1:3] if x.startswith("import"))
            print(f"KT HINT: {n} -> {h}" + (f"   (other matches: {alts})" if alts else ""))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"(kt_hints failed: {e})")
