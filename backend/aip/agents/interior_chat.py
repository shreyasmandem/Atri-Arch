"""Interior Design Chat agent: edit rooms and whole-house interiors in plain words.

Examples the client can type (or tap as suggestions):
* "Make the living room Japandi with fluted wood wall and warm 2700K lighting"
* "Paint the master bedroom accent wall sage green and switch floor to herringbone oak"
* "Add an L-shaped sofa, a dhurrie rug, and a tall plant"
* "Swap the queen bed for a king bed"
* "Remove the coffee table"
* "Switch to cozy evening lighting with cove glow and sheer linen curtains"
* "Apply Chettinad Heritage to the whole house"
* "Reset this room"

Routes through `aip.core.llm.LLMRouter` (zero-cost free tiers only) and falls
back cleanly to a comprehensive deterministic rule engine when offline or rate-
limited, so every instruction lands reliably with zero marginal cost.
"""

from __future__ import annotations

import json
import re
from typing import Any

from aip.core.logging import get_logger
from aip.domain.plan import FloorPlan, Room
from aip.engines.interior.studio import (
    ALL_ITEMS,
    CEILINGS,
    COLOURWAYS,
    CURTAINS,
    FIXTURES,
    FLOORS,
    GREENERY_LEVELS,
    LIGHT_MOODS,
    LIGHTINGS,
    PAINTS,
    PARTS,
    RUG_STYLES,
    THEMES,
    THEMES_BY_ID,
    WALL_ARTS,
    WALL_TREATMENTS,
    apply_studio_patch,
    get_studio_state,
    resolve_room_finishes,
    resolve_room_items,
    studio_rooms,
)

logger = get_logger("aip.agents.interior_chat")

# Rich colour vocabulary (plain words + every named interior paint)
_COLOURS: dict[str, str] = {
    "white": "#f6f4ef", "off white": "#efe9dc", "off-white": "#efe9dc", "ivory": "#f3ede1",
    "cream": "#f1e3c4", "beige": "#d8cebc", "sand": "#e3d4bc", "oatmeal": "#e4dccd",
    "greige": "#d8d1c5", "taupe": "#b5a897", "grey": "#9a9791", "gray": "#9a9791",
    "light grey": "#d7d8d6", "dark grey": "#4d4c4a", "charcoal": "#3c3b3a", "black": "#1f1e1d",
    "brown": "#6e4a32", "dark brown": "#4a3222", "teak": "#7a4b2a", "walnut": "#583a27",
    "oak": "#bc9870", "white oak": "#bc9870", "ash": "#cbb08a", "cane": "#cca872", "rosewood": "#472920",
    "terracotta": "#b96042", "rust": "#a85334", "clay": "#c28061", "orange": "#d67e38",
    "peach": "#eabfa8", "blush": "#e8cfc6", "pink": "#e2b8a6", "rose": "#cfa09a",
    "red": "#a63a2c", "maroon": "#6e2932", "burgundy": "#632834", "plum": "#634454",
    "yellow": "#e8c95a", "mustard": "#c79434", "ochre": "#cc9543", "saffron": "#d49432", "gold": "#c9a452",
    "brass": "#b59148", "copper": "#b26940", "bronze": "#6f5638", "silver": "#a6a8aa", "chrome": "#b8bcc0",
    "green": "#5d7a56", "sage": "#8b9b7d", "sage green": "#8b9b7d", "olive": "#6f754d",
    "mint": "#cfe3d4", "eucalyptus": "#c5d1be", "emerald": "#265d48", "jade": "#215747",
    "forest": "#344a3c", "forest green": "#344a3c", "teal": "#215a5e", "peacock": "#1f5a60",
    "blue": "#4a6c9a", "powder blue": "#ccdbe6", "sky blue": "#b8cad6", "navy": "#24344d",
    "indigo": "#34446b", "slate": "#57626c", "lavender": "#c8bfd8", "purple": "#694d80",
}
for _paints in PAINTS.values():
    for _p in _paints:
        _COLOURS.setdefault(_p["name"].lower(), _p["hex"].lower())

# Synonyms for furniture items in natural language
_ITEM_SYNONYMS: list[tuple[tuple[str, ...], str]] = [
    (("l-shaped sofa", "l shaped sofa", "l sofa", "sectional sofa", "sectional"), "sofa_l"),
    (("three seat sofa", "3 seat sofa", "3-seater", "sofa", "couch"), "sofa_3"),
    (("two seat sofa", "2 seat sofa", "2-seater", "loveseat"), "sofa_2"),
    (("sofa bed", "sofa-cum-bed", "sofa cum bed"), "sofa_bed"),
    (("diwan", "divan", "daybed"), "diwan"),
    (("jhoola", "jhula", "swing"), "jhoola"),
    (("egg chair", "hanging chair", "swing chair"), "egg_swing"),
    (("baithak", "floor seating"), "baithak"),
    (("recliner",), "recliner_single"),
    (("reading chair", "armchair", "accent chair", "lounge chair"), "accent_chair_x"),
    (("pouffe", "pouf", "ottoman", "moodha"), "pouffe"),
    (("bean bag", "beanbag"), "bean_bag"),
    (("dining bench",), "bench_dining"),
    (("bench",), "bench"),
    (("king bed", "king size bed", "king-size bed"), "bed_king_x"),
    (("queen bed", "queen size bed", "storage bed"), "bed_storage"),
    (("four poster", "four-poster", "palang", "carved bed"), "bed_palang"),
    (("bunk bed",), "bed_bunk"),
    (("single bed",), "bed_single_x"),
    (("crib", "baby cot", "cot"), "crib"),
    (("8 seat dining", "eight seat dining", "8-seat dining", "8 seater dining"), "dining_8"),
    (("4 seat dining", "four seat dining", "4-seat dining", "4 seater dining"), "dining_4"),
    (("round dining", "round table"), "dining_round"),
    (("6 seat dining", "six seat dining", "dining table"), "dining_6"),
    (("coffee table", "centre table", "center table"), "coffee_table_x"),
    (("side table", "end table"), "side_table"),
    (("standing desk", "wfh desk", "workstation", "dual monitor"), "wfh_desk"),
    (("study desk", "work desk", "desk"), "study_desk_x"),
    (("dressing table", "dresser", "vanity table"), "dressing_table"),
    (("chowki",), "chowki"),
    (("floating tv", "fluted tv", "tv unit", "tv console", "media unit", "television unit"), "tv_unit_modern"),
    (("wall tv", "oled tv", "wall-mounted tv", "television"), "tv_wall"),
    (("glass wardrobe", "tinted wardrobe"), "wardrobe_glass"),
    (("sliding wardrobe",), "wardrobe_sliding"),
    (("wardrobe", "cupboard", "almirah", "closet"), "wardrobe_sliding"),
    (("bookshelf", "bookcase", "shelving"), "bookshelf_x"),
    (("crockery unit", "crockery cabinet"), "crockery_x"),
    (("bar cabinet", "home bar", "bar unit"), "bar_cabinet"),
    (("console table", "console"), "console_x"),
    (("chest of drawers", "drawers", "drawer chest"), "chest_drawers"),
    (("shoe rack", "shoe cabinet", "shoe bench"), "shoe_bench"),
    (("jaali divider", "room divider", "jaali screen", "partition screen"), "jaali_screen"),
    (("breakfast bar", "breakfast counter", "kitchen island", "island", "bar stools"), "bar_counter"),
    (("l shaped kitchen", "l-shaped kitchen", "modular kitchen"), "counter_l"),
    (("fridge", "refrigerator"), "fridge_x"),
    (("chimney",), "chimney"),
    (("corian mandir", "cnc mandir"), "mandir_corian"),
    (("wall mandir", "wall-mounted mandir"), "mandir_wall"),
    (("mandir", "pooja unit", "puja unit", "temple"), "mandir_floor"),
    (("diya stand", "deepam", "brass lamp"), "diya_stand"),
    (("bathtub", "tub", "soaking tub"), "bathtub"),
    (("vanity", "wash basin"), "basin_vanity"),
    (("shower cubicle", "glass shower", "shower enclosure"), "shower_cubicle"),
    (("floor lamp", "arc lamp", "standing lamp"), "floor_lamp"),
    (("chandelier",), "chandelier"),
    (("pendant lamp", "pendant light", "hanging lamp"), "pendant_light"),
    (("split ac", "air conditioner", "ac"), "ac_split"),
    (("air purifier", "hepa"), "air_purifier"),
    (("washing machine", "washer"), "washer_front"),
    (("round rug", "jute round rug"), "rug_round"),
    (("dhurrie", "area rug", "rug", "carpet"), "rug_dhurrie"),
    (("tall plant", "fiddle leaf", "indoor tree", "large plant", "plant"), "plant_tall"),
    (("small plant", "potted plant", "snake plant"), "plant_small"),
    (("wall art", "painting", "artwork", "framed art", "pichwai"), "wall_art"),
    (("full mirror", "full-length mirror", "arched mirror", "standing mirror"), "mirror_full"),
    (("round mirror", "wall mirror", "mirror"), "mirror_round"),
    (("urli",), "urli"),
    (("wall shelf", "floating shelf"), "wall_shelf"),
    (("floor vase", "vase"), "floor_vase"),
]

# Floor finish keywords
_FLOOR_WORDS: list[tuple[tuple[str, ...], str]] = [
    (("italian marble", "statuario"), "italian_marble"),
    (("makrana", "white marble", "marble"), "marble"),
    (("herringbone", "parquet", "chevron"), "herringbone_wood"),
    (("engineered wood", "wooden floor", "wood floor", "timber floor", "walnut floor", "oak floor"), "wood"),
    (("kota",), "kota"),
    (("jaisalmer", "sandstone floor"), "jaisalmer"),
    (("athangudi",), "athangudi"),
    (("vitrified", "porcelain"), "vitrified"),
    (("terrazzo",), "terrazzo"),
    (("microcement", "micro-cement", "micro cement", "polished concrete"), "microcement"),
    (("slate",), "slate_stone"),
    (("moroccan",), "moroccan_tile"),
    (("granite", "black granite"), "granite"),
    (("red oxide", "oxide"), "redoxide"),
]

_WALL_TREATMENT_WORDS: list[tuple[tuple[str, ...], str]] = [
    (("fluted wood", "fluted wall", "fluted panel", "wooden slats", "wood slats", "timber slats", "fluted"), "fluted_wood"),
    (("wainscoting", "wainscot", "wall moulding", "wall molding", "panelling", "paneling"), "wainscoting"),
    (("limewash", "lime wash", "lime plaster"), "limewash"),
    (("exposed brick", "brick wall", "wirecut brick"), "exposed_brick"),
    (("stone cladding", "stone wall", "stacked stone"), "stone_cladding"),
    (("wallpaper", "linen wallpaper", "textured wallpaper"), "linen_wallpaper"),
    (("microcement wall", "micro-cement wall", "concrete wall"), "microcement_wall"),
    (("plain plaster", "smooth plaster", "plain wall", "smooth emulsion"), "plaster"),
]

_CEILING_WORDS: list[tuple[tuple[str, ...], str]] = [
    (("cove", "cove light", "cove ceiling", "perimeter cove", "false ceiling"), "cove"),
    (("rafters", "timber beams", "wooden beams", "exposed beams", "wood ceiling"), "rafters"),
    (("coffered", "coffer"), "coffered"),
    (("magnetic track", "minimal drop", "drop ceiling"), "minimal_drop"),
    (("plain ceiling", "flush ceiling", "no false ceiling"), "plain"),
]

_CURTAIN_WORDS: list[tuple[tuple[str, ...], str]] = [
    (("sheer linen", "sheer curtain", "sheer drapes", "sheers", "linen curtain"), "sheer_linen"),
    (("blackout", "velvet curtain", "heavy drapes", "blackout drapes"), "blackout_velvet"),
    (("wooden blinds", "venetian blinds", "timber blinds", "wood blinds", "blinds"), "wooden_blinds"),
    (("roman shade", "roman blinds", "shades"), "roman_shades"),
    (("no curtains", "remove curtains", "bare window"), "none"),
]

_FIXTURE_WORDS: list[tuple[tuple[str, ...], str]] = [
    (("chandelier",), "chandelier"),
    (("pendant", "pendants"), "pendant"),
    (("track light", "track spot", "spotlights"), "track"),
    (("sconce", "sconces", "wall light"), "sconces"),
    (("recessed", "downlight"), "recessed"),
]

_RUG_STYLE_WORDS: list[tuple[tuple[str, ...], str]] = [
    (("jute rug", "braided rug", "jute"), "jute"),
    (("dhurrie", "handloom rug"), "dhurrie"),
    (("geometric rug", "wool rug"), "geometric"),
    (("round rug",), "round"),
    (("no rug", "bare floor"), "none"),
]

_ART_WORDS: list[tuple[tuple[str, ...], str]] = [
    (("pichwai", "madhubani", "heritage art", "indian art"), "heritage"),
    (("gallery wall", "gallery trio", "photo wall"), "gallery"),
    (("botanical",), "botanical"),
    (("minimal art", "abstract canvas"), "minimal"),
    (("no art", "blank wall"), "none"),
]

_THEME_KEYWORDS: list[tuple[tuple[str, ...], str]] = [
    (("modern indian",), "modern_indian_warmth"),
    (("japandi",), "japandi_calm"),
    (("kerala",), "kerala_teak_lime"),
    (("quiet luxury", "travertine"), "quiet_luxury_travertine"),
    (("chettinad",), "chettinad_heritage"),
    (("contemporary minimal", "mumbai minimal", "minimalist", "minimal"), "mumbai_minimal"),
    (("biophilic", "sanctuary", "nature"), "biophilic_courtyard"),
    (("mid-century", "mid century", "midcentury"), "midcentury_walnut"),
    (("goa", "coastal linen", "coastal"), "goa_coastal"),
    (("jaipur", "rajasthani", "sandstone rose"), "jaipur_sandstone"),
    (("scandinavian", "scandi", "nordic"), "scandi_daylight"),
    (("deccani", "emerald royal", "royal emerald"), "deccani_emerald"),
    (("industrial", "urban loft", "loft"), "urban_loft"),
    (("charcoal luxe", "charcoal and brass", "dark luxury"), "charcoal_luxe"),
    (("terracotta earth", "boho", "bohemian"), "terracotta_earth"),
    (("wabi-sabi", "wabi sabi"), "wabi_sabi_clay"),
    (("pondicherry", "indo-french", "colonial"), "indo_french_pondy"),
    (("haveli", "jaisalmer"), "haveli_jaisalmer"),
    (("zen", "monochrome", "slate monochrome"), "zen_slate"),
    (("coastal indigo",), "coastal_indigo"),
    (("art deco", "blush and brass"), "art_deco_brass"),
    (("monsoon sage", "sage retreat"), "monsoon_sage"),
    (("kashmiri", "saffron"), "kashmiri_saffron"),
    (("indigo night", "indigo serenity"), "indigo_serenity"),
]


def _detect_room_in_text(plan: FloorPlan, text: str) -> Room | None:
    """Detect if the message names a specific room (or 'whole house')."""
    low = text.lower()
    if re.search(r"\b(whole house|entire house|all rooms|every room|whole home|entire home)\b", low):
        return None
    rooms_meta = studio_rooms(plan)
    # Exact numbered label first (e.g. "bedroom 2", "bathroom 1")
    for rm in sorted(rooms_meta, key=lambda x: -len(x["label"])):
        if re.search(rf"\b{re.escape(rm['label'].lower())}\b", low):
            return plan.room_by_id(rm["room_id"])
    # Friendly aliases
    aliases = [
        (("master bedroom", "master bed", "master suite", "master"), ("master_bedroom",)),
        (("living room", "living", "hall", "lounge", "drawing room"), ("living", "drawing", "family")),
        (("dining room", "dining area", "dining"), ("dining",)),
        (("kitchen",), ("kitchen",)),
        (("kids bedroom", "children bedroom", "kids room"), ("children_bedroom",)),
        (("guest bedroom", "guest room"), ("guest_bedroom",)),
        (("bedroom",), ("bedroom", "master_bedroom")),
        (("study", "home office", "office"), ("study", "home_office")),
        (("pooja", "puja", "mandir room", "prayer room"), ("puja",)),
        (("bathroom", "bath", "washroom", "toilet"), ("bathroom", "toilet")),
        (("foyer", "entryway", "entrance"), ("foyer",)),
        (("balcony", "terrace", "verandah"), ("balcony", "terrace", "verandah")),
    ]
    for words, types in aliases:
        if any(re.search(rf"\b{re.escape(w)}\b", low) for w in words):
            for rm in rooms_meta:
                if rm["type"] in types:
                    return plan.room_by_id(rm["room_id"])
    return None


def _colour_in(text: str) -> str | None:
    m = re.search(r"#([0-9a-f]{6})\b", text)
    if m:
        return f"#{m.group(1)}"
    for name in sorted(_COLOURS, key=len, reverse=True):
        if re.search(rf"\b{re.escape(name)}\b", text):
            return _COLOURS[name]
    return None


def _find_item_in(text: str) -> str | None:
    for words, iid in _ITEM_SYNONYMS:
        if any(re.search(rf"\b{re.escape(w)}\b", text) for w in words):
            return iid
    return None


def _by_rules(
    plan: FloorPlan,
    scope: str,
    message: str,
) -> tuple[list[dict[str, Any]], str]:
    """Deterministic natural-language interior command parser."""
    low = message.lower().strip()
    mentioned_room = _detect_room_in_text(plan, low)
    whole_house_forced = bool(re.search(r"\b(whole house|entire house|all rooms|every room|whole home)\b", low))
    target_scope = "house" if whole_house_forced else (mentioned_room.id if mentioned_room else scope)
    room = plan.room_by_id(target_scope) if target_scope != "house" else None

    patches: list[dict[str, Any]] = []
    finishes: dict[str, Any] = {}
    theme_id: str | None = None

    # 1. Reset requests
    if re.search(r"\b(reset|restore default|back to default|undo all|start over)\b", low):
        if room is not None and not whole_house_forced:
            patches.append({"scope": room.id, "reset_room": True})
            return patches, f"Reset {room.display_name()} back to the whole-house interior defaults."
        patches.append({"scope": "house", "reset_house": True})
        return patches, "Reset the whole house back to the active theme defaults."

    # 2. Apply room to house
    if room is not None and re.search(r"\b(apply this to all rooms|copy to whole house|use across whole house|match all rooms)\b", low):
        patches.append({"scope": room.id, "apply_room_to_house": True})
        return patches, f"Applied {room.display_name()}'s design across every room in the house."

    # 3. Curated Theme match
    for words, tid in _THEME_KEYWORDS:
        if any(re.search(rf"\b{re.escape(w)}\b", low) for w in words):
            # Don't confuse "minimal layout" / "minimal greenery" with Mumbai Minimal theme
            if tid == "mumbai_minimal" and re.search(r"\bminimal\s+(layout|furniture|greenery|plants|art|drop)\b", low):
                continue
            theme_id = tid
            break
    if theme_id:
        patches.append({"scope": target_scope, "theme_id": theme_id})

    # 4. Layout preset match (when a room is targeted)
    if room is not None:
        if re.search(r"\b(minimal layout|minimalist layout|less furniture|essentials only|declutter)\b", low):
            patches.append({"scope": room.id, "layout_preset": "minimal"})
        elif re.search(r"\b(cozy layout|styled layout|make it cozy|style this room|decorate)\b", low):
            patches.append({"scope": room.id, "layout_preset": "cozy"})
        elif re.search(r"\b(wfh layout|work from home|home office setup|study setup)\b", low):
            patches.append({"scope": room.id, "layout_preset": "wfh"})
        elif re.search(r"\b(entertaining layout|party layout|hosting layout)\b", low):
            patches.append({"scope": room.id, "layout_preset": "entertaining"})

    # 5. Architectural finishes & lighting across clauses
    for words, val in _FLOOR_WORDS:
        if any(re.search(rf"\b{re.escape(w)}\b", low) for w in words):
            finishes["floor"] = val
            break
    for words, val in _WALL_TREATMENT_WORDS:
        if any(re.search(rf"\b{re.escape(w)}\b", low) for w in words):
            finishes["wall_treatment"] = val
            break
    for words, val in _CEILING_WORDS:
        if any(re.search(rf"\b{re.escape(w)}\b", low) for w in words):
            finishes["ceiling"] = val
            if val == "cove":
                finishes["cove"] = True
            break
    for words, val in _CURTAIN_WORDS:
        if any(re.search(rf"\b{re.escape(w)}\b", low) for w in words):
            finishes["curtains"] = val
            break
    for words, val in _FIXTURE_WORDS:
        if any(re.search(rf"\b{re.escape(w)}\b", low) for w in words):
            if not re.search(r"\b(add|place|put|remove|delete)\b", low):
                finishes["fixture"] = val
            break
    for words, val in _RUG_STYLE_WORDS:
        if any(re.search(rf"\b{re.escape(w)}\b", low) for w in words):
            if not re.search(r"\b(add|place|put|remove|delete)\b", low):
                finishes["rug_style"] = val
            break
    for words, val in _ART_WORDS:
        if any(re.search(rf"\b{re.escape(w)}\b", low) for w in words):
            if not re.search(r"\b(add|place|put|remove|delete)\b", low):
                finishes["wall_art"] = val
            break

    # Kelvin & ambient lighting mood
    if re.search(r"\b2700\s*k\b|\bwarm amber\b|\bvery warm\b|\bcandlelit\b", low):
        finishes["lighting"] = "2700k"
    elif re.search(r"\b3000\s*k\b|\bsoft warm\b|\bwarm light\b|\bwarm lighting\b", low):
        finishes["lighting"] = "3000k"
    elif re.search(r"\b4000\s*k\b|\bneutral light\b|\bcrisp white\b", low):
        finishes["lighting"] = "4000k"
    elif re.search(r"\b5000\s*k\b|\bcool daylight\b|\btask light\b", low):
        finishes["lighting"] = "5000k"

    if re.search(r"\b(night|cozy night|nighttime|night mode|turn on lights|lights on)\b", low):
        finishes["light_mood"] = "night"
    elif re.search(r"\b(evening|warm evening|dusk|sunset)\b", low):
        finishes["light_mood"] = "evening"
    elif re.search(r"\b(golden hour|afternoon sun)\b", low):
        finishes["light_mood"] = "golden"
    elif re.search(r"\b(daylight|morning light|day mode|bright day)\b", low):
        finishes["light_mood"] = "daylight"

    if re.search(r"\b(no cove|cove off|turn off cove)\b", low):
        finishes["cove"] = False
    elif re.search(r"\b(cove glow|cove on|cove lighting|add cove)\b", low):
        finishes["cove"] = True

    if re.search(r"\b(lush plants|lots of plants|more greenery|biophilic plants)\b", low):
        finishes["greenery"] = "lush"
    elif re.search(r"\b(no plants|minimal greenery|minimal plants)\b", low):
        finishes["greenery"] = "minimal"

    # 6. Clause-level colour assignments & furniture actions (carry verb across "and" / ",")
    clauses = [c.strip() for c in re.split(r"[,;.]|\band\b|\bwith\b|\balso\b|\bthen\b", low) if c.strip()]
    last_verb: str | None = None
    for clause in clauses:
        # Track active furniture verb so "add a dhurrie rug and a floor lamp" adds both!
        explicit_add = bool(re.search(r"\b(add|place|put|include)\b", clause))
        explicit_rem = bool(re.search(r"\b(remove|delete|drop|take out|get rid of)\b", clause))
        explicit_swap = bool(re.search(r"\b(swap|replace|upgrade|change)\b", clause) and re.search(r"\b(to|for|with)\b", clause))
        if explicit_add:
            last_verb = "add"
        elif explicit_rem:
            last_verb = "remove"
        elif explicit_swap or re.search(r"\b(paint|make|switch|turn|set)\b", clause):
            last_verb = None

        # Furniture add / remove / swap (requires a room; default to first living room if house scope)
        action_room = room
        wants_furn = explicit_add or explicit_rem or explicit_swap or (last_verb in ("add", "remove") and _find_item_in(clause) is not None)
        if action_room is None and wants_furn:
            rooms_meta = studio_rooms(plan)
            if rooms_meta:
                living = next((r for r in rooms_meta if r["type"] == "living"), rooms_meta[0])
                action_room = plan.room_by_id(living["room_id"])

        if action_room is not None:
            if explicit_rem or (last_verb == "remove" and _find_item_in(clause) is not None):
                iid = _find_item_in(clause)
                cur_items = resolve_room_items(plan, action_room, get_studio_state(plan))
                match = None
                if iid:
                    prefix = iid.split("_")[0]
                    match = next((x for x in cur_items if x["item_id"] == iid or x["item_id"].startswith(prefix)), None)
                if match is None and explicit_rem:
                    match = next((x for x in cur_items if x["name"].lower() in clause or any(w in x["name"].lower() for w in clause.split() if len(w) > 3)), None)
                if match:
                    patches.append({"scope": action_room.id, "remove_item": match["uid"]})
                    continue

            if explicit_swap:
                after = re.split(r"\b(?:to|for|with)\b", clause, maxsplit=1)[-1]
                new_iid = _find_item_in(after)
                if new_iid:
                    cur_items = resolve_room_items(plan, action_room, get_studio_state(plan))
                    prefix = new_iid.split("_")[0]
                    old = next((x for x in cur_items if x["item_id"].startswith(prefix)), None)
                    if old:
                        patches.append({"scope": action_room.id, "remove_item": old["uid"]})
                    patches.append({"scope": action_room.id, "add_item": {"item_id": new_iid, "colour": _colour_in(after)}})
                    continue

            if explicit_add or (last_verb == "add" and _find_item_in(clause) is not None):
                iid = _find_item_in(clause)
                if iid:
                    patches.append({"scope": action_room.id, "add_item": {"item_id": iid, "colour": _colour_in(clause)}})
                    continue

        # Surface colour assignment in this clause
        hx = _colour_in(clause)
        if not hx:
            continue
        if re.search(r"\b(accent wall|feature wall|accent|backdrop|tv wall|headboard wall)\b", clause):
            finishes["accent"] = hx
        elif re.search(r"\b(ceiling)\b", clause):
            finishes["ceiling_colour"] = hx
        elif re.search(r"\b(sofa|couch|upholstery|fabric|chair|cushions|seating|velvet|linen)\b", clause):
            finishes["upholstery"] = hx
        elif re.search(r"\b(wood|woodwork|cabinet|cabinets|wardrobe|joinery|millwork|cupboard)\b", clause):
            finishes["joinery"] = hx
        elif re.search(r"\b(metal|hardware|handles|brass|fixtures|trim)\b", clause):
            finishes["metal"] = hx
        elif re.search(r"\b(curtain|curtains|drapes|blinds|shades)\b", clause):
            finishes["curtain_colour"] = hx
        elif re.search(r"\b(rug|carpet|dhurrie)\b", clause):
            finishes["rug_colour"] = hx
        elif re.search(r"\b(counter|countertop|vanity|island)\b", clause):
            finishes["counter"] = hx
        elif re.search(r"\b(bedding|bedsheet|duvet|pillows)\b", clause):
            finishes["linen"] = hx
        elif re.search(r"\b(wall|walls|paint|room)\b", clause):
            finishes["wall"] = hx

    if finishes:
        patches.append({"scope": target_scope, "finishes": finishes})

    if not patches:
        return [], (
            "I could not tell which interior change to make. Try naming a theme, surface, or furniture piece — "
            "for example \"make the living room Japandi with fluted wood wall\", \"paint the accent wall sage green\", "
            "or \"add an L-shaped sofa and a dhurrie rug\"."
        )
    return patches, ""


SYSTEM_PROMPT = f"""You are an expert architectural interior designer editing a live 3D Indian home in a studio.
The client can ask for whole-house or room-specific changes in plain words. Make ONLY what they ask, concisely and tastefully.

Available themes (theme_id): {", ".join(t["id"] for t in THEMES)}
Floors (floor): {", ".join(f["id"] for f in FLOORS)}
Wall treatments (wall_treatment): {", ".join(w["id"] for w in WALL_TREATMENTS)}
Ceilings (ceiling): {", ".join(c["id"] for c in CEILINGS)}
Lighting temps (lighting): {", ".join(x["id"] for x in LIGHTINGS)}
Ambient moods (light_mood): {", ".join(x["id"] for x in LIGHT_MOODS)}
Fixtures (fixture): {", ".join(f["id"] for f in FIXTURES)}
Curtains (curtains): {", ".join(c["id"] for c in CURTAINS)}
Rugs (rug_style): {", ".join(r["id"] for r in RUG_STYLES)}
Wall art (wall_art): {", ".join(a["id"] for a in WALL_ARTS)}
Greenery (greenery): {", ".join(g["id"] for g in GREENERY_LEVELS)}
Colour hex fields inside finishes: wall, accent, ceiling_colour, joinery, upholstery, metal, curtain_colour, rug_colour, counter, linen.
Layout presets: standard, minimal, cozy, wfh, entertaining.
Furniture item_ids include: sofa_l, sofa_3, sofa_2, diwan, jhoola, accent_chair_x, egg_swing, pouffe, bench, bed_king_x, bed_storage, bed_palang, dining_4, dining_6, dining_8, dining_round, coffee_table_x, wfh_desk, study_desk_x, tv_unit_modern, wardrobe_sliding, wardrobe_glass, bookshelf_x, bar_cabinet, console_x, bar_counter, mandir_floor, mandir_corian, bathtub, basin_vanity, shower_cubicle, floor_lamp, chandelier, pendant_light, rug_dhurrie, rug_round, plant_tall, plant_small, wall_art, mirror_full, mirror_round, urli.

Return ONLY valid JSON:
{{
  "reply": "1-2 friendly, specific sentences saying what you changed",
  "scope": "house" or exact room_id from rooms list,
  "theme_id": optional theme_id,
  "finishes": {{ optional finish or #rrggbb overrides }},
  "layout_preset": optional preset id,
  "add_items": [optional item_ids to add to scope room],
  "remove_items": [optional item_ids or names to remove from scope room],
  "reset_room": optional bool
}}
Leave out fields that are not changing. Pick rich real-world architectural hex colours."""


async def edit_interior_chat(
    plan: FloorPlan,
    scope: str,
    message: str,
    history: list[dict[str, str]] | None = None,
    *,
    use_llm: bool = True,
) -> dict[str, Any]:
    """Interpret natural-language interior request, mutate plan studio state, return reply + changes."""
    rooms_meta = studio_rooms(plan)
    room_by_id = {r["room_id"]: r for r in rooms_meta}
    active_scope = scope if (scope == "house" or scope in room_by_id) else "house"

    by = "rules"
    reply = ""
    patches: list[dict[str, Any]] = []

    if use_llm:
        try:
            from aip.core.llm import LLMRouter, assistant, extract_json, system, user
            from aip.core.providers import Capability

            st = get_studio_state(plan)
            active_room = plan.room_by_id(active_scope) if active_scope != "house" else None
            context = {
                "active_scope": active_scope,
                "active_theme": st.get("theme_id"),
                "rooms": [{"room_id": r["room_id"], "label": r["label"], "type": r["type"]} for r in rooms_meta],
                "active_room_finishes": resolve_room_finishes(plan, active_room, st) if active_room else st.get("global"),
                "active_room_items": [
                    {"uid": x["uid"], "item_id": x["item_id"], "name": x["name"]}
                    for x in resolve_room_items(plan, active_room, st)
                ] if active_room else [],
                "message": message,
            }
            msgs = [system(SYSTEM_PROMPT)]
            for turn in (history or [])[-6:]:
                if turn.get("role") in ("user", "assistant") and turn.get("text"):
                    txt = str(turn["text"])[:500]
                    msgs.append(user(txt) if turn["role"] == "user" else assistant(txt))
            msgs.append(user(json.dumps(context)))

            router = LLMRouter()
            try:
                resp = await router.complete(
                    msgs,
                    capability=Capability.STRUCTURED,
                    temperature=0.2,
                    max_tokens=700,
                    json_schema={"type": "object"},
                    latency_sensitive=True,
                )
            finally:
                await router.aclose()

            if getattr(resp, "provider", "") != "offline":
                data = extract_json(resp.text)
                if isinstance(data, dict):
                    tscope = str(data.get("scope") or active_scope)
                    if tscope != "house" and tscope not in room_by_id:
                        tscope = active_scope
                    if data.get("reset_room") and tscope != "house":
                        patches.append({"scope": tscope, "reset_room": True})
                    if data.get("theme_id") in THEMES_BY_ID:
                        patches.append({"scope": tscope, "theme_id": data["theme_id"]})
                    if isinstance(data.get("finishes"), dict) and data["finishes"]:
                        patches.append({"scope": tscope, "finishes": data["finishes"]})
                    if data.get("layout_preset") and tscope != "house":
                        patches.append({"scope": tscope, "layout_preset": data["layout_preset"]})
                    # Furniture add/remove
                    target_room = plan.room_by_id(tscope) if tscope != "house" else None
                    if target_room is None and (data.get("add_items") or data.get("remove_items")) and rooms_meta:
                        living = next((r for r in rooms_meta if r["type"] == "living"), rooms_meta[0])
                        target_room = plan.room_by_id(living["room_id"])
                    if target_room is not None:
                        cur_items = resolve_room_items(plan, target_room, st)
                        for rem in data.get("remove_items") or []:
                            rs = str(rem).lower()
                            hit = next((x for x in cur_items if x["item_id"].lower() == rs or rs in x["name"].lower() or x["uid"] == rem), None)
                            if hit:
                                patches.append({"scope": target_room.id, "remove_item": hit["uid"]})
                        for add_id in data.get("add_items") or []:
                            if str(add_id) in ALL_ITEMS:
                                patches.append({"scope": target_room.id, "add_item": {"item_id": str(add_id)}})
                    reply = str(data.get("reply") or "")[:400]
                    if patches:
                        by = getattr(resp, "provider", "model") or "model"
        except Exception as exc:  # noqa: BLE001
            logger.info("interior_chat.llm_unavailable %s", exc)

    if by == "rules" or not patches:
        rule_patches, rule_reply = _by_rules(plan, active_scope, message)
        if rule_patches:
            patches = rule_patches
            if not reply:
                reply = rule_reply
            by = "rules"
        elif not reply:
            reply = rule_reply

    all_changed: list[str] = []
    all_notes: list[str] = []
    target_used = active_scope
    for p in patches:
        target_used = str(p.get("scope") or target_used)
        _st, ch, nt = apply_studio_patch(plan, p)
        all_changed.extend(ch)
        all_notes.extend(nt)

    if not reply:
        reply = ("Done: " + "; ".join(all_changed) + ".") if all_changed else "Nothing changed."

    return {
        "reply": reply,
        "changed": all_changed,
        "notes": all_notes,
        "scope": target_used,
        "by": by,
    }


__all__ = ["edit_interior_chat"]
