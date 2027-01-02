"""Persist only verified terrain lessons, and diagnose runs from their logs."""

import json
from pathlib import Path
import tempfile
import unittest

import numpy as np

from bot.memory import BotMemory, defeat_cause, diagnose_run
from bot.obstacles import NavigationMemory
from bot.vision import TextLine


def shifted(image: np.ndarray, dx: int, dy: int) -> np.ndarray:
    result = np.zeros_like(image)
    result[max(0, dy):min(161, 161 + dy), max(0, dx):min(161, 161 + dx)] = image[
        max(0, -dy):min(161, 161 - dy), max(0, -dx):min(161, 161 - dx)]
    return result


class BotMemoryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.path = self.root / "bot_memory.json"
        self.terrain = np.random.default_rng(42).integers(10, 50, (161, 161), dtype=np.uint8)

    def test_goals_survive_a_run_and_loading_another_zone(self):
        memory = BotMemory(self.path)
        memory.bind("Feralas", self.terrain, NavigationMemory(), 10)
        log_path = self.root / "events.jsonl"
        log_path.write_text('{"kind":"end","outcome":"defeat"}\n', encoding="utf-8")
        memory.record_run(log_path)
        BotMemory(self.path).bind("Arathi Basin", self.terrain, NavigationMemory(), 20)
        saved = json.loads(self.path.read_text(encoding="utf-8"))
        goals = saved["user_goals"]
        self.assertEqual(goals["zones"], "alle 13")
        self.assertEqual((goals["totems_per_run"], goals["totem_spacing_meters"]), (100, 5))
        for key in ("targeting", "combat_distance", "caches", "zone_boundaries",
                    "totem_positioning", "health_loss", "group_attacks", "spell_priority", "totem_targets",
                    "totem_area", "totem_upgrades", "escape_routes", "early_escape", "magma_priority",
                    "boss_order", "turn_recovery"):
            self.assertTrue(goals[key])
        self.assertEqual(len(saved["runs"]), 1)

    def test_only_confirmed_boss_kills_in_zone_order_count_toward_the_final(self):
        events = [dict(kind="boss_route", zone="Feralas", event=event, boss=boss)
                  for event, boss in (("engaged", "Zevrim Thornhoof"), ("defeated", "Zevrim Thornhoof"),
                                      ("defeated_again", "Zevrim Thornhoof"), ("defeated", "King Gordok"),
                                      ("defeated", "Alzzin the Wildshaper"), ("due", "Tendris Warpwood"))]
        events.append({"kind": "obstacle_recovery", "action": "obstacle_exit"})
        path = self.root / "events.jsonl"
        path.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
        report = diagnose_run(path)
        self.assertEqual(report["bosses_confirmed_in_order"], 2)
        self.assertEqual(report["short_exit_attempts"], 1)

    def test_totem_upgrade_clicks_and_ranks_seen_are_different_measures(self):
        card = {"number": 2, "name": "Searing Totem", "is_new": False, "rank_before": 1}
        pick = dict(kind="card", screen="level_up", choices=[card], number=2, click_sent=True, game_seconds=36)
        events = [dict(pick, choices=[dict(card, is_new=True)], game_seconds=5),
                  dict(pick, click_sent=False, game_seconds=13), pick, pick,
                  dict(pick, number=1, choices=[dict(card, rank_before=2)], game_seconds=59),
                  dict(pick, screen="treasure")]
        log_path = self.root / "events.jsonl"
        log_path.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
        self.assertEqual(diagnose_run(log_path)["totem_cards"], {
            "offers": 4, "upgrade_clicks": {"searing totem": 2}, "first_upgrade_click_s": 36,
            "distinct_ranks_clicked": {"searing totem": [1]},
            "highest_rank_shown": {"searing totem": 2}})

    def test_area_replaces_old_cooldown_tiebreak_only_for_default_goal(self):
        previous = ("Geef na genezing en het leren van de voorkeursvaardigheden voorrang aan "
                    "+1 of meer extra doelwitten voor Magma Totem en Searing Totem. "
                    "Kies de grootste bonus en bij gelijke aantallen de kortere cooldown.")
        for value in (previous, "custom"):
            data = {"version": 1, "areas": {}, "runs": [], "user_goals": {"totem_targets": value}}
            self.path.write_text(json.dumps(data), encoding="utf-8")
            goals = BotMemory(self.path).data["user_goals"]
            self.assertIn("area", goals["totem_area"])
            if value == previous:
                self.assertIn("area", goals["totem_targets"])
            else:
                self.assertEqual(goals["totem_targets"], value)

    def test_strict_spell_order_replaces_only_previous_defaults_on_reload(self):
        old = {"version": 1, "areas": {}, "runs": [{"run": "earlier"}], "user_goals": {
            "spell_priority": "Geef Healing Wave en een kortere cooldown voor genezing extra voorrang. "
                              "Kies ook kortere cooldowns voor Magma Totem en Searing Totem.",
            "magma_priority": "Breng Magma Totem sneller naar rang 5 als Searing Totem even hoog of hoger staat. "
                              "Bescherm genezing, extra doelwitten, area en een kortere cooldown.",
            "totem_upgrades": "custom",
        }}
        self.path.write_text(json.dumps(old), encoding="utf-8")
        BotMemory(self.path).bind("Feralas", self.terrain, NavigationMemory(), 10)
        saved = BotMemory(self.path).data
        goals = saved["user_goals"]
        self.assertIn("altijd eerst Healing Wave en daarna Magma Totem", goals["spell_priority"])
        self.assertIn("op elke rang", goals["magma_priority"])
        self.assertEqual(goals["totem_upgrades"], "custom")
        self.assertEqual(saved["runs"], old["runs"])

    def test_old_log_repeated_amulet_prompt_counts_as_one_cache(self):
        first = dict(kind="cache_opened", timer=365, gold_before=640, cost_before=86)
        purchase = dict(first, gold_before=559, cost_before=116)
        events = [first, {"kind": "state", "state": "playing"}, first, first, first,
                  purchase, dict(purchase, timer=510), {"kind": "cache_opened"}]
        log_path = self.root / "events.jsonl"
        log_path.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
        self.assertEqual(diagnose_run(log_path)["cache_opened"], 4)

    def test_partial_memory_gains_missing_goals_without_losing_preferences_or_history(self):
        old = {"version": 1, "areas": {}, "runs": [{"run": "earlier"}],
               "user_goals": {"totems_per_run": 120, "custom": "keep"}}
        self.path.write_text(json.dumps(old), encoding="utf-8")
        BotMemory(self.path).bind("Feralas", self.terrain, NavigationMemory(), 10)
        saved = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(saved["runs"], old["runs"])
        self.assertEqual(saved["user_goals"]["totems_per_run"], 120)
        self.assertEqual(saved["user_goals"]["custom"], "keep")
        self.assertIn("caches", saved["user_goals"])
        self.assertIn("zone_boundaries", saved["user_goals"])

    def test_verified_area_restores_an_edge_across_runs(self):
        first = BotMemory(self.path)
        navigation = NavigationMemory()
        self.assertEqual(first.bind("Feralas", self.terrain, navigation, 10)["status"], "new_area")
        navigation.remember((1, 0), "A", 10, boundary=True)
        self.assertTrue(first.save_navigation(navigation, 10))

        second = BotMemory(self.path)
        restored = NavigationMemory()
        result = second.bind("Feralas", shifted(self.terrain, 2, -3), restored, 20)
        self.assertEqual(result["status"], "loaded")
        self.assertEqual(result["marks"], 1)
        self.assertEqual((restored.x, restored.y), (-2, 3))
        self.assertTrue(restored.avoid((.6, -.8), 20).boundary)

    def test_other_zone_and_other_terrain_do_not_inherit_the_wrong_marks(self):
        first = BotMemory(self.path)
        navigation = NavigationMemory()
        first.bind("Feralas", self.terrain, navigation, 10)
        navigation.remember((1, 0), "D", 10, boundary=True)
        first.save_navigation(navigation, 10)

        other_zone = BotMemory(self.path)
        result = other_zone.bind("Arathi Basin", self.terrain, NavigationMemory(), 20)
        self.assertEqual(result["marks"], 0)
        other_terrain = np.random.default_rng(101).integers(10, 50, (161, 161), dtype=np.uint8)
        different_start = BotMemory(self.path)
        result = different_start.bind("Feralas", other_terrain, NavigationMemory(), 30)
        self.assertEqual(result["status"], "new_area")
        self.assertEqual(result["marks"], 0)

    def test_corrupt_memory_is_preserved(self):
        self.path.write_text("{broken", encoding="utf-8")
        store = BotMemory(self.path)
        self.assertIsNotNone(store.error)
        self.assertIsNone(store.bind("Feralas", self.terrain, NavigationMemory(), 10))
        self.assertEqual(self.path.read_text(encoding="utf-8"), "{broken")

    def test_rebind_after_lost_tracking_recovers_saved_lesson(self):
        store = BotMemory(self.path)
        navigation = NavigationMemory()
        store.bind("Feralas", self.terrain, navigation, 10)
        navigation.remember((1, 0), "A", 10, boundary=True)
        store.save_navigation(navigation, 10)
        store.unbind()
        navigation.reset()
        restored = store.bind("Feralas", self.terrain, navigation, 30)
        self.assertEqual(restored["status"], "loaded")
        self.assertEqual(restored["marks"], 1)

    def test_run_diagnosis_is_saved_and_widens_future_buffers(self):
        run = self.root / "runs" / "20261226-180103"
        run.mkdir(parents=True)
        log_path = run / "events.jsonl"
        records = [
            {"kind": "boss_route", "event": "zone", "zone": "Feralas"},
            *({"kind": "boundary_warning", "timer": "02:00"} for _ in range(4)),
            *({"kind": "obstacle_stall", "timer": "02:30"} for _ in range(3)),
            {"kind": "obstacle_recovery", "action": "obstacle_jump"},
            {"kind": "obstacle_recovery", "action": "obstacle_turn"},
            {"kind": "frame", "timer": "03:00", "gold": 100, "cache_cost": 45,
             "health": .4},
            {"kind": "defeat_cause", "attack": "Melee", "enemy": "Longtooth Runner"},
            {"kind": "end", "outcome": "defeat", "elapsed": 220.0},
        ]
        log_path.write_text("".join(json.dumps(record) + "\n" for record in records),
                            encoding="utf-8")
        report = diagnose_run(log_path)
        self.assertEqual((report["boundary_warnings"], report["obstacle_stalls"]), (4, 3))
        self.assertEqual(report["obstacle_jump_attempts"], 1)
        self.assertTrue(any("Kisten" in issue for issue in report["issues"]))
        self.assertEqual(report["defeat_cause"],
                         {"attack": "Melee", "enemy": "Longtooth Runner"})
        store = BotMemory(self.path)
        store.record_run(log_path)
        store.record_run(log_path)
        self.assertTrue((run / "summary.json").exists())
        self.assertEqual(len(BotMemory(self.path).data["runs"]), 1)
        navigation = NavigationMemory()
        BotMemory(self.path).bind("Feralas", self.terrain, navigation, 300)
        self.assertEqual((navigation.boundary_radius, navigation.obstacle_radius), (40, 22))

    def test_defeat_cause_reads_only_result_panel(self):
        lines = (TextLine("KILLED BY", .35, .28, 1),
                 TextLine("Melee", .35, .30, 1),
                 TextLine("14", .71, .30, 1),
                 TextLine("Longtooth Runner", .38, .33, 1),
                 TextLine("11 overkill", .70, .32, 1))
        self.assertEqual(defeat_cause(lines), ("Melee", "Longtooth Runner"))
        self.assertIsNone(defeat_cause(lines[1:]))

    def test_bad_ocr_seconds_do_not_add_an_hour_to_run_length(self):
        log_path = self.root / "events.jsonl"
        log_path.write_text('{"kind":"frame","timer":"60:90"}\n'
                            '{"kind":"frame","timer":"12:29"}\n', encoding="utf-8")
        self.assertEqual(diagnose_run(log_path)["game_seconds"], 749)

    def test_final_survived_row_overrides_larger_ocr_clock(self):
        log_path = self.root / "events.jsonl"
        log_path.write_text('{"kind":"memory_avoidance","timer":"60:00"}\n'
                            '{"kind":"frame","timer":"18:40"}\n'
                            '{"kind":"state","state":"defeat","timer":"08:43"}\n'
                            '{"kind":"end","outcome":"defeat","elapsed":607}\n',
                            encoding="utf-8")
        self.assertEqual(diagnose_run(log_path)["game_seconds"], 523)

    def test_existing_screenshot_cause_survives_backfill_without_a_log_event(self):
        run = self.root / "runs" / "20261226-183533"
        run.mkdir(parents=True)
        log_path = run / "events.jsonl"
        log_path.write_text('{"kind":"end","outcome":"defeat"}\n', encoding="utf-8")
        store = BotMemory(self.path)
        store.record_run(log_path, ("Melee", "Longtooth Runner"))
        report = BotMemory(self.path).record_run(log_path)
        self.assertEqual(report["defeat_cause"]["enemy"], "Longtooth Runner")


if __name__ == "__main__":
    unittest.main()
