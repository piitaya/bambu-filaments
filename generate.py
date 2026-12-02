#!/usr/bin/env python3
"""Generate filaments.json mapping Bambu Lab RFID variant IDs to SpoolmanDB filament IDs."""

import json
import re
import subprocess
import urllib.request
from collections import Counter
from pathlib import Path

RFID_REPO_URL = "https://github.com/queengooborg/Bambu-Lab-RFID-Library.git"
RFID_README_URL = "https://raw.githubusercontent.com/queengooborg/Bambu-Lab-RFID-Library/main/README.md"
RFID_CACHE_DIR = Path(".cache/rfid-library")
SPOOLMAN_URL = "https://donkie.github.io/SpoolmanDB/filaments.json"
BAMBU_COLORS_URL = "https://raw.githubusercontent.com/bambulab/BambuStudio/master/resources/profiles/BBL/filament/filaments_color_codes.json"
MANUAL_ADDITIONS_FILE = "manual_additions.json"

# Map RFID section -> (spoolmandb_material, name_prefix, name_suffix)
# None = no SpoolmanDB equivalent
MATERIAL_MAP = {
    "PLA Basic": ("PLA", "", ""),
    "PLA Matte": ("PLA", "Matte ", ""),
    "PLA Silk+": ("PLA", "Silk+ ", ""),
    "PLA Glow": ("PLA", "Glow ", ""),
    "PLA Translucent": ("PLA", "Translucent ", ""),
    "PLA Galaxy": ("PLA", "", " Galaxy"),
    "PLA Sparkle": ("PLA", "", ""),
    "PLA Metal": ("PLA", "", ""),
    "PLA Marble": ("PLA", "", ""),
    "PLA Basic Gradient": ("PLA", "", ""),
    "PLA Silk Multi-Color": ("PLA", "", ""),
    "PLA Tough+": ("PLA", "Tough+ ", ""),
    "PLA Wood": ("PLA+WOOD", "", ""),
    "PLA-CF": ("PLA-CF", "", ""),
    "PLA Silk": ("PLA", "Silk ", ""),
    "PLA Aero": ("PLA", "Aero ", ""),
    "PLA Lite": ("PLA", "Lite ", ""),
    "PLA Pure": ("PLA", "Pure ", ""),
    "PLA Palette": ("PLA", "Palette ", ""),
    "PLA Tough": None,
    "PETG Basic": ("PETG", "", ""),
    "PETG HF": ("PETG", "HF ", ""),
    "PETG Matte": ("PETG", "Matte ", ""),
    "PETG Translucent": ("PETG", "", ""),
    "PETG-CF": ("PETG-CF", "", ""),
    "ABS": ("ABS", "", ""),
    "ABS-GF": ("ABS-GF", "", ""),
    "ASA": ("ASA", "", ""),
    "ASA Aero": ("ASA", "", " Aero"),
    "ASA-CF": ("ASA-CF", "", ""),
    "PC": ("PC", "", ""),
    "PC FR": ("PC", "FR ", ""),
    "TPU for AMS": ("TPU", "For AMS ", ""),
    "TPU 85A": ("TPU-85A", "", ""),
    "TPU 90A": ("TPU-90A", "", ""),
    "TPU 95A": None,
    "TPU 75A (2.85mm)": ("TPU-75A", "", ""),
    "TPU 95A HF": ("TPU-95A", "HF ", ""),
    "PAHT-CF": ("PAHT-CF", "", ""),
    "PET-CF": ("PET-CF", "", ""),
    "PPS-CF": ("PPS-CF", "", ""),
    "PA6-GF": ("PA6-GF", "", ""),
    "PA6-CF": ("PA6-CF", "", ""),
    "Support for PLA/PETG": ("PLA", "Support for PLA/PETG ", ""),
    "Support for PLA (New Version)": ("PLA", "Support for PLA ", ""),
    "Support for PLA": ("PLA", "Support for PLA ", ""),
    "Support for ABS": ("ABS", "Support for ABS", ""),
    "Support for PA/PET": ("PA", "Support for PA/PET", ""),
    "Support For PA": ("PA", "Support for PA/PET", ""),
    "PVA": ("PVA", "", ""),
}

SUPPORT_NO_COLOR = {"Support for ABS", "Support for PA/PET", "Support For PA"}

RE_SECTION = re.compile(r"^####\s+\[([^\]]+)\]", re.MULTILINE)
RE_ROW = re.compile(
    r"\|\s*\[([^\]]+)\]\([^)]*\)\s*\|"
    r"\s*(\d+)\s*\|"
    r"\s*([^|]+?)\s*\|"
    r"\s*([^|]*?)\s*\|"
)
RE_VARIANT_ID = re.compile(r"[A-Z]\d+-\w+")


# --- Helpers ---


def download(url: str) -> str:
    print(f"  {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "bambu-spoolman-db/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8")


def normalize_hex(raw: str | None) -> str | None:
    """Accept 6 or 8-char hex (with or without #), return 8-char uppercase RRGGBBAA."""
    if not raw:
        return None
    h = raw.lstrip("#").upper()
    if len(h) == 6:
        h += "FF"
    return h if len(h) == 8 else None


def normalize_hexes(raw_list) -> list[str]:
    """Normalize a list of hex strings, dropping any that don't parse."""
    return [h for h in (normalize_hex(c) for c in (raw_list or [])) if h]


def normalize_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def swap_grey_gray(name: str) -> str:
    if "Grey" in name:
        return name.replace("Grey", "Gray")
    if "Gray" in name:
        return name.replace("Gray", "Grey")
    return name


def infer_material(product: str | None) -> str | None:
    """Derive broad material (e.g. 'PLA') from product (e.g. 'PLA Aero', 'PLA-CF')."""
    if not product:
        return None
    return product.split(" ")[0].split("-")[0] or None


# --- Parsing ---


def parse_rfid_readme(markdown: str) -> list[dict]:
    """Parse RFID library README into list of {section, color, code, variant_id}."""
    entries = []
    section = None

    for line in markdown.split("\n"):
        m = RE_SECTION.match(line)
        if m:
            section = m.group(1).strip()
            continue

        if section is None:
            continue

        m = RE_ROW.search(line)
        if not m:
            continue

        color = m.group(1).strip()
        code = m.group(2).strip()
        raw_id = m.group(3).strip()

        if not raw_id or raw_id == "?":
            continue

        def add(vid):
            entries.append({"section": section, "color": color, "code": code, "variant_id": vid})

        # "A00-W01/A00-W1" or "A00-G06/A00-G1/A00-G6" -> N full IDs
        for vid in RE_VARIANT_ID.findall(raw_id):
            add(vid)

        # "S02-W0 (Old: S00-W0)" -> Old IDs are already picked up by findall above

    return entries


def fetch_rfid_repo():
    """Clone or update the RFID library locally for dump parsing."""
    if RFID_CACHE_DIR.exists():
        subprocess.run(
            ["git", "-C", str(RFID_CACHE_DIR), "pull", "--quiet", "--ff-only"],
            check=True,
        )
    else:
        RFID_CACHE_DIR.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["git", "clone", "--quiet", "--depth=1", RFID_REPO_URL, str(RFID_CACHE_DIR)],
            check=True,
        )


def _decode_string(block_hex: str) -> str:
    try:
        return bytes.fromhex(block_hex).rstrip(b"\0").decode("ascii").strip()
    except (ValueError, UnicodeDecodeError):
        return ""


def _u16_le(block: bytes, offset: int) -> int:
    if len(block) < offset + 2:
        return 0
    return int.from_bytes(block[offset:offset + 2], "little")


def _majority(values, prefer=lambda v: False):
    counts = Counter(v for v in values if v is not None)
    if not counts:
        return None
    return max(counts, key=lambda v: (counts[v], prefer(v)))


def _merge_dumps(dumps: list[dict], known_hexes: set[str]) -> dict:
    """Majority vote per field across all dumps of one variant.

    Individual tags can carry bad data (empty color, odd weight, block 4 saying
    "ABS" on an ABS-GF tag), so the value most tags agree on wins. Ties go to
    BambuStudio-known hexes and to materials consistent with the product.
    """
    products = [d["product"] for d in dumps]
    material = _majority(
        [d["material"] for d in dumps],
        lambda m: any(p.startswith(m) for p in products),
    )
    product = _majority(
        [p for p in products if material and p.startswith(material)] or products
    )
    colors = _majority(
        [tuple(d["color_hexes"]) for d in dumps],
        lambda c: bool(c) and c[0] in known_hexes,
    ) or ()
    return {
        "id": dumps[0]["id"],
        "material": material,
        "product": product,
        "color_hex": colors[0] if colors else None,
        "color_hexes": list(colors),
        "weight": _majority([d["weight"] for d in dumps]),
        "temp_min": _majority([d["temp_min"] for d in dumps]),
        "temp_max": _majority([d["temp_max"] for d in dumps]),
        "_color_hint": dumps[0]["_color_hint"],
    }


def parse_rfid_dumps(known_hexes: set[str] = frozenset()) -> list[dict]:
    """Parse all RFID tag dumps, merging every tag of a variant by majority vote.

    Block layout (per Bambu-Lab-RFID-Tag-Guide):
      Block 1: [0:8]=variant_id (MQTT tray_id_name)
      Block 2: material (e.g. "PLA")
      Block 4: product (e.g. "PLA Basic") — MQTT tray_sub_brands
      Block 5: [0:4]=color RRGGBBAA, [4:6]=weight u16
      Block 6: [8:10]=temp_max, [10:12]=temp_min (u16 LE nozzle temps)
      Block 16: [0:2]=format, [2:4]=color_count, [4:8]=second color (ABGR reversed)
    """
    fetch_rfid_repo()

    by_variant: dict[str, list[dict]] = {}

    for dump_path in sorted(RFID_CACHE_DIR.rglob("hf-mf-*-dump.json")):
        try:
            data = json.loads(dump_path.read_text())
        except (json.JSONDecodeError, OSError):
            continue

        blocks = data.get("blocks", {})
        b1_hex = blocks.get("1", "")
        b4_hex = blocks.get("4", "")
        b5_hex = blocks.get("5", "")
        if len(b1_hex) < 32 or len(b4_hex) < 32 or len(b5_hex) < 32:
            continue

        variant_id = _decode_string(b1_hex[:16])
        material = _decode_string(blocks.get("2", ""))
        product = _decode_string(b4_hex)
        if not variant_id or not product:
            continue

        try:
            b5 = bytes.fromhex(b5_hex)
            b6 = bytes.fromhex(blocks.get("6", ""))
            b16 = bytes.fromhex(blocks.get("16", ""))
        except ValueError:
            continue

        color_hex = b5[:4].hex().upper() if len(b5) >= 4 else None
        weight = _u16_le(b5, 4) or None
        temp_max = _u16_le(b6, 8) or None
        temp_min = _u16_le(b6, 10) or None

        color_hexes: list[str] = []
        if color_hex:
            color_hexes.append(color_hex)
        if len(b16) >= 8:
            fmt = _u16_le(b16, 0)
            count = _u16_le(b16, 2)
            if fmt == 2 and count >= 2:
                # Second color bytes are ABGR-reversed; reverse to get RGBA
                second = b16[4:8][::-1].hex().upper()
                if second != "00000000":
                    color_hexes.append(second)

        # Folder hint for SpoolmanDB color-name matching: <product>/<color>/<tagUID>/<file>
        color_hint = dump_path.parts[-3] if len(dump_path.parts) >= 3 else ""

        by_variant.setdefault(variant_id, []).append({
            "id": variant_id,
            "material": material or None,
            "product": product,
            "color_hexes": color_hexes,
            "weight": weight,
            "temp_min": temp_min,
            "temp_max": temp_max,
            "_color_hint": color_hint,
        })

    return [_merge_dumps(dumps, known_hexes) for dumps in by_variant.values()]


def parse_spoolman(filaments: list[dict]) -> dict[str, list[dict]]:
    """Build index: material -> [bambulab entries]."""
    index: dict[str, list[dict]] = {}
    for f in filaments:
        if f.get("id", "").startswith("bambulab_"):
            index.setdefault(f["material"], []).append(f)
    return index


def parse_bambu(data: dict) -> tuple[dict[str, dict], list[dict]]:
    """Parse BambuStudio's filaments_color_codes.json.

    Returns (by_sku, derived_entries):
      - by_sku: {fila_color_code -> {name, cols}} for SKU enrichment lookups.
      - derived_entries: variant entries derived from `fila_id` + `color_code`.
        BambuStudio 2.7+ publishes the variant ID suffix as `color_code`, with
        the prefix in `fila_id` (e.g. "GFA00" -> "A00"), giving variant IDs for
        products that haven't been RFID-dumped yet.
    """
    by_sku: dict[str, dict] = {}
    derived: list[dict] = []
    for e in data.get("data", []):
        sku = e.get("fila_color_code", "")
        name = e.get("fila_color_name", {}).get("en", "")
        cols = normalize_hexes(e.get("fila_color", []))
        if sku and name:
            by_sku[sku] = {"name": name, "cols": cols}

        fila_id = e.get("fila_id", "")
        color_code = e.get("color_code")
        if not fila_id.startswith("GF") or not color_code:
            continue
        prefix = fila_id[2:]
        if not prefix:
            continue
        derived.append({
            "id": f"{prefix}-{color_code}",
            "sku": sku or None,
            "product": e.get("fila_type", ""),
            "color_name": name,
            "color_hex": cols[0] if cols else None,
            "color_hexes": cols,
        })
    return by_sku, derived


def load_manual_additions() -> list[dict]:
    """Load locally-curated entries for filaments not yet in the upstream sources."""
    try:
        with open(MANUAL_ADDITIONS_FILE) as f:
            return json.load(f)
    except FileNotFoundError:
        return []


# --- Matching ---


def build_display_name(section: str, color: str) -> str:
    """Build expected SpoolmanDB name from RFID section + color."""
    config = MATERIAL_MAP.get(section)
    if config is None:
        return color
    _, prefix, suffix = config
    if section in SUPPORT_NO_COLOR:
        return prefix.strip()
    if prefix and color.startswith(prefix):
        prefix = ""
    return f"{prefix}{color}{suffix}"


def find_spoolman_match(
    section: str, color: str, spoolman: dict, bambu_hex: str | None = None
) -> tuple[str | None, str | None, str | None]:
    """Find SpoolmanDB match. Returns (id, name, color_hex) or (None, None, None)."""
    config = MATERIAL_MAP.get(section)
    if config is None:
        return None, None, None

    candidates = spoolman.get(config[0], [])
    if not candidates:
        return None, None, None

    target = build_display_name(section, color)
    norm = normalize_name(target)

    def _found(c):
        return c["id"], c["name"], c.get("color_hex")

    # Exact
    for c in candidates:
        if c["name"] == target:
            return _found(c)

    # Normalized
    for c in candidates:
        if normalize_name(c["name"]) == norm:
            return _found(c)

    # Grey<->Gray
    swapped = swap_grey_gray(target)
    if swapped != target:
        for c in candidates:
            if c["name"] == swapped or normalize_name(c["name"]) == normalize_name(swapped):
                return _found(c)

    # Partial (strip parenthesized parts for multi-color names)
    for c in candidates:
        base = re.sub(r"\s*\([^)]*\)", "", c["name"])
        if base == target or normalize_name(base) == norm:
            return _found(c)

    # Hex match (last resort, only within same material, and only when unambiguous:
    # common hexes like FFFFFF appear on many entries). Compare RGB only — SpoolmanDB
    # mixes 6 and 8-char.
    if bambu_hex:
        bambu_rgb = bambu_hex.lower()[:6]
        prefix = config[1]
        hits = [
            c for c in candidates
            if (c.get("color_hex") or "").lower()[:6] == bambu_rgb and c["name"].startswith(prefix)
        ]
        if len(hits) == 1:
            return _found(hits[0])

    # Newer support spools still say "Support for PLA" on the tag but are sold
    # (and listed in SpoolmanDB) as "Support for PLA/PETG".
    if section == "Support for PLA":
        return find_spoolman_match("Support for PLA/PETG", color, spoolman, bambu_hex)

    return None, None, None


def lookup_bambu_by_hex(
    color_hex: str | None,
    product: str,
    bambu_by_hex: dict,
    product_prefixes: dict,
) -> tuple[str | None, dict | None]:
    """Look up a BambuStudio entry by color hex, restricted to the product's SKU prefixes.

    Hex collisions are common (FFFFFFFF, 000000FF) so without a prefix filter we'd
    silently pick the wrong SKU. If the product has no known prefix (legacy variants
    like "Support W" that aren't in the current Bambu catalog) or no candidate
    matches, return None — the caller falls back to the folder color hint.
    """
    if not color_hex:
        return None, None
    prefixes = product_prefixes.get(product, set())
    if not prefixes:
        return None, None
    # Prefer single-color SKUs over gradients: a dump with one hex shouldn't match
    # a gradient SKU just because its first color happens to be the same.
    candidates = [c for c in bambu_by_hex.get(color_hex, []) if c[0][:2] in prefixes]
    if not candidates:
        return None, None
    candidates.sort(key=lambda c: len(c[1].get("cols", [])))
    return candidates[0]


def resolve_sku(
    vid: str,
    color_hex: str | None,
    product: str,
    hint_sku: str | None,
    skus_by_variant: dict,
    bambu_names: dict,
    bambu_by_hex: dict,
    product_prefixes: dict,
) -> tuple[str | None, dict | None]:
    """Resolve a variant to its BambuStudio SKU and metadata.

    Tries in order: explicit hint -> README SKU with matching hex -> first README SKU
    -> hex-based lookup. The first source to yield a `bambu_names` hit wins.
    """
    if hint_sku and (info := bambu_names.get(hint_sku)):
        return hint_sku, info

    readme_skus = skus_by_variant.get(vid, [])
    if color_hex:
        for c in readme_skus:
            info = bambu_names.get(c)
            if info and color_hex in info.get("cols", []):
                return c, info
    for c in readme_skus:
        if info := bambu_names.get(c):
            return c, info
    if color_hex:
        sku, info = lookup_bambu_by_hex(color_hex, product, bambu_by_hex, product_prefixes)
        if info:
            return sku, info
    return (readme_skus[0] if readme_skus else hint_sku), None


# --- Enumeration ---


def _stub(**fields) -> dict:
    """Build an entry stub with default null physical specs."""
    return {
        "weight": None, "temp_min": None, "temp_max": None,
        "color_hex": None, "color_hexes": [],
        **fields,
    }


def enumerate_entries(
    dump_entries: list[dict],
    readme_entries: list[dict],
    bambu_derived: list[dict],
    manual: list[dict],
    product_to_material: dict[str, str],
) -> list[dict]:
    """Merge all sources in priority order: dumps > README > BambuStudio > manual.

    Earlier sources win: dumps have physical specs, READMEs are human-curated,
    BambuStudio's fila_id sometimes misclassifies SKUs.
    """
    entries = list(dump_entries)
    seen = {e["id"] for e in dump_entries}

    def add(vid, stub):
        if vid in seen:
            return
        seen.add(vid)
        entries.append(stub)

    for e in readme_entries:
        add(e["variant_id"], _stub(
            id=e["variant_id"],
            material=product_to_material.get(e["section"]),
            product=e["section"],
            _color_hint=e["color"],
        ))

    for e in bambu_derived:
        add(e["id"], _stub(
            id=e["id"],
            material=product_to_material.get(e["product"]),
            product=e["product"],
            color_hex=e["color_hex"],
            color_hexes=e["color_hexes"],
            _color_hint=e["color_name"],
            _bambu_sku=e["sku"],
        ))

    for m in manual:
        color_hex = normalize_hex(m.get("color_hex"))
        color_hexes = normalize_hexes(m.get("color_hexes")) or ([color_hex] if color_hex else [])
        add(m["id"], _stub(
            id=m["id"],
            material=m.get("material") or product_to_material.get(m["product"]),
            product=m["product"],
            color_hex=color_hex,
            color_hexes=color_hexes,
            weight=m.get("weight"),
            temp_min=m.get("temp_min"),
            temp_max=m.get("temp_max"),
            _color_hint=m.get("color_name") or "",
            _bambu_sku=m.get("sku"),
            _manual_color_name=m.get("color_name"),
            _manual_spoolman=(m.get("integrations") or {}).get("spoolman"),
        ))

    return entries


def backfill_specs(results: list[dict]) -> None:
    """Fill missing weight/temp values from sibling variants (same product + ID prefix).

    Pooled from variants that have known specs so README-only or Bambu-derived
    stubs inherit physical specs from their family.
    """
    pool: dict[tuple[str, str], dict] = {}
    for r in results:
        prefix = r["id"].split("-", 1)[0]
        bucket = pool.setdefault((r["product"], prefix), {})
        for field in ("weight", "temp_min", "temp_max"):
            if bucket.get(field) is None and r.get(field) is not None:
                bucket[field] = r[field]
    for r in results:
        prefix = r["id"].split("-", 1)[0]
        bucket = pool.get((r["product"], prefix), {})
        for field in ("weight", "temp_min", "temp_max"):
            if r.get(field) is None and bucket.get(field) is not None:
                r[field] = bucket[field]


# --- Main ---


def main():
    print("Fetching sources...")
    bambu_names, bambu_derived = parse_bambu(json.loads(download(BAMBU_COLORS_URL)))
    known_hexes = {h for info in bambu_names.values() for h in info["cols"]}
    dump_entries = parse_rfid_dumps(known_hexes)
    readme_entries = parse_rfid_readme(download(RFID_README_URL))
    spoolman = parse_spoolman(json.loads(download(SPOOLMAN_URL)))
    manual = load_manual_additions()

    # README: variant -> list of SKUs (re-released variants keep all)
    skus_by_variant: dict[str, list[str]] = {}
    # Product -> known BambuStudio SKU prefixes (disambiguates shared hexes like
    # 000000 or FFFFFFFF). Populated from both README sections and BambuStudio's
    # `fila_type` because the same product can appear under different names
    # (e.g. README "Support for PLA (New Version)" vs BambuStudio/dump "Support for PLA").
    product_prefixes: dict[str, set[str]] = {}
    for e in readme_entries:
        skus_by_variant.setdefault(e["variant_id"], []).append(e["code"])
        if e.get("code") and e.get("section"):
            product_prefixes.setdefault(e["section"], set()).add(e["code"][:2])
    for e in bambu_derived:
        if e.get("sku") and e.get("product"):
            product_prefixes.setdefault(e["product"], set()).add(e["sku"][:2])

    # BambuStudio RRGGBBAA -> [(sku, info), ...]
    bambu_by_hex: dict[str, list[tuple[str, dict]]] = {}
    for sku, info in bambu_names.items():
        for hex8 in info.get("cols", []):
            bambu_by_hex.setdefault(hex8, []).append((sku, info))

    # Product -> block 2 material, built from tag dumps. Used to fill stubs so
    # e.g. an ABS-GF variant without a dump still gets material="ABS-GF" instead of "ABS".
    product_to_material: dict[str, str] = {}
    for e in dump_entries:
        if e.get("product") and e.get("material"):
            product_to_material.setdefault(e["product"], e["material"])

    entries = enumerate_entries(
        dump_entries, readme_entries, bambu_derived, manual, product_to_material
    )

    spoolman_count = sum(len(v) for v in spoolman.values())
    print(f"\nParsed {len(dump_entries)} RFID dumps, "
          f"{len(readme_entries)} README entries, "
          f"{spoolman_count} SpoolmanDB entries, "
          f"{len(bambu_names)} BambuStudio colors, "
          f"{len(manual)} manual additions")

    unknown_products = {e["product"] for e in entries if e["product"] not in MATERIAL_MAP}

    results = []
    hex_mismatches = []

    for entry in entries:
        vid = entry["id"]
        color_hex = entry.get("color_hex")
        product = entry["product"]

        sku, bambu_info = resolve_sku(
            vid, color_hex, product, entry.get("_bambu_sku"),
            skus_by_variant, bambu_names, bambu_by_hex, product_prefixes,
        )
        bambu_cols = bambu_info.get("cols", []) if bambu_info else []

        color_hint = entry.get("_color_hint") or ""
        color_hexes = entry.get("color_hexes") or bambu_cols
        rgb = color_hex or (bambu_cols[0] if bambu_cols else None)

        manual_spoolman = entry.get("_manual_spoolman")
        if manual_spoolman is not None:
            spoolman_id, spoolman_name, spoolman_hex = manual_spoolman, None, None
        else:
            # The folder hint can name the other SKU when a variant ID is shared
            # (A16-R0 is both Black Walnut and Rosewood), so the hex-resolved
            # BambuStudio name is more reliable.
            match_color = (bambu_info["name"] if bambu_info else None) or color_hint
            spoolman_id, spoolman_name, spoolman_hex = find_spoolman_match(
                product, match_color, spoolman,
                rgb if len(color_hexes) <= 1 else None,
            )

        color_name = (
            entry.get("_manual_color_name")
            or (bambu_info["name"] if bambu_info else None)
            or spoolman_name
            or build_display_name(product, color_hint)
        )

        # Backfill color from BambuStudio when the tag didn't provide it
        if not color_hex and bambu_cols:
            color_hex = bambu_cols[0]

        if spoolman_id and rgb and spoolman_hex and rgb.lower()[:6] != spoolman_hex.lower()[:6]:
            hex_mismatches.append((vid, color_name, rgb, spoolman_hex, spoolman_id))

        results.append({
            "id": vid,
            "sku": sku or "",
            "material": entry.get("material") or infer_material(product),
            "product": product,
            "color_name": color_name,
            "color_hex": color_hex,
            "color_hexes": color_hexes,
            "weight": entry.get("weight"),
            "temp_min": entry.get("temp_min"),
            "temp_max": entry.get("temp_max"),
            "integrations": {"spoolman": spoolman_id},
        })

    backfill_specs(results)

    results.sort(key=lambda x: x["id"])
    with open("filaments.json", "w") as f:
        json.dump(results, f, indent=2, ensure_ascii=False)
        f.write("\n")

    matched = [r for r in results if r["integrations"]["spoolman"]]
    unmatched = [r for r in results if not r["integrations"]["spoolman"]]

    print(f"\n{'=' * 50}")
    print(f"Total: {len(results)} | Matched: {len(matched)} | Unmatched: {len(unmatched)}")
    print(f"{'=' * 50}")

    if unknown_products:
        print(f"\nUnknown products (not in MATERIAL_MAP):")
        for s in sorted(unknown_products):
            print(f"  - {s}")

    if hex_mismatches:
        print("\nHex mismatches (tag/bambu vs SpoolmanDB):")
        for vid, name, bhex, shex, sid in hex_mismatches:
            print(f"  {vid} {name}: tag=#{bhex} spoolman=#{shex} ({sid})")

    if unmatched:
        print(f"\nUnmatched entries:")
        by_prod: dict[str, list] = {}
        for r in unmatched:
            by_prod.setdefault(r["product"], []).append(r)
        for prod in sorted(by_prod):
            names = ", ".join(f'{r["color_name"]} ({r["id"]})' for r in by_prod[prod])
            print(f"  {prod}: {names}")

    print(f"\nWrote filaments.json")


if __name__ == "__main__":
    main()
