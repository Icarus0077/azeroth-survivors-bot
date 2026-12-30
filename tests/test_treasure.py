"""Use the visible change in stats when comparing worn and new treasure."""

import unittest
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image, ImageDraw

from bot.vision import (Card, TextLine, Vision, choose_card, choose_treasure,
                        hud_health_fraction, preferred_jewelry, spell_details, totem_area_gain,
                        totem_extra_targets)


class TreasureTests(unittest.TestCase):
    def pick(self, first, second, *, rarities=("COMMON", "UNCOMMON")):
        cards = (Card(1, "First", rarities[0], False, .28, .54),
                 Card(2, "Second", rarities[1], False, .72, .54))
        lines = (TextLine(first, .28, .62, 1), TextLine(second, .72, .62, 1))
        return choose_treasure(cards, lines).number

    def test_six_extra_health_points_do_not_outweigh_damage_and_crit(self):
        self.assertEqual(self.pick("+40% » +46% max health", "+16% damage +4% critical strike"), 2)

    def test_compare_two_upgrades_by_gain(self):
        self.assertEqual(self.pick("+61% » +83% damage", "+50%» +57% max health",
                                   rarities=("UNCOMMON", "EPIC")), 1)

    def test_decimal_comma_and_two_bonuses_on_one_upgrade(self):
        self.assertEqual(self.pick("+36% » +43% max health, +5,8% » +6,9% damage reduction",
                                   "+6% critical strike"), 2)

    def test_new_health_bonus_and_legendary_priority(self):
        self.assertEqual(self.pick("+15% damage", "+26% max health"), 2)
        self.assertEqual(self.pick("+1% crit", "+50% max health",
                                   rarities=("LEGENDARY", "EPIC")), 1)

    def test_damage_taken_is_not_attack_damage(self):
        self.assertEqual(self.pick("+50% damage taken", "+5% damage"), 2)

    def test_shorter_cooldown_beats_small_health_upgrade(self):
        self.assertEqual(self.pick("-15% » -24% cooldowns", "+40% » +46% max health"), 1)
        self.assertEqual(self.pick("−14% cooldowns", "+24% max health"), 1)

    def test_longer_cooldown_does_not_get_a_bonus(self):
        self.assertEqual(self.pick("-20% » -10% cooldowns", "+6% damage"), 2)
        self.assertEqual(self.pick("+14% cooldowns", "+6% damage"), 2)

    def test_area_uses_the_gain_even_if_ocr_drops_the_arrow(self):
        self.assertEqual(self.pick("+67%  +85% area of effect", "+12% damage"), 1)
        self.assertEqual(self.pick("+67%  +68% area of effect", "+12% damage"), 2)
        self.assertEqual(self.pick("+29% area of effect", "+16% damage +4% critical strike"), 1)

    def test_cooldown_and_area_do_not_displace_legendary(self):
        self.assertEqual(self.pick("-20% cooldowns +30% area of effect", "+5% max health",
                                   rarities=("EPIC", "LEGENDARY")), 2)

    def test_fill_free_slot_before_discarding_an_amulet_unless_requested(self):
        talisman = Card(1, "Amulet of Vek'nilash", "EPIC", False, .28, .54)
        trinket = Card(2, "Insignia of the Horde", "COMMON", False, .50, .54)
        lines = (TextLine("Your spells: +1 target +5% damage", .28, .6, 1),
                 TextLine("Replaces Jeklik's Opaline Talisman", .28, .72, 1),
                 TextLine("Takes a trinket slot · 2/2", .50, .72, 1))
        self.assertEqual(choose_treasure((talisman, trinket), lines), trinket)
        favorite = Card(1, "The Eye of Hakkar", "EPIC", False, .28, .54)
        self.assertEqual(choose_treasure((favorite, trinket), lines), favorite)

    def test_duration_counts_only_the_increase_on_worn_items(self):
        self.assertEqual(self.pick("+ 30% spell duration", "+18% damage"), 1)
        self.assertEqual(self.pick("+28% » +30% totem duration", "-12% cooldowns"), 2)

    def test_explicit_extra_target_on_treasure(self):
        self.assertEqual(self.pick("+1 target", "+18% damage"), 1)
        self.assertEqual(self.pick("+1 targets", "+5% max health",
                                   rarities=("EPIC", "LEGENDARY")), 2)

    def test_requested_rings_and_blooddrinker_fallback(self):
        dragon = Card(1, "Master Dragonslayer's", "COMMON", False, .28, .54)
        quick = Card(2, "Quick Strike Ring", "COMMON", False, .50, .54)
        blood = Card(3, "Blooddrinker's Band", "RARE", False, .72, .54)
        self.assertEqual(choose_treasure((dragon, quick, blood), ()), dragon)
        self.assertEqual(choose_treasure((dragon, quick, blood), (),
                                         {"master dragonslayer's ring"}), quick)
        self.assertEqual(choose_treasure((blood, Card(2, "Ring of Spell Power", "COMMON", False,
                                                         .5, .54)), ()), blood)
        self.assertEqual(choose_treasure((quick, blood), ()), quick)
        other = Card(2, "Ring of Spell Power", "COMMON", False, .5, .54)
        self.assertEqual(choose_treasure((blood, other), (), {"quick strike ring"}), other)

    def test_requested_trinkets_fill_both_slots(self):
        blackhand = Card(1, "Blackhand's Breadtk", "COMMON", False, .28, .54)
        star = Card(2, "Star of Mystaria", "COMMON", False, .50, .54)
        talisman = Card(3, "Talisman of Ephemeral", "COMMON", False, .72, .54)
        self.assertEqual(choose_treasure((blackhand, star, talisman), ()), blackhand)
        self.assertEqual(choose_treasure((blackhand, star, talisman), (),
                                         {"blackhand's breadth"}), star)
        self.assertEqual(choose_treasure((star, talisman), (),
                                         {"star of mystaria"}), star)

    def test_existing_common_talisman_does_not_beat_a_new_epic_item(self):
        offers = (Card(1, "Lifegiving Gem", "COMMON", False, .28, .54),
                  Card(2, "Hand of Justice", "EPIC", False, .50, .54),
                  Card(3, "Talisman of Ephemeral", "COMMON", False, .72, .54))
        self.assertEqual(choose_treasure(offers, (),
                                         {"talisman of ephemeral power"}), offers[1])

    def test_magma_amulet_then_eye_of_hakkar(self):
        magma = Card(1, "Amulet of the Ancients", "LEGENDARY", False, .28, .54)
        eye = Card(2, "The Eye of Hakkar", "RARE", False, .50, .54)
        other = Card(3, "Mark of the Chosen", "LEGENDARY", False, .72, .54)
        self.assertEqual(choose_treasure((magma, eye, other), ()), magma)
        self.assertEqual(choose_treasure((eye, other), ()), eye)
        self.assertEqual(choose_treasure((eye, other), (),
                                         {"amulet of the ancients"}), other)
        truncated = Card(1, "Amulet of the", "LEGENDARY", False, .28, .54)
        lines = (TextLine("Magma Totem: +50% area", .28, .61, 1),)
        self.assertEqual(preferred_jewelry(truncated, lines), "amulet of the ancients")
        self.assertIsNone(preferred_jewelry(Card(1, "Amulet of the", "UNCOMMON", False,
                                                 .28, .54), lines))


class LevelUpTests(unittest.TestCase):
    full_build = {"magma totem", "healing wave", "frost shock", "searing totem"}

    def pick(self, first, second, totem="Searing Totem"):
        cards = (Card(1, totem, "COMMON", False, .28, .54),
                 Card(2, "Chain Lightning", "COMMON", False, .72, .54))
        lines = (TextLine(first, .28, .61, 1), TextLine(second, .72, .61, 1))
        return choose_card(cards, .90, self.full_build, lines).name

    @staticmethod
    def ocr_result(*texts):
        return Mock(txts=[t for t, _, _ in texts], scores=[.98] * len(texts),
                    boxes=[np.array([[x, y]] * 4) for _, x, y in texts])

    def test_reread_only_unreadable_healing_bonus_in_feralas_level_27(self):
        image = Image.new("RGB", (1727, 1371))
        result = self.ocr_result
        for bonus in ("llo w-", "-6% cooldown"):
            with self.subTest(bonus=bonus), patch("bot.vision.RapidOCR") as engine:
                # Full screen text is read at 75% scale. The retry sees only
                # the left card's bonus, at the screenshot's native scale.
                engine.return_value.side_effect = [
                    result(("LEVEL UP", 647, 310), ("UNCOMMON", 366, 533),
                           ("Healing Wave", 366, 555), ("Rank 12 » 13", 366, 576),
                           (bonus, 366, 613), ("COMMON", 928, 544),
                           ("Magma Totem", 928, 565), ("-6% cooldown", 928, 619)),
                    result(("-6% cooldown", 159, 30)),
                ]
                obs = Vision().observe(image)
                self.assertEqual(len(obs.cards), 2)
                self.assertEqual(choose_card(obs.cards, 1., self.full_build, obs.lines,
                                             game_seconds=446).name, "Healing Wave")
                self.assertEqual(engine.return_value.call_count, 1 if bonus.startswith("-") else 2)

    def test_target_retry_recovers_a_missing_plus_only_when_visible_on_the_card(self):
        for retry, expected in (("+1 targets", 1), ("1 target", 0), ("Hits 2 targets", 0)):
            with self.subTest(retry=retry), patch("bot.vision.RapidOCR") as engine:
                engine.return_value.side_effect = [
                    self.ocr_result(("LEVEL UP", 647, 310), ("COMMON", 366, 533),
                                    ("Searing Totem", 366, 555), ("1 targets", 366, 613),
                                    ("COMMON", 928, 544), ("Magma Totem", 928, 565),
                                    ("-6% cooldown", 928, 619)),
                    self.ocr_result((retry, 159, 47)),
                ]
                obs = Vision().observe(Image.new("RGB", (1727, 1371)))
                self.assertEqual(totem_extra_targets(obs.cards[0], obs.lines), expected)
                self.assertEqual(choose_card(obs.cards, 1., self.full_build, obs.lines), obs.cards[1])
                self.assertEqual(engine.return_value.call_count, 2)

    def test_prefers_area_on_magma_totem(self):
        for area, other in (("+33% area", "-5% cooldown"), ("+12% area", "-13% cooldown"),
                            ("+10% area", "+60% damage"), ("+18% area", "+1 targets")):
            self.assertEqual(self.pick(area, other, "Magma Totem"), "Magma Totem")

    def test_area_retry_requires_visible_increase_on_totem_card(self):
        for retry, expected in (("+12% area", 12), ("12% area", 0), ("-12% area", 0)):
            with self.subTest(retry=retry), patch("bot.vision.RapidOCR") as engine:
                engine.return_value.side_effect = [
                    self.ocr_result(("LEVEL UP", 647, 310), ("COMMON", 366, 533),
                                    ("Magma Totem", 366, 555), ("12% area", 366, 613),
                                    ("EPIC", 928, 544), ("Searing Totem", 928, 565),
                                    ("-13% cooldown", 928, 619)),
                    self.ocr_result((retry, 159, 47)),
                ]
                obs = Vision().observe(Image.new("RGB", (1727, 1371)))
                self.assertEqual(totem_area_gain(obs.cards[0], obs.lines), expected)
                self.assertEqual(choose_card(obs.cards, 1., self.full_build, obs.lines), obs.cards[0])

    def test_area_retry_does_not_count_an_existing_extra_target_twice(self):
        with patch("bot.vision.RapidOCR") as engine:
            engine.return_value.side_effect = [
                self.ocr_result(("LEVEL UP", 647, 310), ("COMMON", 366, 533),
                                ("Searing Totem", 366, 555), ("+1 targets", 366, 613),
                                ("12% area", 366, 640)),
                self.ocr_result(("+1 targets", 159, 38), ("+12% area", 159, 68)),
            ]
            obs = Vision().observe(Image.new("RGB", (1727, 1371)))
            self.assertEqual(totem_extra_targets(obs.cards[0], obs.lines), 1)
            self.assertEqual(totem_area_gain(obs.cards[0], obs.lines), 12)

    def test_feralas_double_bonus_recovers_cooldown_without_duplicating_duration(self):
        with patch("bot.vision.RapidOCR") as engine:
            engine.return_value.side_effect = [
                self.ocr_result(("LEVEL UP", 647, 310), ("LEGENDARY", 648, 533),
                                ("Searing Totem", 648, 555), ("Rank 2 » 3", 648, 576),
                                ("+60% duration", 648, 613), ("- ovwn", 648, 635),
                                ("COMMON", 928, 544), ("Magma Totem", 928, 565),
                                ("-7% cooldown", 928, 619)),
                self.ocr_result(("+60% duration", 159, 38), ("-19% cooldown", 159, 68)),
            ]
            obs = Vision().observe(Image.new("RGB", (1727, 1371)))
            chosen = choose_card(obs.cards, 1, self.full_build, obs.lines, 241)
            self.assertEqual(chosen.name, "Magma Totem")
            fields = spell_details(obs.cards[0], obs.lines)
            self.assertEqual(fields["rank_before"], 2)
            self.assertEqual(fields["totem_cooldown_gain"], 19)
            self.assertEqual(fields["totem_duration_gain"], 60)

    def test_feralas_level_13_recovers_magma_minus_in_original_colours(self):
        with patch("bot.vision.RapidOCR") as engine:
            engine.return_value.side_effect = [
                self.ocr_result(("LEVEL UP", 647, 310), ("COMMON", 648, 545),
                                ("Magma Totem", 648, 565), ("Rank 3 » 4", 648, 586),
                                ("-ldo n", 648, 620), ("COMMON", 928, 544),
                                ("Searing Totem", 928, 565), ("Rank 3 » 4", 928, 586),
                                ("+15% duration", 928, 633)),
                self.ocr_result(("on %", 158, 40)),
                self.ocr_result(("-7% cooldown", 158, 40)),
            ]
            obs = Vision().observe(Image.new("RGB", (1727, 1371), (12, 16, 20)))
            chosen = choose_card(obs.cards, .92, self.full_build, obs.lines, 127)
            self.assertEqual(chosen.name, "Magma Totem")
            self.assertEqual(spell_details(chosen, obs.lines)["totem_cooldown_gain"], 7)
            self.assertTrue(np.all(engine.return_value.call_args.args[0][0, 0] == [12, 16, 20]))

    def test_magma_beats_searing_at_every_rank_regardless_of_bonus(self):
        magma = Card(1, "Magma Totem", "COMMON", False, .28, .54)
        searing = Card(2, "Searing Totem", "EPIC", False, .72, .54)
        for earlier, later in (
                ("Rank 4 » 5 -7% cooldown", "Rank 5 » 6 -11% cooldown"),
                ("Rank 3 » 4 +18% damage", "Rank 3 » 4 +25% duration"),
                ("Rank 5 » 6 -7% cooldown", "Rank 6 » 7 -11% cooldown"),
                ("Rank 4 » 5 -7% cooldown", "Rank 2 » 3 -11% cooldown"),
                ("Rank 3 » 4 +18% damage", "Rank 4 » 5 -6% cooldown"),
                ("Rank 3 » 4 -7% cooldown", "Rank 4 » 5 +12% area"),
                ("Rank 3 » 4 +18% area", "Rank 4 » 5 +1 target"),
                ("Rank 9 » 10", "Rank 2 » 3 +2 targets")):
            with self.subTest(magma=earlier, searing=later):
                lines = (TextLine(earlier, .28, .61, 1), TextLine(later, .72, .61, 1))
                for order in ((magma, searing), (searing, magma)):
                    self.assertEqual(choose_card(order, .8, self.full_build, lines, 301), magma)
                heal = Card(3, "Healing Wave", "UNCOMMON", False, .50, .54)
                heal_lines = lines + (TextLine("Rank 4 » 5 -14% cooldown", .5, .61, 1),)
                self.assertEqual(choose_card((magma, heal, searing), 1., self.full_build, heal_lines), heal)

    def test_healing_stays_first_even_at_full_health_with_underlevelled_totems(self):
        heal = Card(1, "Healing Wave", "UNCOMMON", False, .28, .54)
        for spell in ("Magma Totem", "Searing Totem"):
            totem = Card(2, spell, "COMMON", False, .72, .54)
            for rank, gain in ((3, "+34% damage"), (4, "+15% duration"), (6, "+25% damage"),
                               (8, "+1 targets"), (8, "+22% area"), (9, "-13% cooldown")):
                with self.subTest(spell=spell, rank=rank, gain=gain):
                    bonus = TextLine(f"Rank 1 » 2 {gain}", .72, .61, 1)
                    for hp, heal_rank, effect in ((.95, rank, "+4% healing"),
                                                  (.89, rank, "+4% healing"),
                                                  (1., 2, "+4% healing"),
                                                  (1., rank, "-9% cooldown"),
                                                  (None, rank, "+4% healing")):
                        lines = (bonus, TextLine(f"Rank {heal_rank} {effect}", .28, .61, 1))
                        self.assertEqual(choose_card((heal, totem), hp, self.full_build, lines), heal)

    def test_early_magma_rank_over_an_extra_stormstrike_target(self):
        magma = Card(1, "Magma Totem", "COMMON", False, .28, .54)
        storm = Card(2, "Stormstrike", "UNCOMMON", False, .72, .54)
        lines = (TextLine("Rank 2 » 3 +17% damage", .28, .61, 1),
                 TextLine("Rank 1 » 2 +1 targets", .72, .61, 1))
        self.assertEqual(choose_card((magma, storm), .83, self.full_build, lines, 202), magma)
        self.assertEqual(spell_details(magma, lines)["totem_damage_gain"], 17)

    def test_totem_area_uses_actual_gain_after_targets_and_before_cooldown(self):
        for spell in ("Magma Totem", "Searing Totem"):
            cards = (Card(1, spell, "COMMON", False, .28, .54),
                     Card(2, spell, "LEGENDARY", False, .50, .54),
                     Card(3, "Frost Shock", "LEGENDARY", False, .72, .54))
            for left, right, expected in (
                ("+12% area", "-23% cooldown", 1),
                ("+67% » +85% area of effect", "+17% area", 1),
                ("+67% +68% area", "+15% area", 2),
                ("+2 targets", "+1 target +45% area", 1),
                ("+1 target +12% area", "+1 target -23% cooldown", 1),
                ("+12% area -8% cooldown", "+12% area -4% cooldown", 1),
                ("-4% cooldown", "-6% cooldown", 2),
                ("+20% » +15% area", "-5% cooldown", 2),
            ):
                lines = (TextLine(left, .28, .61, 1), TextLine(right, .50, .61, 1),
                         TextLine("+90% area", .72, .61, 1))
                with self.subTest(spell=spell, left=left, right=right):
                    self.assertEqual(totem_area_gain(cards[2], lines), 0)
                    for seconds in (20, 900):
                        self.assertEqual(choose_card(cards, 1., self.full_build, lines, seconds,
                                                     needs_totems=True).number, expected)

    def test_requested_spell_order_without_special_modifiers(self):
        expected = ("Healing Wave", "Magma Totem", "Frost Shock", "Searing Totem")
        cards = tuple(Card(i, name, "COMMON", False, .2 + i * .15, .54) for i, name in
                      enumerate(expected, 1))
        for offset, name in enumerate(expected):
            self.assertEqual(choose_card(cards[offset:][::-1], 1,
                                         {spell.lower() for spell in expected}, ()).name, name)

    def test_prefers_faster_chain_lightning(self):
        self.assertEqual(self.pick("+12% damage", "-13% cooldown"), "Chain Lightning")

    def test_totem_duration_is_an_upgrade_but_base_duration_is_not(self):
        self.assertEqual(self.pick("+ 22% duration", "-5% cooldown"), "Searing Totem")
        self.assertEqual(self.pick("Lasts for 21 sec.", "-5% cooldown"), self.pick("", "-5% cooldown"))
        self.assertEqual(self.pick("-15% duration", "-7% cooldown"), "Chain Lightning")

    def test_duration_and_cooldown_stack_on_one_card(self):
        self.assertEqual(self.pick("+15% duration -7% cooldown", "-10% cooldown"), "Searing Totem")

    def test_extra_target_beats_moderate_duration_or_damage(self):
        self.assertEqual(self.pick("+18% duration", "+1 targets"), "Chain Lightning")
        self.assertEqual(self.pick("+34% damage", "+ 1 target"), "Chain Lightning")
        self.assertEqual(self.pick("+18% area", "strikes 2 targets"), "Searing Totem")

    def test_extra_target_applies_to_totems(self):
        totem = Card(1, "Searing Totem", "COMMON", False, .28, .54)
        chain = Card(2, "Chain Lightning", "COMMON", False, .72, .54)
        lines = (TextLine("+1 targets", .28, .61, 1),
                 TextLine("+30% damage", .72, .61, 1))
        self.assertEqual(choose_card((totem, chain), .9, set(), lines), totem)

    def test_totem_targets_beat_cooldown_and_legendary_damage_throughout_run(self):
        for spell in ("Magma Totem", "Searing Totem"):
            cards = (Card(1, spell, "COMMON", False, .28, .54),
                     Card(2, spell, "EPIC", False, .50, .54),
                     Card(3, "Frost Shock", "LEGENDARY", False, .72, .54))
            lines = (TextLine("+ 1 Target", .28, .61, 1),
                     TextLine("-18% cooldown", .50, .61, 1),
                     TextLine("+55% damage", .72, .61, 1))
            for time, known, behind in ((20, {spell.lower()}, False), (900, self.full_build, True)):
                with self.subTest(totem=spell, time=time):
                    self.assertEqual(choose_card(cards, 1., known, lines, time, behind), cards[0])

    def test_largest_target_gain_wins_then_shorter_cooldown(self):
        first = Card(1, "Magma Totem", "LEGENDARY", False, .28, .54)
        second = Card(2, "Magma Totem", "COMMON", False, .72, .54)
        for left, right in (("+1 target -8% cooldown", "+2 additional targets"),
                            ("+3 targets", "+4 extra targets"),
                            ("+1 targets", "+1 target -4% cooldown")):
            lines = (TextLine(left, .28, .61, 1), TextLine(right, .72, .61, 1))
            self.assertEqual(choose_card((first, second), 1., self.full_build, lines), second)

    def test_healing_and_missing_preferred_spells_stay_ahead_of_target_upgrades(self):
        totem = Card(1, "Searing Totem", "LEGENDARY", False, .28, .54)
        heal = Card(2, "Healing Wave", "COMMON", False, .72, .54)
        new = Card(2, "Magma Totem", "COMMON", True, .72, .54)
        lines = (TextLine("+2 Targets", .28, .61, 1),)
        self.assertEqual(choose_card((totem, new), 1., {"searing totem"}, lines), new)
        self.assertEqual(choose_card((totem, heal), .31, self.full_build, lines), heal)
        faster = lines + (TextLine("Rank 12 » 13 -6% cooldown", .72, .61, 1),)
        self.assertEqual(choose_card((totem, heal), 1., self.full_build, faster), heal)

    def test_learns_missing_requested_spell_from_saved_arathi_choices(self):
        cards = (Card(1, "Healing Wave", "COMMON", True, .17, .54),
                 Card(2, "Flame Shock", "RARE", True, .39, .54),
                 Card(3, "Searing Totem", "COMMON", False, .61, .54),
                 Card(4, "Frost Shock", "UNCOMMON", True, .83, .54))
        self.assertEqual(choose_card(cards, .9, {"searing totem"}), cards[0])

    def test_new_requested_spells_follow_order_without_rarity_priority(self):
        magma = Card(1, "Magma Totem", "COMMON", True, .28, .54)
        healing = Card(2, "Healing Wave", "COMMON", True, .50, .54)
        frost = Card(3, "Frost Shock", "EPIC", True, .72, .54)
        other = Card(4, "Flame Shock", "LEGENDARY", False, .85, .54)
        self.assertEqual(choose_card((magma, healing, frost, other), .9, set()), healing)
        self.assertEqual(choose_card((healing, frost, other), .9, {"magma totem"}), healing)
        self.assertEqual(choose_card((frost, other), .9, {"magma totem", "healing wave"}), frost)
        self.assertEqual(choose_card((magma, healing), .1, set()), healing)
        self.assertEqual(choose_card((magma, healing), .4, set()), healing)

    def test_healing_upgrade_before_new_frost_at_every_health(self):
        heal = Card(1, "Healing Wave", "UNCOMMON", False, .28, .54)
        frost = Card(2, "Frost Shock", "COMMON", True, .72, .54)
        lines = (TextLine("Rank 7 » 8 +4% healing", .28, .61, 1),)
        known = {"magma totem", "healing wave", "searing totem"}
        self.assertEqual(choose_card((heal, frost), 1., known, lines), heal)
        self.assertEqual(choose_card((heal, frost), .31, known, lines), heal)
        faster = (TextLine("Rank 7 » 8 -6% cooldown", .28, .61, 1),)
        self.assertEqual(choose_card((heal, frost), .50, known, faster), heal)

    def test_top_two_override_new_spells_and_stale_known_spells(self):
        heal = Card(1, "Healing Wave", "COMMON", False, .28, .54)
        frost = Card(2, "Frost Shock", "LEGENDARY", True, .50, .54)
        for new in (False, True):
            magma = Card(3, "Magma Totem", "COMMON", new, .72, .54)
            for hp in (None, .1, 1.):
                for known in (set(), self.full_build):
                    with self.subTest(new=new, hp=hp, known=known):
                        self.assertEqual(choose_card((frost, magma, heal), hp, known), heal)
                        self.assertEqual(choose_card((frost, magma), hp, known), magma)
        searing = Card(3, "Searing Totem", "COMMON", False, .72, .54)
        self.assertEqual(choose_card((searing, frost), 1., self.full_build), frost)

    def test_incomplete_build_preserves_slots_and_ignores_rarity(self):
        new_legendary = Card(1, "Flame Shock", "LEGENDARY", True, .28, .54)
        chain = Card(2, "Chain Lightning", "COMMON", False, .72, .54)
        self.assertEqual(choose_card((new_legendary, chain), .9, set()), chain)
        old_legendary = Card(1, "Flame Shock", "LEGENDARY", False, .28, .54)
        self.assertEqual(choose_card((old_legendary, chain), .9, set()), chain)

    def test_damage_and_healing_upgrades_count(self):
        self.assertEqual(self.pick("+10% duration", "+60% damage"), "Chain Lightning")
        heal = Card(1, "Healing Wave", "COMMON", False, .28, .54)
        bolt = Card(2, "Lightning Bolt", "COMMON", False, .72, .54)
        lines = (TextLine("+9% healing", .28, .61, 1),
                 TextLine("-7% cooldown", .72, .61, 1))
        self.assertEqual(choose_card((heal, bolt), .5, {"healing wave"}, lines), heal)

    def test_crit_and_max_health_upgrades_count(self):
        first = Card(1, "Lightning Bolt", "COMMON", False, .28, .54)
        second = Card(2, "Lightning Bolt", "COMMON", False, .72, .54)
        lines = (TextLine("+4% critical strike", .28, .61, 1),
                 TextLine("+10% max health", .72, .61, 1))
        self.assertEqual(choose_card((first, second), .9, set(), lines), first)

    def test_learn_healing_wave_before_epic_or_legendary_upgrades(self):
        heal = Card(1, "Healing Wave", "UNCOMMON", True, .28, .54)
        spell = Card(2, "Searing Totem", "EPIC", False, .72, .54)
        lines = (TextLine("Takes a spell slot · 6/6", .28, .67, 1),
                 TextLine("+30% duration", .72, .61, 1))
        self.assertEqual(choose_card((heal, spell), .75, set(), lines), heal)
        self.assertEqual(choose_card((heal, spell), .75, set(), lines[1:]), heal)
        legendary = Card(2, "Searing Totem", "LEGENDARY", False, .72, .54)
        self.assertEqual(choose_card((heal, legendary), .75, set(), lines), heal)

    def test_legendary_stays_ahead_of_extra_targets(self):
        targets = Card(1, "Chain Lightning", "EPIC", False, .28, .54)
        legendary = Card(2, "Magma Totem", "LEGENDARY", False, .72, .54)
        lines = (TextLine("+2 targets", .28, .61, 1),
                 TextLine("+5% damage", .72, .61, 1))
        self.assertEqual(choose_card((targets, legendary), .9, self.full_build, lines), legendary)

    def test_critical_health_prioritizes_healing_wave_over_more_area(self):
        heal = Card(1, "Healing Wave", "COMMON", False, .28, .54)
        magma = Card(2, "Magma Totem", "RARE", False, .72, .54)
        lines = (TextLine("-6% cooldown", .28, .61, 1),
                 TextLine("+24% area", .72, .61, 1))
        self.assertEqual(choose_card((heal, magma), .02, {"healing wave"}, lines), heal)
        self.assertEqual(choose_card((heal, magma), .9, {"healing wave"}, lines), heal)

    def test_healing_rank_over_legendary_attack_even_without_readable_bonus(self):
        heal = Card(1, "Healing Wave", "COMMON", False, .28, .54)
        attack = Card(2, "Frost Shock", "LEGENDARY", False, .72, .54)
        self.assertEqual(choose_card((heal, attack), .4, self.full_build), heal)
        self.assertEqual(choose_card((heal, attack), .9, self.full_build), heal)

    def test_low_health_keeps_healing_priority_with_incomplete_build(self):
        heal = Card(1, "Healing Wave", "COMMON", False, .28, .54)
        magma = Card(2, "Magma Totem", "COMMON", False, .72, .54)
        lines = (TextLine("+60% area", .72, .61, 1),)
        self.assertEqual(choose_card((heal, magma), .4, {"healing wave"}, lines), heal)

    def test_healing_cooldown_beats_legendary_attack_at_full_health(self):
        attack = Card(1, "Fire Nova", "LEGENDARY", False, .28, .54)
        heal = Card(2, "Healing Wave", "COMMON", False, .50, .54)
        lines = (TextLine("Rank 1 » 2 -23% cooldown +65% damage", .28, .60, 1),
                 TextLine("Rank 1 » 2 -7% cooldown", .50, .60, 1))
        self.assertEqual(choose_card((attack, heal), .95, self.full_build, lines), heal)

    def test_early_healing_rank_beats_totem_duration(self):
        magma = Card(1, "Magma Totem", "UNCOMMON", False, .28, .54)
        heal = Card(2, "Healing Wave", "COMMON", False, .50, .54)
        lines = (TextLine("Rank 9 » 10 +21% duration", .28, .60, 1),
                 TextLine("Rank 4 » 5 +6% healing", .50, .60, 1))
        self.assertEqual(choose_card((magma, heal), .95, self.full_build, lines), heal)

    def test_high_rank_heal_still_beats_large_area_gain_at_critical_health(self):
        searing = Card(1, "Searing Totem", "COMMON", False, .28, .54)
        area = Card(2, "Fire Nova", "EPIC", False, .50, .54)
        heal = Card(3, "Healing Wave", "UNCOMMON", False, .72, .54)
        lines = (TextLine("Rank 3 » 4 -7% cooldown", .28, .61, 1),
                 TextLine("Rank 1 » 2 +35% area", .50, .61, 1),
                 TextLine("Rank 12 » 13 +4% healing", .72, .61, 1))
        self.assertEqual(choose_card((searing, area, heal), .06, self.full_build, lines), heal)
        faster_heal = lines[:-1] + (TextLine("Rank 12 » 13 -7% cooldown", .72, .61, 1),)
        self.assertEqual(choose_card((searing, area, heal), .06, self.full_build,
                                     faster_heal), heal)

    def test_high_rank_healing_wave_uses_best_cooldown_even_at_full_health(self):
        cards = (Card(1, "Healing Wave", "LEGENDARY", False, .28, .54),
                 Card(2, "Healing Wave", "COMMON", False, .50, .54),
                 Card(3, "Magma Totem", "EPIC", False, .72, .54))
        lines = (TextLine("Rank 12 » 13 -5% cooldown", .28, .61, 1),
                 TextLine("Rank 12 » 13 -10% cooldown", .50, .61, 1),
                 TextLine("Rank 12 » 13 -15% cooldown", .72, .61, 1))
        self.assertEqual(choose_card(cards, 1., self.full_build, lines), cards[1])

    def test_totem_cooldown_takes_priority_from_the_start_if_no_heal_is_offered(self):
        magma = Card(1, "Magma Totem", "COMMON", False, .28, .54)
        frost = Card(2, "Frost Shock", "LEGENDARY", False, .72, .54)
        lines = (TextLine("Rank 8 » 9 -10% cooldown", .28, .61, 1),
                 TextLine("Rank 8 » 9 +5% damage", .72, .61, 1))
        self.assertEqual(choose_card((magma, frost), .9, self.full_build, lines,
                                     game_seconds=60), magma)
        self.assertEqual(choose_card((magma, frost), .9, self.full_build, lines,
                                     game_seconds=480), magma)
        self.assertEqual(choose_card((magma, frost), .4, self.full_build, lines,
                                     game_seconds=480), magma)

    def test_later_totem_duration_can_win_but_heal_cooldown_stays_first(self):
        searing = Card(1, "Searing Totem", "COMMON", False, .28, .54)
        frost = Card(2, "Frost Shock", "LEGENDARY", False, .50, .54)
        heal = Card(3, "Healing Wave", "COMMON", False, .72, .54)
        lines = (TextLine("Rank 8 » 9 +20% duration", .28, .61, 1),
                 TextLine("Rank 8 » 9 +5% damage", .50, .61, 1),
                 TextLine("Rank 8 » 9 -5% cooldown", .72, .61, 1))
        self.assertEqual(choose_card((searing, frost), .9, self.full_build, lines,
                                     game_seconds=720), searing)
        self.assertEqual(choose_card((searing, frost, heal), .9, self.full_build,
                                     lines, game_seconds=720), heal)

    def test_skips_lightning_bolt_even_with_legendary_or_extra_target(self):
        bolt = Card(1, "Lightning Bolt", "LEGENDARY", False, .28, .54)
        lines = (TextLine("+2 targets", .28, .61, 1),)
        for spell in ("Magma Totem", "Healing Wave", "Frost Shock", "Searing Totem"):
            requested = Card(2, spell, "COMMON", False, .72, .54)
            self.assertEqual(choose_card((bolt, requested), .9, set(), lines), requested)
        other = Card(2, "Earth Shock", "COMMON", False, .72, .54)
        self.assertEqual(choose_card((bolt, other), .9, set(), lines), bolt)
        self.assertEqual(choose_card((bolt, other), .9, set(), ()), other)
        self.assertEqual(choose_card((bolt, other), .9, self.full_build, lines), bolt)


class HealthReadingTests(unittest.TestCase):
    @staticmethod
    def hud(fill: float, *, dimmed: bool = False) -> Image.Image:
        image = Image.new("RGB", (1727, 1371))
        draw = ImageDraw.Draw(image)
        draw.rectangle((140, 172, 306, 178), fill=(40, 35, 30))
        if fill > 0:
            draw.rectangle((140, 172, 140 + round(167 * fill) - 1, 178), fill=(3, 175, 1))
        draw.rectangle((140, 190, 306, 193), fill=(0, 0, 8 if dimmed else 160))
        return image

    def test_reads_green_portrait_bar_not_experience_counter(self):
        self.assertAlmostEqual(hud_health_fraction(self.hud(1)), 1.0)
        self.assertAlmostEqual(hud_health_fraction(self.hud(.25)), .25, delta=.01)

    def test_dimmed_choice_overlay_has_no_health_reading(self):
        self.assertIsNone(hud_health_fraction(self.hud(0, dimmed=True)))

    def test_portrait_resizes_during_play_and_grass_is_outside_the_bar(self):
        # Both layouts occurred in the same Feralas run. The old crop read
        # a full bar as 75% when the ground next to the portrait was dark.
        for left, end in ((115, 265), (136, 312)):
            for background in ((20, 20, 20), (35, 115, 24)):
                for fill in (0, .35, .88, 1):
                    with self.subTest(left=left, background=background, fill=fill):
                        image = Image.new("RGB", (1727, 1371), background)
                        draw = ImageDraw.Draw(image)
                        draw.rectangle((left, 170, end - 1, 181), fill=(20, 28, 12))
                        if fill:
                            edge = left + round((end - left) * fill)
                            draw.rectangle((left + 2, 170, edge - 1, 181), fill=(0, 180, 0))
                        draw.rectangle((left, 185, end - 1, 197), fill=(0, 0, 165))
                        self.assertAlmostEqual(hud_health_fraction(image), fill, delta=.015)

    def test_partial_mana_bar_does_not_inflate_health(self):
        image = self.hud(.5)
        ImageDraw.Draw(image).rectangle((230, 190, 306, 193), fill=(0, 0, 0))
        self.assertIsNone(hud_health_fraction(image))
