"""Keep verified navigation lessons and run diagnoses between game runs."""

from __future__ import annotations

import argparse
import base64
import binascii
from datetime import datetime
import json
import math
from pathlib import Path
import zlib

import numpy as np

from bot.bosses import ZONE_BOSSES
from bot.game_clock import GameClock
from bot.minimap import map_translation
from bot.obstacles import BlockedApproach, NavigationMemory
from bot.vision import TOTEM_SPELLS, TextLine, canonical_spell


_VERSION = 1
_MAP_SIZE = 161
_MAX_AREAS_PER_ZONE = 8
_MAX_MARKS = 64

# Standing goals apply to every zone, even before a minimap is recognized.
# These are preferences, separate from observations made during a run.
_DEFAULT_USER_GOALS = {
    "zones": "alle 13",
    "targeting": "Versla één elite of baas tegelijk. Kies pas na een bevestigde kill het volgende doel.",
    "boss_order": ("Volg in elke zone de vier getimede bazen één voor één en daarna de eindbaas. "
                   "Onderbreek het zoeken naar kisten zodra een baas komt. Laat dan een bewaker op meer "
                   "dan 22 meter los zonder hem als verslagen te tellen. Maak een elite of baas af. "
                   "Behoud hetzelfde doel bij uitwijken of wegvallen van de positie."),
    "combat_distance": ("Houd bij aanvallen afstand van de elite of baas. "
                        "Blijf bewegen en ontwijk rode en oranje aanvallen."),
    "totems_per_run": 100,
    "totem_spacing_meters": 5,
    "totem_positioning": ("Blijf in beweging tussen recente totems en plaats ze dichter bij elkaar. "
                          "Ga bij gevaar direct weg en buig bij een veilige doorgang langs de totems "
                          "zonder terug te draaien naar de groep."),
    "group_attacks": ("Vlucht direct bij een groepsaanval, ook zonder geselecteerde elite of baas. "
                      "Reageer al op twee kleine vijandnamen of twee snelle treffers. "
                      "Onderbreek het zoeken naar kisten en behoud het gevechtsdoel."),
    "early_escape": ("Wijk uit voor naderende groepen en een nieuw geselecteerde Longtooth Runner "
                     "voordat de Shaman schade oploopt. Kies de vrije kant en voorkom dat hij "
                     "terugdraait naar de achtervolgers. Houd bij nieuwe treffers langer afstand."),
    "escape_routes": ("Kies in alle zones een vrije doorgang langs groepen en obstakels. "
                      "Blijf bewegen, controleer beide flanken en voorkom rondjes bij muren en bomen."),
    "turn_recovery": ("Controleer na herhaald draaien op dezelfde plek of een korte stap veilig is. "
                      "Houd afstand van de tegenstander en controleer daarna meteen de nieuwe positie."),
    "health_loss": "Neem bij snel gezondheidsverlies eerder afstand, ook bij gewone vijanden.",
    "spell_priority": ("Kies altijd eerst Healing Wave en daarna Magma Totem, ook bij upgrades en "
                       "volle gezondheid. Kies bij meerdere Healing Wave-kaarten de kortste cooldown."),
    "totem_upgrades": ("Vergelijk bonussen pas tussen kaarten voor dezelfde totem. "
                       "Leer Frost Shock en Searing Totem als Healing Wave en Magma Totem ontbreken."),
    "magma_priority": ("Kies Magma Totem op elke rang zodra Healing Wave ontbreekt, ook vóór een "
                       "nieuwe Frost Shock of extra doelwitten voor Searing Totem."),
    "rerolls": ("Gebruik maximaal drie zichtbare Rerolls per run voor betere spreuken of items. "
                "Neem voorkeursvaardigheden en gewenste sieraden direct; bewaar minstens één kans "
                "voor een item en rol elk keuzescherm hoogstens eenmaal opnieuw."),
    "totem_targets": ("Kies bij meerdere kaarten van dezelfde totem de meeste extra doelwitten "
                      "(+1 of meer) en daarna de meeste extra area."),
    "totem_area": ("Kies voor Magma Totem en Searing Totem bij evenveel extra doelwitten, ook nul, "
                   "de grootste toename van het werkingsgebied (area). Kies daarna de kortere cooldown."),
    "totem_status": ("Het aantal is een minimum per run en de afstand een richtwaarde. "
                     "Het spel plaatst totems automatisch. ZoneGuide schat het aantal en de afstand."),
    "caches": "Zoek kisten en open ze zodra Gold ≥ cacheprijs en de route veilig is.",
    "zone_boundaries": ("Blijf in elke zone binnen het speelveld. "
                        "Vermijd randen en hoeken, ook tijdens gevechten en op weg naar kisten."),
}

# Upgrade only the exact defaults written by older versions. Keep custom goals.
_PREVIOUS_GOALS = {
    "boss_order": (
        "Volg in elke zone de vier getimede bazen één voor één en daarna de eindbaas. "
        "Maak het huidige gevecht af en onderbreek het zoeken naar kisten zodra een baas komt. "
        "Behoud hetzelfde doel bij uitwijken of wegvallen van de positie.",
    ),
    "totem_positioning": (
        "Blijf in beweging tussen recente totems en plaats ze dichter bij elkaar. "
        "Ga bij gevaar direct weg en keer terug zodra de route veilig is.",
    ),
    "group_attacks": (
        "Vlucht direct bij een groepsaanval, ook zonder geselecteerde elite of baas. "
        "Onderbreek het zoeken naar kisten en behoud het gevechtsdoel.",
    ),
    "spell_priority": (
        "Geef Healing Wave en een kortere cooldown voor genezing extra voorrang. "
        "Kies ook kortere cooldowns voor Magma Totem en Searing Totem.",
    ),
    "totem_upgrades": (
        "Langer overleven gaat voor. Verbeter Magma Totem en Searing Totem al vroeg. "
        "Kies bij minstens 90% gezondheid vanaf Healing Wave rang 3 extra doelwitten, "
        "area, kortere cooldown of een achtergebleven totem boven extra genezing. "
        "Behoud voorrang voor de genezingscooldown en voor genezing bij lage gezondheid.",
    ),
    "magma_priority": (
        "Breng Magma Totem sneller naar rang 5 als Searing Totem even hoog of hoger staat. "
        "Bescherm genezing, extra doelwitten, area en een kortere cooldown.",
    ),
    "totem_targets": (
        "Geef na genezing en het leren van de voorkeursvaardigheden voorrang aan "
        "+1 of meer extra doelwitten voor Magma Totem en Searing Totem. "
        "Kies de grootste bonus en bij gelijke aantallen de kortere cooldown.",
        "Geef na genezing en het leren van de voorkeursvaardigheden voorrang aan "
        "+1 of meer extra doelwitten voor Magma Totem en Searing Totem. "
        "Kies het grootste aantal extra doelwitten en daarna de meeste extra area.",
    ),
    "totem_status": (
        "Het aantal is een minimum per run en de afstand een richtwaarde. "
        "Het spel plaatst totems automatisch. Beide doelen zijn nog niet betrouwbaar meetbaar.",
    ),
}


def _anchor_text(terrain: np.ndarray) -> str:
    image = np.asarray(terrain, dtype=np.uint8)
    if image.shape != (_MAP_SIZE, _MAP_SIZE):
        raise ValueError("Invalid minimap size")
    return base64.b64encode(zlib.compress(image.tobytes(), 6)).decode("ascii")


def _anchor_image(value: object) -> np.ndarray | None:
    if not isinstance(value, str) or len(value) > 100_000:
        return None
    try:
        packed = base64.b64decode(value, validate=True)
        inflater = zlib.decompressobj()
        raw = inflater.decompress(packed, _MAP_SIZE * _MAP_SIZE + 1)
        if len(raw) != _MAP_SIZE * _MAP_SIZE or not inflater.eof:
            return None
        return np.frombuffer(raw, dtype=np.uint8).reshape((_MAP_SIZE, _MAP_SIZE)).copy()
    except (ValueError, UnicodeError, binascii.Error, zlib.error):
        return None


def _mark_dict(item: BlockedApproach) -> dict[str, object]:
    return {"x": round(item.x, 2), "y": round(item.y, 2),
            "forward": [round(item.forward[0], 4), round(item.forward[1], 4)],
            "turn": item.turn, "boundary": item.boundary,
            "radius": round(item.radius, 1)}


def _mark_item(value: object, now: float, navigation: NavigationMemory) -> BlockedApproach | None:
    if not isinstance(value, dict):
        return None
    try:
        x, y = float(value["x"]), float(value["y"])
        fx, fy = (float(part) for part in value["forward"])
        boundary = value["boundary"]
        turn = value["turn"]
        radius = float(value["radius"])
    except (KeyError, TypeError, ValueError):
        return None
    if (not all(math.isfinite(v) for v in (x, y, fx, fy, radius))
            or abs(x) > 10_000 or abs(y) > 10_000
            or not .8 < math.hypot(fx, fy) < 1.2
            or type(boundary) is not bool or turn not in ("A", "D")
            or not 8 <= radius <= 80):
        return None
    radius = max(radius, navigation.boundary_radius if boundary else navigation.obstacle_radius)
    return BlockedApproach(x, y, (fx, fy), turn, radius,
                           now + (2700 if boundary else 600), armed=True,
                           boundary=boundary)


def _merge_marks(existing: list[BlockedApproach], new: list[BlockedApproach]) -> list[BlockedApproach]:
    result = list(existing)
    for item in new:
        result = [old for old in result if not (
            old.boundary == item.boundary and (old.x - item.x)**2 + (old.y - item.y)**2 < 16
            and old.forward[0] * item.forward[0] + old.forward[1] * item.forward[1] > .75)]
        result.append(item)
    return result[-_MAX_MARKS:]


def defeat_cause(lines: tuple[TextLine, ...]) -> tuple[str, str] | None:
    """Read the attack and enemy immediately below KILLED BY on the result."""
    title = next((line for line in lines if "killed by" in line.text.casefold()
                  and .25 < line.x < .55 and .23 < line.y < .33), None)
    if title is None:
        return None
    entries = sorted((line for line in lines
                      if .3 < line.x < .65 and title.y + .008 < line.y < title.y + .09
                      and any(letter.isalpha() for letter in line.text)
                      and len(line.text) <= 60), key=lambda line: line.y)
    if len(entries) < 2:
        return None
    return entries[0].text.strip(), entries[1].text.strip()


def diagnose_run(log_path: Path, cause_override: tuple[str, str] | None = None) -> dict[str, object]:
    """Summarize what the bot observed, without guessing an unseen cause."""
    counts: dict[str, int] = {}
    zone: str | None = None
    outcome: str | None = None
    max_gold = 0
    cache_cost: int | None = None
    game_seconds = 0
    result_seconds = None
    elapsed = 0.0
    lowest_health = 1.0
    bosses_defeated: list[str] = []
    ordered_bosses = 0
    cause: dict[str, str] | None = None
    errors: list[str] = []
    totems = None
    gaps = []
    combat_range = None
    fight_totem_distances = []
    totem_offers = 0
    upgrade_clicks: dict[str, int] = {}
    upgrade_ranks: dict[str, set[int]] = {}
    seen_ranks: dict[str, int] = {}
    first_upgrade = None
    confirmed_kills = 0
    jump_attempts = 0
    short_exits = 0
    opened_caches: set[tuple[int, int, int]] = set()
    with log_path.open(encoding="utf-8") as source:
        for line in source:
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(record, dict):
                continue
            kind = record.get("kind")
            if not isinstance(kind, str):
                continue
            if kind == "cache_opened":
                # Older logs can repeat the same purchase while the player
                # is still on the jewelry confirmation screen.
                purchase = (record.get("timer"), record.get("gold_before"), record.get("cost_before"))
                if all(type(value) is int for value in purchase):
                    if purchase in opened_caches:
                        continue
                    opened_caches.add(purchase)
            counts[kind] = counts.get(kind, 0) + 1
            if kind == "card" and record.get("screen") == "level_up" and isinstance(record.get("choices"), list):
                # Only a later card showing the rank can confirm progress.
                # Keep submitted clicks separate from ranks seen on screen.
                offered = False
                for card in record["choices"]:
                    if not isinstance(card, dict) or card.get("is_new") is not False:
                        continue
                    name = canonical_spell(str(card.get("name")))
                    if name not in TOTEM_SPELLS:
                        continue
                    offered = True
                    rank = card.get("rank_before")
                    if type(rank) is int and rank > 0:
                        seen_ranks[name] = max(rank, seen_ranks.get(name, 0))
                    if (record.get("click_sent") is True and type(record.get("number")) is int
                            and card.get("number") == record["number"]):
                        upgrade_clicks[name] = upgrade_clicks.get(name, 0) + 1
                        if type(rank) is int and rank > 0:
                            upgrade_ranks.setdefault(name, set()).add(rank)
                        if first_upgrade is None and type(record.get("game_seconds")) is int:
                            first_upgrade = record["game_seconds"]
                totem_offers += int(offered)
            if kind == "zone_guide" and record.get("active") and record.get("combat_range_m") in (12, 14):
                combat_range = record["combat_range_m"]
            if kind == "steering" and record.get("target"):
                distance = record.get("last_totem_m")
                if isinstance(distance, (int, float)) and 0 <= distance < 31.75:
                    fight_totem_distances.append(distance)
            if kind == "obstacle_recovery" and record.get("action") == "obstacle_jump":
                jump_attempts += 1
            if kind == "obstacle_recovery" and record.get("action") == "obstacle_exit":
                short_exits += 1
            if kind == "totems" and type(record.get("estimated")) is int:
                totems = {key: record.get(key) for key in ("estimated", "goal", "spacing_goal_m")}
                if isinstance(record.get("last_gap_m"), (int, float)):
                    gaps.append(record["last_gap_m"])
            if kind == "foe_focus" and record.get("event") == "slain":
                confirmed_kills += 1
                if type(record.get("confirmed_total")) is int:
                    confirmed_kills = max(confirmed_kills, record["confirmed_total"])
            if zone is None and isinstance(record.get("zone"), str):
                zone = record["zone"]
            if kind == "boss_route" and record.get("event") in ("defeated", "defeated_again"):
                if isinstance(record.get("boss"), str):
                    bosses_defeated.append(record["boss"])
                    schedule = ZONE_BOSSES.get(zone, ())
                    if (record["event"] == "defeated" and ordered_bosses < len(schedule)
                            and schedule[ordered_bosses][1] == record["boss"]):
                        ordered_bosses += 1
            if kind == "end":
                outcome = record.get("outcome")
                try:
                    elapsed = float(record.get("elapsed") or 0)
                except (TypeError, ValueError):
                    pass
            if kind == "error" and isinstance(record.get("error"), str):
                errors.append(record["error"])
            if (kind == "defeat_cause" and isinstance(record.get("attack"), str)
                    and isinstance(record.get("enemy"), str)):
                cause = {"attack": record["attack"], "enemy": record["enemy"]}
            if isinstance(record.get("gold"), int):
                max_gold = max(max_gold, record["gold"])
            if isinstance(record.get("cache_cost"), int):
                cache_cost = record["cache_cost"]
            if isinstance(record.get("cost"), int):
                cache_cost = record["cost"]
            if isinstance(record.get("health"), (int, float)):
                health = float(record["health"])
                if 0 <= health <= 1:
                    lowest_health = min(lowest_health, health)
            timer = record.get("timer")
            if isinstance(timer, str) and len(timer) == 5 and timer[2] == ":":
                try:
                    minute, second = int(timer[:2]), int(timer[3:])
                    seconds = minute * 60 + second
                    if minute >= 0 and 0 <= second < 60 and seconds <= GameClock.max_seconds:
                        game_seconds = max(game_seconds, seconds)
                        if kind == "state" and record.get("state") in ("defeat", "victory"):
                            result_seconds = seconds
                except ValueError:
                    pass
    # A single bad HUD read (e.g. 60:00 during the opening seconds)
    # must not displace the Survived row on the result screen.
    if result_seconds is not None:
        game_seconds = result_seconds
    boundary_warnings = counts.get("boundary_warning", 0)
    obstacle_stalls = counts.get("obstacle_stall", 0)
    cache_opened = counts.get("cache_opened", 0)
    if outcome == "defeat" and cause is None and cause_override is not None:
        cause = {"attack": cause_override[0], "enemy": cause_override[1]}
    issues: list[str] = []
    if totems:
        totems["sampled_gaps"] = len(gaps)
        totems["mean_gap_m"] = round(sum(gaps)/len(gaps), 2) if gaps else None
    if boundary_warnings >= 2:
        issues.append(f"Zonegrens {boundary_warnings} keer geraakt.")
    if obstacle_stalls >= 2:
        issues.append(f"{obstacle_stalls} blokkademeldingen. Meerdere meldingen kunnen bij dezelfde plek horen.")
    if counts.get("bank_retrace", 0) >= 2:
        issues.append("Meerdere keren bij een oever vastgelopen.")
    if counts.get("cache_stuck", 0) >= 2 or (counts.get("cache_detour", 0) >= 2
                                            and cache_opened == 0):
        issues.append("Herhaaldelijk bij een kist vastgelopen.")
    if cache_opened == 0 and cache_cost is not None and max_gold >= cache_cost and game_seconds >= 120:
        issues.append("Kisten waren betaalbaar, maar er is geen opening gelogd.")
    if outcome == "defeat":
        issues.append((f"Gedood door {cause['attack']} van {cause['enemy']}." if cause else
                       "De run eindigde in een nederlaag; de log bewijst geen specifieke doodsoorzaak."))
    if errors:
        issues.append("De besturing meldde een fout; zie de foutmelding in de runlog.")
    return {"run": log_path.parent.name, "zone": zone, "outcome": outcome,
            "combat": {"target_range_m": combat_range, "approach_warnings": counts.get("approach_warning", 0),
                       "totem_samples": len(fight_totem_distances),
                       "mean_distance_to_last_totem_m": (
                           round(sum(fight_totem_distances) / len(fight_totem_distances), 2)
                           if fight_totem_distances else None)},
            "totems": totems, "confirmed_focus_kills": confirmed_kills,
            "totem_cards": {"offers": totem_offers, "upgrade_clicks": upgrade_clicks,
                            "distinct_ranks_clicked": {name: sorted(ranks) for name, ranks in upgrade_ranks.items()},
                            "first_upgrade_click_s": first_upgrade, "highest_rank_shown": seen_ranks},
            "game_seconds": game_seconds, "elapsed_seconds": round(elapsed, 1),
            "boundary_warnings": boundary_warnings, "obstacle_stalls": obstacle_stalls,
            "obstacle_jump_attempts": jump_attempts, "short_exit_attempts": short_exits,
            "cache_opened": cache_opened, "cache_stuck": counts.get("cache_stuck", 0),
            "cache_detours": counts.get("cache_detour", 0),
            "bank_retraces": counts.get("bank_retrace", 0),
            "bosses_defeated": bosses_defeated, "bosses_confirmed_in_order": ordered_bosses,
            "max_gold": max_gold,
            "last_cache_cost": cache_cost, "lowest_observed_health": round(lowest_health, 3),
            "defeat_cause": cause, "errors": errors[:3], "issues": issues}


class BotMemory:
    """Save collision positions only for a matching zone and minimap anchor."""

    def __init__(self, path: Path):
        self.path = path
        self.data: dict[str, object] = {"version": _VERSION, "areas": {}, "runs": []}
        self.error: str | None = None
        self.zone: str | None = None
        self.area_index: int | None = None
        if path.exists():
            try:
                if path.stat().st_size > 8_000_000:
                    raise ValueError("Memory file exceeds 8 MB")
                data = json.loads(path.read_text(encoding="utf-8"))
                if (not isinstance(data, dict) or data.get("version") != _VERSION
                        or not isinstance(data.get("areas"), dict)
                        or not isinstance(data.get("runs"), list)):
                    raise ValueError("Unknown memory format")
                self.data = data
            except (OSError, ValueError, json.JSONDecodeError) as exc:
                # Preserve a damaged file for inspection instead of replacing it.
                self.error = str(exc)
        if not self.error:
            goals = self.data.setdefault("user_goals", {})
            if isinstance(goals, dict):
                for key, value in _DEFAULT_USER_GOALS.items():
                    if key not in goals or goals[key] in _PREVIOUS_GOALS.get(key, ()):
                        goals[key] = value

    @property
    def bound(self) -> bool:
        return self.zone is not None and self.area_index is not None

    def unbind(self) -> None:
        self.zone = None
        self.area_index = None

    def _areas(self, zone: str) -> list[dict[str, object]]:
        areas = self.data["areas"].setdefault(zone, [])
        if not isinstance(areas, list):
            areas = []
            self.data["areas"][zone] = areas
        areas[:] = [area for area in areas if isinstance(area, dict)
                    and isinstance(area.get("anchor"), str)]
        return areas

    def _buffers(self, zone: str) -> tuple[float, float]:
        reports = self.data["runs"]
        latest = next((report for report in reversed(reports)
                       if isinstance(report, dict) and report.get("zone") == zone), None)
        if latest is None:
            return 36.0, 20.0
        warnings = latest.get("boundary_warnings", 0)
        stalls = latest.get("obstacle_stalls", 0)
        warnings = warnings if isinstance(warnings, int) else 0
        stalls = stalls if isinstance(stalls, int) else 0
        return (36.0 + min(14, max(0, warnings - 2) * 2),
                20.0 + min(10, max(0, stalls - 2) * 2))

    def bind(self, zone: str | None, terrain: np.ndarray | None,
             navigation: NavigationMemory, now: float) -> dict[str, object] | None:
        if (self.error or not zone or terrain is None or self.bound
                or terrain.shape != (_MAP_SIZE, _MAP_SIZE)):
            return None
        areas = self._areas(zone)
        matches: list[tuple[float, int, tuple[float, float]]] = []
        for index, area in enumerate(areas):
            if not isinstance(area, dict):
                continue
            anchor = _anchor_image(area.get("anchor"))
            shift = map_translation(anchor, terrain) if anchor is not None else None
            if shift is not None and math.hypot(*shift) <= 9:
                matches.append((math.hypot(*shift), index, shift))
        old_x, old_y = navigation.x, navigation.y
        old_marks = navigation.blocked if navigation.missed_translations < 2 else []
        navigation.boundary_radius, navigation.obstacle_radius = self._buffers(zone)
        if matches:
            _, index, shift = min(matches)
            area = areas[index]
            navigation.reset()
            navigation.x, navigation.y = -shift[0], -shift[1]
            stored = [_mark_item(mark, now, navigation) for mark in area.get("marks", [])
                      ] if isinstance(area.get("marks"), list) else []
            loaded = [mark for mark in stored if mark is not None]
            status = "loaded"
        else:
            area = {"anchor": _anchor_text(terrain), "marks": [],
                    "created_at": datetime.now().isoformat(timespec="seconds")}
            areas.append(area)
            index = len(areas) - 1
            navigation.reset()
            loaded = []
            status = "new_area"
        rebased = [BlockedApproach(mark.x + navigation.x - old_x,
                                   mark.y + navigation.y - old_y,
                                   mark.forward, mark.turn, mark.radius,
                                   mark.expires, mark.armed, mark.boundary)
                   for mark in old_marks]
        navigation.blocked = _merge_marks(loaded, rebased)
        self.zone, self.area_index = zone, index
        area["last_used_at"] = datetime.now().isoformat(timespec="seconds")
        if len(areas) > _MAX_AREAS_PER_ZONE:
            # Keep areas with actual lessons ahead of empty, old anchors.
            ranked = sorted(range(len(areas)),
                            key=lambda i: (i == index,
                                           len(areas[i]["marks"]) if isinstance(areas[i].get("marks"), list) else 0,
                                           str(areas[i].get("last_used_at", ""))), reverse=True)
            retained = sorted(ranked[:_MAX_AREAS_PER_ZONE])
            self.area_index = retained.index(index)
            self.data["areas"][zone] = [areas[i] for i in retained]
        self.save_navigation(navigation, now)
        return {"status": status, "zone": zone, "marks": len(navigation.blocked),
                "boundary_radius": navigation.boundary_radius,
                "obstacle_radius": navigation.obstacle_radius}

    def save_navigation(self, navigation: NavigationMemory, now: float) -> bool:
        if self.error or not self.bound:
            return False
        area = self._areas(self.zone)[self.area_index]
        stored = ([_mark_item(mark, now, navigation) for mark in area.get("marks", [])]
                  if isinstance(area.get("marks"), list) else [])
        marks = _merge_marks([mark for mark in stored if mark is not None], navigation.blocked)
        area["marks"] = [_mark_dict(mark) for mark in marks]
        area["last_used_at"] = datetime.now().isoformat(timespec="seconds")
        self._save()
        return self.error is None

    def record_run(self, log_path: Path,
                   cause_override: tuple[str, str] | None = None) -> dict[str, object]:
        if cause_override is None:
            previous = next((report for report in self.data["runs"]
                             if isinstance(report, dict) and report.get("run") == log_path.parent.name), None)
            prior_cause = previous.get("defeat_cause") if previous else None
            if (isinstance(prior_cause, dict) and isinstance(prior_cause.get("attack"), str)
                    and isinstance(prior_cause.get("enemy"), str)):
                cause_override = prior_cause["attack"], prior_cause["enemy"]
        report = diagnose_run(log_path, cause_override)
        summary_path = log_path.with_name("summary.json")
        summary_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                                encoding="utf-8")
        if not self.error:
            reports = self.data["runs"]
            reports[:] = [old for old in reports if isinstance(old, dict)]
            reports[:] = [old for old in reports if not (
                isinstance(old, dict) and old.get("run") == report["run"])]
            reports.append(report)
            reports.sort(key=lambda item: str(item.get("run", "")))
            self.data["runs"] = reports[-200:]
            self._save()
        return report

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_name(self.path.name + ".tmp")
            temporary.write_text(json.dumps(self.data, ensure_ascii=False, indent=2) + "\n",
                                 encoding="utf-8")
            temporary.replace(self.path)
        except OSError as exc:
            self.error = str(exc)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backfill", type=Path, default=Path("artifacts/runs"),
                        help="Read existing run logs and create missing diagnoses")
    parser.add_argument("--memory", type=Path, default=Path("artifacts/bot_memory.json"))
    args = parser.parse_args()
    store = BotMemory(args.memory)
    if store.error:
        raise SystemExit(f"Memory file preserved because it could not be read: {store.error}")
    count = 0
    for log_path in sorted(args.backfill.glob("*/events.jsonl")):
        store.record_run(log_path)
        count += 1
    print(f"Analyzed {count} runs; memory saved in {store.path}")


if __name__ == "__main__":
    main()
