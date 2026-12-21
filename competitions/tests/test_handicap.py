import json
from pathlib import Path
import tempfile

from django.core.management import call_command
from django.test import TestCase

from competitions.models import (
    Competition,
    CompetitionEdition,
    Competitor,
    EditionRating,
    HandicapRuleSet,
)
from competitions.services.brookside_2026_tables import GRADE_SCALE
from competitions.services.handicap import (
    HandicapCalculationError,
    calculate_handicap,
    calculate_handicap_for_competitors,
    combine_doubles_grade,
)


class BrooksideHandicapTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_brookside_rulesets")
        cls.ruleset = HandicapRuleSet.objects.get(year=2026)

    def test_seed_brookside_rulesets_is_idempotent_and_complete_91_pairs(self):
        self.assertEqual(len(GRADE_SCALE), 13)
        self.assertEqual(GRADE_SCALE[0], "A*")
        self.assertNotIn("I", GRADE_SCALE)
        # 13 * 14 / 2 = 91 ordered pairs
        self.assertEqual(len(self.ruleset.men_mixed_table_json), 91)
        self.assertEqual(len(self.ruleset.women_table_json), 91)
        self.assertEqual(len(self.ruleset.doubles_combined_table_json), 91)

        # Re-running is 100% idempotent
        call_command("seed_brookside_rulesets")
        self.assertEqual(HandicapRuleSet.objects.filter(year=2026).count(), 1)

        # --file override works cleanly
        with tempfile.TemporaryDirectory() as tmp:
            custom_path = Path(tmp) / "custom_ruleset.json"
            custom_path.write_text(
                json.dumps(
                    {
                        "name": "Brookside Test Override",
                        "year": 2030,
                        "men_mixed_table_json": self.ruleset.men_mixed_table_json,
                        "women_table_json": self.ruleset.women_table_json,
                        "doubles_combined_table_json": self.ruleset.doubles_combined_table_json,
                        "notes": "Custom file seed",
                    }
                ),
                encoding="utf-8",
            )
            call_command("seed_brookside_rulesets", file_path=str(custom_path))
            rs_2030 = HandicapRuleSet.objects.get(year=2030)
            self.assertEqual(rs_2030.name, "Brookside Test Override")

    def test_table_1_men_singles_and_symmetry(self):
        # Level match
        res_eq = calculate_handicap(
            ruleset=self.ruleset,
            category="men",
            is_doubles=False,
            side_a_grades=["D"],
            side_b_grades=["D"],
        )
        self.assertEqual(res_eq.status, "ok")
        self.assertEqual(res_eq.table_used, "table_1")
        self.assertEqual(res_eq.higher_side, "level")
        self.assertEqual(res_eq.higher_serving, {"higher": 0, "lower": 0})
        self.assertEqual(res_eq.lower_serving, {"higher": 0, "lower": 0})

        # A vs F (diff 5): higher serving -15/30, lower serving -15/15
        res_af = calculate_handicap(
            ruleset=self.ruleset,
            category="men",
            is_doubles=False,
            side_a_grades=["A"],
            side_b_grades=["F"],
        )
        self.assertEqual(res_af.higher_side, "a")
        self.assertEqual(res_af.higher_serving, {"higher": -15, "lower": 30})
        self.assertEqual(res_af.lower_serving, {"higher": -15, "lower": 15})

        # Symmetry: F vs A flips higher_side to 'b' with identical point allocations
        res_fa = calculate_handicap(
            ruleset=self.ruleset,
            category="men",
            is_doubles=False,
            side_a_grades=["F"],
            side_b_grades=["A"],
        )
        self.assertEqual(res_fa.higher_side, "b")
        self.assertEqual(res_fa.higher_grade, "A")
        self.assertEqual(res_fa.lower_grade, "F")
        self.assertEqual(res_fa.higher_serving, res_af.higher_serving)
        self.assertEqual(res_fa.lower_serving, res_af.lower_serving)

        # A vs H (diff 7): -30/30 on higher serve, -15/30 on lower serve
        res_ah = calculate_handicap(
            ruleset=self.ruleset,
            category="men",
            is_doubles=False,
            side_a_grades=["A"],
            side_b_grades=["H"],
        )
        self.assertEqual(res_ah.higher_serving, {"higher": -30, "lower": 30})
        self.assertEqual(res_ah.lower_serving, {"higher": -15, "lower": 30})

        # A vs J (diff 8, skipping I): max cap -30/30 both service games
        res_aj = calculate_handicap(
            ruleset=self.ruleset,
            category="men",
            is_doubles=False,
            side_a_grades=["A"],
            side_b_grades=["J"],
        )
        self.assertEqual(res_aj.higher_serving, {"higher": -30, "lower": 30})
        self.assertEqual(res_aj.lower_serving, {"higher": -30, "lower": 30})

    def test_table_2_women_exact_non_uniform_pairs(self):
        # A vs G (diff 6): (-15, 30) / (-15, 15)
        ag = calculate_handicap(
            ruleset=self.ruleset,
            category="women",
            is_doubles=False,
            side_a_grades=["A"],
            side_b_grades=["G"],
        )
        self.assertEqual(ag.table_used, "table_2")
        self.assertEqual(ag.higher_serving, {"higher": -15, "lower": 30})
        self.assertEqual(ag.lower_serving, {"higher": -15, "lower": 15})

        # D vs K (ALSO diff 6!): (-15, 15) / (-15, 15) — differs from A vs G!
        dk = calculate_handicap(
            ruleset=self.ruleset,
            category="women",
            is_doubles=False,
            side_a_grades=["D"],
            side_b_grades=["K"],
        )
        self.assertEqual(dk.higher_serving, {"higher": -15, "lower": 15})
        self.assertEqual(dk.lower_serving, {"higher": -15, "lower": 15})

        # A vs H (diff 7): (-15, 30) / (-15, 30) vs B vs J (diff 7): (-15, 30) / (-15, 15)
        ah = calculate_handicap(
            ruleset=self.ruleset,
            category="women",
            is_doubles=False,
            side_a_grades=["A"],
            side_b_grades=["H"],
        )
        bj = calculate_handicap(
            ruleset=self.ruleset,
            category="women",
            is_doubles=False,
            side_a_grades=["B"],
            side_b_grades=["J"],
        )
        self.assertEqual(ah.lower_serving, {"higher": -15, "lower": 30})
        self.assertEqual(bj.lower_serving, {"higher": -15, "lower": 15})

        # C vs M (diff 9): (-30, 30) / (-15, 30) vs B vs L (diff 9): (-15, 30) / (-15, 30)
        cm = calculate_handicap(
            ruleset=self.ruleset,
            category="women",
            is_doubles=False,
            side_a_grades=["C"],
            side_b_grades=["M"],
        )
        bl = calculate_handicap(
            ruleset=self.ruleset,
            category="women",
            is_doubles=False,
            side_a_grades=["B"],
            side_b_grades=["L"],
        )
        self.assertEqual(cm.higher_serving, {"higher": -30, "lower": 30})
        self.assertEqual(bl.higher_serving, {"higher": -15, "lower": 30})

    def test_table_3_doubles_derivation_and_order_insensitivity(self):
        # Non-trivial same-grade shifts from official 2026 PDF
        self.assertEqual(combine_doubles_grade("B", "B", self.ruleset), "A")
        self.assertEqual(combine_doubles_grade("D", "D", self.ruleset), "C")
        self.assertEqual(combine_doubles_grade("F", "F", self.ruleset), "E")
        self.assertEqual(combine_doubles_grade("L", "L", self.ruleset), "M")

        # Order insensitivity & F-row exact mappings
        self.assertEqual(combine_doubles_grade("A", "E", self.ruleset), "C")
        self.assertEqual(combine_doubles_grade("E", "A", self.ruleset), "C")
        self.assertEqual(combine_doubles_grade("H", "K", self.ruleset), "J")
        self.assertEqual(combine_doubles_grade("F", "K", self.ruleset), "H")
        self.assertEqual(combine_doubles_grade("F", "M", self.ruleset), "J")

        # Full Men's Doubles: (B, B) -> A vs (G, K) -> H -> Table 1 A vs H (-30/30, -15/30)
        res = calculate_handicap(
            ruleset=self.ruleset,
            category="men",
            is_doubles=True,
            side_a_grades=["B", "B"],
            side_b_grades=["K", "G"],
        )
        self.assertEqual(res.status, "ok")
        self.assertEqual(res.table_used, "table_1")
        self.assertEqual(res.effective_grade_a, "A")
        self.assertEqual(res.effective_grade_b, "H")
        self.assertEqual(res.higher_serving, {"higher": -30, "lower": 30})
        self.assertEqual(res.lower_serving, {"higher": -15, "lower": 30})

        # Women's Doubles uses Table 3 then Table 2: (B, B)->A vs (F, M)->J -> Table 2 A vs J (-15/30, -15/30)
        w_res = calculate_handicap(
            ruleset=self.ruleset,
            category="women",
            is_doubles=True,
            side_a_grades=["B", "B"],
            side_b_grades=["F", "M"],
        )
        self.assertEqual(w_res.table_used, "table_2")
        self.assertEqual(w_res.effective_grade_a, "A")
        self.assertEqual(w_res.effective_grade_b, "J")
        self.assertEqual(w_res.higher_serving, {"higher": -15, "lower": 30})
        self.assertEqual(w_res.lower_serving, {"higher": -15, "lower": 30})

    def test_mixed_doubles_exemption_never_uses_table_3(self):
        # Mixed pairs pass 1 standalone Mixed grade per side -> Table 1 directly
        mixed_res = calculate_handicap(
            ruleset=self.ruleset,
            category="mixed",
            is_doubles=True,
            side_a_grades=["B"],
            side_b_grades=["G"],
        )
        self.assertEqual(mixed_res.table_used, "table_1")
        self.assertIsNone(mixed_res.doubles_derivation)
        self.assertEqual(mixed_res.higher_serving, {"higher": -15, "lower": 30})
        self.assertEqual(mixed_res.lower_serving, {"higher": -15, "lower": 15})

        # Attempting to pass 2 individual grades for Mixed is rejected
        with self.assertRaises(HandicapCalculationError):
            calculate_handicap(
                ruleset=self.ruleset,
                category="mixed",
                is_doubles=True,
                side_a_grades=["A", "D"],
                side_b_grades=["C", "E"],
            )

        # Lookups by competitor IDs use standalone Mixed EditionRating, NOT individual Men/Women ratings!
        comp = Competition.objects.create(name="Brookside", slug="brookside")
        ed = CompetitionEdition.objects.create(
            competition=comp,
            year=2026,
            slug="2026",
            name="Brookside 2026",
            handicap_ruleset=self.ruleset,
        )
        p1 = Competitor.objects.create(first_name="P1", last_name="One")
        p2 = Competitor.objects.create(first_name="P2", last_name="Two")
        p3 = Competitor.objects.create(first_name="P3", last_name="Three")
        p4 = Competitor.objects.create(first_name="P4", last_name="Four")

        # Give them Men/Women ratings that WOULD produce different Table 3 grades if misused
        EditionRating.objects.create(edition=ed, category="men", grade="A", competitor=p1)
        EditionRating.objects.create(edition=ed, category="women", grade="A", competitor=p2)
        # Standalone Mixed ratings: (p1, p2) -> D, (p3, p4) -> G (diff 3 -> -15/15, 0/15)
        EditionRating.objects.create(
            edition=ed, category="mixed", grade="D", competitor_a=p2, competitor_b=p1
        )
        EditionRating.objects.create(
            edition=ed, category="mixed", grade="G", competitor_a=p3, competitor_b=p4
        )

        by_id = calculate_handicap_for_competitors(
            edition=ed,
            category="mixed",
            is_doubles=True,
            side_a_competitor_ids=[p1.id, p2.id],
            side_b_competitor_ids=[p4.id, p3.id],
        )
        self.assertEqual(by_id.effective_grade_a, "D")
        self.assertEqual(by_id.effective_grade_b, "G")
        self.assertEqual(by_id.higher_serving, {"higher": -15, "lower": 15})
        self.assertEqual(by_id.lower_serving, {"higher": 0, "lower": 15})

    def test_tbc_and_invalid_grade_handling(self):
        tbc_res = calculate_handicap(
            ruleset=self.ruleset,
            category="men",
            is_doubles=False,
            side_a_grades=["C"],
            side_b_grades=["TBC"],
        )
        self.assertEqual(tbc_res.status, "tbc")
        self.assertIsNone(tbc_res.higher_serving)
        self.assertIsNone(tbc_res.lower_serving)

        # Doubles with one TBC player yields TBC cleanly
        tbc_dbl = calculate_handicap(
            ruleset=self.ruleset,
            category="women",
            is_doubles=True,
            side_a_grades=["C", "TBC"],
            side_b_grades=["D", "E"],
        )
        self.assertEqual(tbc_dbl.status, "tbc")
        self.assertEqual(tbc_dbl.effective_grade_a, "TBC")
        self.assertEqual(tbc_dbl.effective_grade_b, "D")

        # Grade 'I' is skipped on club scale and rejected
        with self.assertRaises(HandicapCalculationError):
            calculate_handicap(
                ruleset=self.ruleset,
                category="men",
                is_doubles=False,
                side_a_grades=["I"],
                side_b_grades=["C"],
            )

    def test_historic_2003_2005_rulesets_use_table_4_for_women_and_mixed(self):
        rs_2003 = HandicapRuleSet.objects.get(year=2003)
        rs_2004 = HandicapRuleSet.objects.get(year=2004)
        self.assertTrue(rs_2003.mixed_uses_women_table)
        self.assertTrue(rs_2004.mixed_uses_women_table)
        self.assertFalse(self.ruleset.mixed_uses_women_table)

        # 2003 preserves F:M -> E whereas 2004+ has F:M -> J
        self.assertEqual(combine_doubles_grade("F", "M", rs_2003), "E")
        self.assertEqual(combine_doubles_grade("F", "M", rs_2004), "J")

        # Women's E vs M matches verified 2004 ScheduleD (-15/30, -15/15 vs 2026 -15/30, -15/30)
        res_wom_04 = calculate_handicap(
            ruleset=rs_2004,
            category="women",
            is_doubles=False,
            side_a_grades=["E"],
            side_b_grades=["M"],
        )
        self.assertEqual(res_wom_04.table_used, "table_2")
        self.assertTrue(res_wom_04.mixed_uses_women_table)
        self.assertEqual(res_wom_04.higher_serving, {"higher": -15, "lower": 30})
        self.assertEqual(res_wom_04.lower_serving, {"higher": -15, "lower": 15})

        # Mixed Doubles under 2004 ruleset routes to Table 2 (Ladies & Mixed) instead of Table 1
        res_mix_04 = calculate_handicap(
            ruleset=rs_2004,
            category="mixed",
            is_doubles=True,
            side_a_grades=["A"],
            side_b_grades=["M"],
        )
        self.assertEqual(res_mix_04.table_used, "table_2")
        self.assertTrue(res_mix_04.mixed_uses_women_table)
        self.assertEqual(res_mix_04.higher_serving, {"higher": -15, "lower": 30})
        self.assertEqual(res_mix_04.lower_serving, {"higher": -15, "lower": 30})

        # 2026 Mixed remains on Table 1 (-30/30, -30/30 for A vs M)
        res_mix_26 = calculate_handicap(
            ruleset=self.ruleset,
            category="mixed",
            is_doubles=True,
            side_a_grades=["A"],
            side_b_grades=["M"],
        )
        self.assertEqual(res_mix_26.table_used, "table_1")
        self.assertFalse(res_mix_26.mixed_uses_women_table)
        self.assertEqual(res_mix_26.higher_serving, {"higher": -30, "lower": 30})
        self.assertEqual(res_mix_26.lower_serving, {"higher": -30, "lower": 30})

        # Historic 2003/2004 Table 4 also has 91 entries and consistent A* rows
        self.assertEqual(len(rs_2003.women_table_json), 91)
        self.assertEqual(len(rs_2004.women_table_json), 91)
        for lower in ("L", "M"):
            r_hist = calculate_handicap(
                ruleset=rs_2004,
                category="women",
                is_doubles=False,
                side_a_grades=["A*"],
                side_b_grades=[lower],
            )
            self.assertEqual(r_hist.higher_serving, {"higher": -30, "lower": 30})
            self.assertEqual(r_hist.lower_serving, {"higher": -15, "lower": 30})

    def test_a_star_tables_1_2_3_and_minus_40_cap(self):
        # Table 1 (Men's & Mixed): A* steps 1 point harder than A vs X, capped at -40/30 vs -30/30
        t1_expected = {
            "A*": ((0, 0), (0, 0)),
            "A": ((0, 15), (0, 0)),
            "B": ((0, 15), (0, 15)),
            "C": ((-15, 15), (0, 15)),
            "D": ((-15, 15), (-15, 15)),
            "E": ((-15, 30), (-15, 15)),
            "F": ((-15, 30), (-15, 30)),
            "G": ((-30, 30), (-15, 30)),
            "H": ((-30, 30), (-30, 30)),
            "J": ((-40, 30), (-30, 30)),
            "K": ((-40, 30), (-30, 30)),
            "L": ((-40, 30), (-30, 30)),
            "M": ((-40, 30), (-30, 30)),
        }
        for opp, (hs, ls) in t1_expected.items():
            res = calculate_handicap(
                ruleset=self.ruleset,
                category="men",
                is_doubles=False,
                side_a_grades=["A*"],
                side_b_grades=[opp],
            )
            self.assertEqual(res.higher_serving, {"higher": hs[0], "lower": hs[1]}, opp)
            self.assertEqual(res.lower_serving, {"higher": ls[0], "lower": ls[1]}, opp)

        # Non-A* matchups remain capped at (-30, 30) / (-30, 30)
        for hg, lg in (("A", "J"), ("A", "K"), ("A", "L"), ("A", "M"), ("B", "M")):
            res = calculate_handicap(
                ruleset=self.ruleset,
                category="men",
                is_doubles=False,
                side_a_grades=[hg],
                side_b_grades=[lg],
            )
            self.assertEqual(res.higher_serving, {"higher": -30, "lower": 30}, f"{hg}:{lg}")
            self.assertEqual(res.lower_serving, {"higher": -30, "lower": 30}, f"{hg}:{lg}")

        # Table 2 (Women's): includes E/F and H/J/K flat spots plus -40 cap vs M
        t2_expected = {
            "A*": ((0, 0), (0, 0)),
            "A": ((0, 15), (0, 0)),
            "E": ((-15, 30), (-15, 15)),
            "F": ((-15, 30), (-15, 15)),
            "G": ((-15, 30), (-15, 30)),
            "H": ((-30, 30), (-15, 30)),
            "J": ((-30, 30), (-15, 30)),
            "K": ((-30, 30), (-15, 30)),
            "L": ((-30, 30), (-30, 30)),
            "M": ((-40, 30), (-30, 30)),
        }
        for opp, (hs, ls) in t2_expected.items():
            res = calculate_handicap(
                ruleset=self.ruleset,
                category="women",
                is_doubles=False,
                side_a_grades=["A*"],
                side_b_grades=[opp],
            )
            self.assertEqual(res.higher_serving, {"higher": hs[0], "lower": hs[1]}, opp)
            self.assertEqual(res.lower_serving, {"higher": ls[0], "lower": ls[1]}, opp)

        # Table 3 (Doubles Combined): A* + partner is 1 grade stronger than A + partner (capped at A*)
        t3_expected = {
            "A*": "A*",
            "A": "A*",
            "B": "A*",
            "C": "A",
            "D": "A",
            "E": "B",
            "F": "B",
            "G": "C",
            "H": "C",
            "J": "D",
            "K": "D",
            "L": "E",
            "M": "E",
        }
        for partner, expected in t3_expected.items():
            self.assertEqual(combine_doubles_grade("A*", partner, self.ruleset), expected)
            self.assertEqual(combine_doubles_grade(partner, "A*", self.ruleset), expected)

        # Full doubles calculation: (A*, C) -> A vs (D, E) -> D -> Table 1 A:D (-15/15, 0/15)
        dbl = calculate_handicap(
            ruleset=self.ruleset,
            category="men",
            is_doubles=True,
            side_a_grades=["A*", "C"],
            side_b_grades=["D", "E"],
        )
        self.assertEqual(dbl.effective_grade_a, "A")
        self.assertEqual(dbl.effective_grade_b, "D")
        self.assertEqual(dbl.higher_serving, {"higher": -15, "lower": 15})
        self.assertEqual(dbl.lower_serving, {"higher": 0, "lower": 15})
