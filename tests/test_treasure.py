"""Use the visible change in stats when comparing worn and new treasure."""

import unittest

from PIL import Image, ImageDraw

from bot.vision import Card, TextLine, choose_card, choose_treasure, hud_health_fraction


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

    def test_duration_counts_only_the_increase_on_worn_items(self):
        self.assertEqual(self.pick("+ 30% spell duration", "+18% damage"), 1)
        self.assertEqual(self.pick("+28% » +30% totem duration", "-12% cooldowns"), 2)

    def test_explicit_extra_target_on_treasure(self):
        self.assertEqual(self.pick("+1 target", "+18% damage"), 1)
        self.assertEqual(self.pick("+1 targets", "+5% max health",
                                   rarities=("EPIC", "LEGENDARY")), 2)


class LevelUpTests(unittest.TestCase):
    cards = (Card(1, "Magma Totem", "COMMON", False, .28, .54),
             Card(2, "Healing Wave", "UNCOMMON", False, .50, .54),
             Card(3, "Lightning Bolt", "COMMON", False, .72, .54))

    def pick(self, area, cooldown, healing="+5% healing"):
        lines = (TextLine(area, .28, .61, 1), TextLine(healing, .50, .61, 1),
                 TextLine(cooldown, .72, .61, 1))
        return choose_card(self.cards, .90, {"healing wave"}, lines).name

    def test_prefers_area_on_magma_totem(self):
        self.assertEqual(self.pick("+33% area", "-5% cooldown"), "Magma Totem")

    def test_prefers_faster_lightning_bolt(self):
        self.assertEqual(self.pick("+12% area", "-13% cooldown"), "Lightning Bolt")

    def test_totem_duration_is_an_upgrade_but_base_duration_is_not(self):
        self.assertEqual(self.pick("+ 22% duration", "-5% cooldown"), "Magma Totem")
        self.assertEqual(self.pick("Lasts for 21 sec.", "-5% cooldown", healing=""), "Lightning Bolt")
        self.assertEqual(self.pick("-15% duration", "-5% cooldown", healing=""), "Lightning Bolt")

    def test_duration_and_cooldown_stack_on_one_card(self):
        self.assertEqual(self.pick("+15% duration -7% cooldown", "-10% cooldown"), "Magma Totem")

    def test_extra_target_beats_moderate_area_or_damage(self):
        self.assertEqual(self.pick("+18% area", "+1 targets"), "Lightning Bolt")
        self.assertEqual(self.pick("+34% damage", "+ 1 target"), "Lightning Bolt")
        self.assertEqual(self.pick("+18% area", "strikes 2 targets"), "Magma Totem")

    def test_extra_target_applies_to_totems(self):
        totem = Card(1, "Searing Totem", "COMMON", False, .28, .54)
        chain = Card(2, "Chain Lightning", "COMMON", False, .72, .54)
        lines = (TextLine("+1 targets", .28, .61, 1),
                 TextLine("+30% damage", .72, .61, 1))
        self.assertEqual(choose_card((totem, chain), .9, set(), lines), totem)

    def test_damage_and_healing_upgrades_count(self):
        self.assertEqual(self.pick("+10% area", "+34% damage"), "Lightning Bolt")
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

    def test_learn_healing_wave_in_final_slot_before_ordinary_upgrades(self):
        heal = Card(1, "Healing Wave", "UNCOMMON", True, .28, .54)
        spell = Card(2, "Searing Totem", "EPIC", False, .72, .54)
        lines = (TextLine("Takes a spell slot · 6/6", .28, .67, 1),
                 TextLine("+30% duration", .72, .61, 1))
        self.assertEqual(choose_card((heal, spell), .75, set(), lines), heal)
        self.assertEqual(choose_card((heal, spell), .75, set(), lines[1:]), spell)
        legendary = Card(2, "Searing Totem", "LEGENDARY", False, .72, .54)
        self.assertEqual(choose_card((heal, legendary), .75, set(), lines), legendary)

    def test_legendary_stays_ahead_of_extra_targets(self):
        targets = Card(1, "Lightning Bolt", "EPIC", False, .28, .54)
        legendary = Card(2, "Magma Totem", "LEGENDARY", False, .72, .54)
        lines = (TextLine("+2 targets", .28, .61, 1),
                 TextLine("+5% damage", .72, .61, 1))
        self.assertEqual(choose_card((targets, legendary), .9, set(), lines), legendary)

    def test_critical_health_prioritizes_healing_wave_over_more_area(self):
        heal = Card(1, "Healing Wave", "COMMON", False, .28, .54)
        magma = Card(2, "Magma Totem", "RARE", False, .72, .54)
        lines = (TextLine("-6% cooldown", .28, .61, 1),
                 TextLine("+24% area", .72, .61, 1))
        self.assertEqual(choose_card((heal, magma), .02, {"healing wave"}, lines), heal)
        self.assertEqual(choose_card((heal, magma), .9, {"healing wave"}, lines), magma)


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
