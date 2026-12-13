import json

from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.test import TestCase

from api.auth import create_access_token
from competitions.models import (
    Competition,
    CompetitionEdition,
    Competitor,
    Draw,
    DrawEntrant,
    EditionRating,
    HandicapRuleSet,
)
from competitions.permissions import (
    BROOKSIDE_ORGANISER_GROUP,
    CHAMPIONSHIP_ORGANISER_GROUP,
)
from competitions.services.entries import preview_csv_entries
from competitions.services.partner_matcher import (
    clean_partner_comment_segments,
    is_seeking_partner_comment,
    match_doubles_partners_from_comments,
)


def _auth_headers(user: User) -> dict:
    token, _ = create_access_token(user)
    return {"HTTP_AUTHORIZATION": f"Bearer {token}"}


REALISTIC_SUMMER_TOURNAMENT_CSV = '''"Titel","Member ID","Name","Email","Mobile","Comment","Outstanding",
"Summer Tournament: Men's Doubles","1433","Alex Brown","alexjbrown237@gmail.com","7814 435 656","Christian Brown","0.00",
"Summer Tournament: Men's Doubles","1094","Antonio Agresta","aagresta@hotmail.com","7769 882102","","0.00",
"Summer Tournament: Men's Doubles","1145","Antos Tytko","antost@hotmail.co.uk","7903 861071","Caleb Rowlands","0.00",
"Summer Tournament: Men's Doubles","1062","Bartu Akcaba","bartu@akcaba.com","07402275829","","0.00",
"Summer Tournament: Men's Doubles","1109","Ben Graves","btgraves1997@gmail.com","07754249942","I will play with Kevin Balon","0.00",
"Summer Tournament: Men's Doubles","1431","Benjy Barron","nicola_barron@hotmail.com","07939 084181","Partner Luca Ridard","0.00",
"Summer Tournament: Men's Doubles","3100","Caleb Rowlands","caleblrowlands@hotmail.co.uk","7803295194","Antos Tytko","0.00",
"Summer Tournament: Men's Doubles","1434","Christian Brown","isobeljbrown@hotmail.co.uk","07814 435 656","Alex Brown ( 1433 )","0.00",
"Summer Tournament: Men's Doubles","1155","Christopher Howe","chrisxhowe@gmail.com","07719334731","Jane Sumner","0.00",
"Summer Tournament: Men's Doubles","1132","Daniel Sanderson","dansanderson25@gmail.com","07989032923","Partner - Antonio Agresta","0.00",
"Summer Tournament: Men's Doubles","1299","Dylan Basdeo","d_basdeo@hotmail.com","7521 374705","partner: paul guenault","0.00",
"Summer Tournament: Men's Doubles","1056","Jonathan Zahedieh","jzahedieh@gmail.com","07872 934 416","Robert MORTON","0.00",
"Summer Tournament: Men's Doubles","1078","Kevin Balon","kevin.balon@gmail.com","07821 772095","Ben Graves","0.00",
"Summer Tournament: Men's Doubles","1446","Luca Ridard","helenridard@me.com","07802 603 519","Benjy Barron","0.00",
"Summer Tournament: Men's Doubles","1163","Martin Wray","martinwandmartinw@hotmail.com","07917385756","Philip Barnes","0.00",
"Summer Tournament: Men's Doubles","1228","Michael Robinson","mail@michael-r.co.uk","07471123007","Doubles with Peter Mattravers","0.00",
"Summer Tournament: Men's Doubles","1285","Oleg Khomenko","oleg.khomenko@allenovery.com","07557 166106","Please pair me with Savva Khomenko","0.00",
"Summer Tournament: Men's Doubles","1037","Paul Coldwell","paulcoldwell@virginmedia.com","07855 053 651","Chris Howe","0.00",
"Summer Tournament: Men's Doubles","1202","Paul Guénault","p.guenault@btinternet.com","07971 841602","Partner is Dylan Basdeo","0.00",
"Summer Tournament: Men's Doubles","1125","Peter Mattravers","peter.mattravers@gmail.com","07970 749065","Playing with Michael Robinson","0.00",
"Summer Tournament: Men's Doubles","1089","Philip Neville Barnes","philipnbarnes@gmail.com","+447879430043","Partner: Martin Wray","0.00",
"Summer Tournament: Men's Doubles","1126","Richard Rogers","rogersrichard101@gmail.com","07818 076 570","Steve SR","0.00",
"Summer Tournament: Men's Doubles","1159","Richard Tusting","rich.tea99@gmail.com","0798 555 0019","","0.00",
"Summer Tournament: Men's Doubles","1348","Rob Morton","robertmorton99@hotmail.com","7940 255 762","Entering with Jonathan Zahedieh","0.00",
"Summer Tournament: Men's Doubles","2522","Robin Watts","r.a.watts97@btinternet.com","7548196017","Sasha Calderwood","0.00",
"Summer Tournament: Men's Doubles","1272","Sam Rot","sam.rot@hotmail.com","07501 768443","Bartu Akcaba","0.00",
"Summer Tournament: Men's Doubles","1074","Sasha Calderwood","Calderwoodr@hotmail.com","07411498363","Robin watts","0.00",
"Summer Tournament: Men's Doubles","1653","Savva Khomenko","alexafranz@yahoo.com","07481487947","Can I please with Oleg Khomenko please","0.00",
"Summer Tournament: Men's Doubles","1104","Steve Scott-Robson","stevescottrobson@gmail.com","07952 976 627","Steve Scott Robson, partnering Richard Rogers in men's doubles","0.00",
"Summer Tournament: Men's Singles","1294","Abhik Sen","abhiksen@hotmail.com","07773397884","Summer tournament; men's singles","0.00",
"Summer Tournament: Men's Singles","1433","Alex Brown","alexjbrown237@gmail.com","7814 435 656","","0.00",
"Summer Tournament: Mixed Doubles","1050","Adam Pozner","pozner.adam@gmail.com","07890744501","A N Other","0.00",
"Summer Tournament: Mixed Doubles","1207","akis patsalides","akis.patsalides@gmail.com","07961 190975","","0.00",
"Summer Tournament: Mixed Doubles","1298","Andy Blustin","andy.blustin@gmail.com","07764335384","Playing with Leanne hoffman","0.00",
"Summer Tournament: Mixed Doubles","1108","Anjali Turner","anjali.turner@hotmail.co.uk","07816504975","Jeffery Shiu","0.00",
"Summer Tournament: Mixed Doubles","1094","Antonio Agresta","aagresta@hotmail.com","7769 882102","Pallini","0.00",
"Summer Tournament: Mixed Doubles","1145","Antos Tytko","antost@hotmail.co.uk","7903 861071","Hannah Bernsau","0.00",
"Summer Tournament: Mixed Doubles","1109","Ben Graves","btgraves1997@gmail.com","07754249942","I will play with Ursule T, thanks!","0.00",
"Summer Tournament: Mixed Doubles","1360","Caterina Pallini","caterinapallini95@gmail.com","7491552866","","0.00",
"Summer Tournament: Mixed Doubles","3108","Charlotte arnopp","Cferry123@hotmail.com","7585742061","Sarah Burke","0.00",
"Summer Tournament: Mixed Doubles","1155","Christopher Howe","chrisxhowe@gmail.com","07719334731","","0.00",
"Summer Tournament: Mixed Doubles","1132","Daniel Sanderson","dansanderson25@gmail.com","07989032923","Partner - Jess Geary","0.00",
"Summer Tournament: Mixed Doubles","3325","Elise Landor","esandison@gmail.com","07604858202","Playing with Caroline","0.00",
"Summer Tournament: Mixed Doubles","3028","Hannah Bernsau","hannah.bernsau@web.de","7880349964","Antos Tytko","0.00",
"Summer Tournament: Mixed Doubles","1188","Ismilda Mallinder","ismildaa@hotmail.com","+447947695175","James Mallinder","0.00",
"Summer Tournament: Mixed Doubles","2207","James Mallinder","james.mallinder@shell.com","07889115357","Ismilda Mallinder","0.00",
"Summer Tournament: Mixed Doubles","1065","Jane Sumner","danielandanna@aol.com","07814 795 230","Chris Howe is my partner","0.00",
"Summer Tournament: Mixed Doubles","1242","Jeffrey Shiu","kangashoo@gmail.com","07796 838774","Partner Anjali Turner","0.00",
"Summer Tournament: Mixed Doubles","3417","Jessica Geary","jessica.geary1@gmail.com","7720332580","Partner: Dan Sanderson","0.00",
"Summer Tournament: Mixed Doubles","1151","Kate Stevens","katestevens@blueyonder.co.uk","07901554258","Phil Rudling","0.00",
"Summer Tournament: Mixed Doubles","1078","Kevin Balon","kevin.balon@gmail.com","07821 772095","Sarah Burke","0.00",
"Summer Tournament: Mixed Doubles","1219","Kirsty Elizabeth Himpfen-Jones","kirstyhimpfenjones@gmail.com","07818438614","","0.00",
"Summer Tournament: Mixed Doubles","1292","Leanne Hoffman","lhoffmancoaching@gmail.com","7778 136995","Playing with Andrew blustin.","0.00",
"Summer Tournament: Mixed Doubles","1163","Martin Wray","martinwandmartinw@hotmail.com","07917385756","Philip Barnes
Sharon Webber","0.00",
"Summer Tournament: Mixed Doubles","1234","Michela Antonelli","miki.micki@gmail.com","07762525077","Pavel Markievic","0.00",
"Summer Tournament: Mixed Doubles","1037","Paul Coldwell","paulcoldwell@virginmedia.com","07855 053 651","Sue Ellam","0.00",
"Summer Tournament: Mixed Doubles","1408","Pavel Markiewicz","highgate.pista@gmail.com","7833671271","Partner: Michela Antonelli","0.00",
"Summer Tournament: Mixed Doubles","1018","Rachel Lewis","lewisrachel@yahoo.com","07944297736","With Richard Rogers","0.00",
"Summer Tournament: Mixed Doubles","3105","Richard Arnopp","richard.d.arnopp@gmail.com","07505323469","","0.00",
"Summer Tournament: Mixed Doubles","1126","Richard Rogers","rogersrichard101@gmail.com","07818 076 570","Rachel Lewis (unless one of the many others she asked before me suddenly become available!)","0.00",
"Summer Tournament: Mixed Doubles","1159","Richard Tusting","rich.tea99@gmail.com","0798 555 0019","","0.00",
"Summer Tournament: Mixed Doubles","1196","Roy Maybury","rsmaybury@gmail.com","07928 546 939","Partnered with kirsty","0.00",
"Summer Tournament: Mixed Doubles","1204","Sara Zadeh","sara.moslemizadeh@gmail.com","7939 812045","","0.00",
"Summer Tournament: Mixed Doubles","1215","Sarah Burke","sarahburke@burkeniazi.com","07966 482008","Kevin Balon","0.00",
"Summer Tournament: Mixed Doubles","2376","Shamama","shamamah@hotmail.com","07754618218","Shivam Mitra is my doubles partner","0.00",
"Summer Tournament: Mixed Doubles","1117","Sharon Webber","shazwebber61@gmail.com","07528 718 422","Partner Martin Wray","0.00",
"Summer Tournament: Mixed Doubles","1102","Sheila Kavanagh","sheilakavanagh@btinternet.com","07930 337868","","0.00",
"Summer Tournament: Mixed Doubles","2161","Shivam mitra","shivamm389@gmail.com","7385400795","Shamama Deen","0.00",
"Summer Tournament: Mixed Doubles","1283","Stephen Boxer","stephenboxer6@gmail.com","07988 344721","","0.00",
"Summer Tournament: Mixed Doubles","1027","Sue Ellam","susanvellam@btinternet.com","07710 351 364","","0.00",
"Summer Tournament: Mixed Doubles","2450","Ursule Taujanskaite","ursuletaujanskaite02@gmail.com","7473376189","Ben Graves","0.00",
"Summer Tournament: Mixed Doubles","2841","vince pope","vince@beetrootmusic.com","07545639751","I don’t have a partner - can you match me with someone ? 
Thanks","0.00",
"Summer Tournament: Women's Doubles","1108","Anjali Turner","anjali.turner@hotmail.co.uk","07816504975","Sophie Clarke","0.00",
"Summer Tournament: Women's Doubles","1118","Caroline Jane Coffin","caras.coffin@gmail.com","07595955060","","0.00",
"Summer Tournament: Women's Doubles","1360","Caterina Pallini","caterinapallini95@gmail.com","7491552866","Michela Antonelli","0.00",
"Summer Tournament: Women's Doubles","3108","Charlotte arnopp","Cferry123@hotmail.com","7585742061","Sarah Burke","0.00",
"Summer Tournament: Women's Doubles","1176","Diana Muggleston","dianamuggleston@gmail.com","07896515392","","0.00",
"Summer Tournament: Women's Doubles","3325","Elise Landor","esandison@gmail.com","07604858202","Playing with caroline","0.00",
"Summer Tournament: Women's Doubles","1188","Ismilda Mallinder","ismildaa@hotmail.com","+447947695175","Nathalie Crabtree","0.00",
"Summer Tournament: Women's Doubles","1065","Jane Sumner","danielandanna@aol.com","07814 795 230","Patsy is my partner","0.00",
"Summer Tournament: Women's Doubles","3417","Jessica Geary","jessica.geary1@gmail.com","7720332580","Partner: Lucy Dean","0.00",
"Summer Tournament: Women's Doubles","1015","Jill Russell","jill@jillrussell.london","07740943533","Sharon Webber","0.00",
"Summer Tournament: Women's Doubles","1406","Kay Taylor","scallyanglo@hotmail.co.uk","7896360300","Sue Barrowcliffe","0.00",
"Summer Tournament: Women's Doubles","1167","Liu Li","liu.li.london@gmail.com","07759 133909","Partner Sarah Zadeh","0.00",
"Summer Tournament: Women's Doubles","34","Lucy Dean","lucy.dean@highgate-tennis.co.uk","07846872043","Jessica Geary","0.00",
"Summer Tournament: Women's Doubles","3244","Madeleine Maine","madeleine.maine@outlook.com","07972177369","Susan Paterson","0.00",
"Summer Tournament: Women's Doubles","1234","Michela Antonelli","miki.micki@gmail.com","07762525077","Caterina Pallini","0.00",
"Summer Tournament: Women's Doubles","1146","Natalie Crabtree","nataliejc11@hotmail.com","07736 302899","Ladies doubles partner - Issy Malinder","0.00",
"Summer Tournament: Women's Doubles","1124","Patsy Nightingale","patsy.nightingale@gmail.com","07813075168","","0.00",
"Summer Tournament: Women's Doubles","1137","Pippa Hammond","pippahammond@gmail.com","07767 238854","Diana Muggleston","0.00",
"Summer Tournament: Women's Doubles","1018","Rachel Lewis","lewisrachel@yahoo.com","07944297736","Playing with sheila","0.00",
"Summer Tournament: Women's Doubles","1204","Sara Zadeh","sara.moslemizadeh@gmail.com","7939 812045","","0.00",
"Summer Tournament: Women's Doubles","1215","Sarah Burke","sarahburke@burkeniazi.com","07966 482008","","0.00",
"Summer Tournament: Women's Doubles","1117","Sharon Webber","shazwebber61@gmail.com","07528 718 422","Partner Jill Russell","0.00",
"Summer Tournament: Women's Doubles","1102","Sheila Kavanagh","sheilakavanagh@btinternet.com","07930 337868","","0.00",
"Summer Tournament: Women's Doubles","1377","Sophie Clarke","clarkesophie94@hotmail.co.uk","07760193134","Anjali Turner","0.00",
"Summer Tournament: Women's Doubles","1225","Sue Barrowcliffe","sbarrowcliffe1258@gmail.com","07767 830095","Play with Kay Taylor","0.00",
"Summer Tournament: Women's Doubles","1044","Susan Paterson","suzy_p@msn.com","07946 376911","","0.00",
"Summer Tournament: Women's Singles","1108","Anjali Turner","anjali.turner@hotmail.co.uk","07816504975","","0.00",
"","","","","","","0.00**",
'''


class PartnerMatcherUnitTests(TestCase):
    def test_seeking_partner_and_comment_cleaning_helpers(self):
        self.assertTrue(is_seeking_partner_comment("A N Other"))
        self.assertTrue(
            is_seeking_partner_comment(
                "I don’t have a partner - can you match me with someone ? \nThanks"
            )
        )
        self.assertTrue(is_seeking_partner_comment("I don\ufffdt have a partner"))
        self.assertFalse(is_seeking_partner_comment("Please pair me with Savva Khomenko"))
        self.assertFalse(
            is_seeking_partner_comment("Can I please with Oleg Khomenko please")
        )

        self.assertEqual(
            clean_partner_comment_segments(
                "Steve Scott Robson, partnering Richard Rogers in men's doubles",
                self_names=("Steve Scott-Robson",),
            ),
            ["Richard Rogers"],
        )
        self.assertEqual(
            clean_partner_comment_segments(
                "Rachel Lewis (unless one of the many others she asked before me suddenly become available!)"
            ),
            ["Rachel Lewis"],
        )
        self.assertEqual(
            clean_partner_comment_segments("I will play with Ursule T, thanks!"),
            ["Ursule T"],
        )
        self.assertEqual(
            clean_partner_comment_segments("Ladies doubles partner - Issy Malinder"),
            ["Issy Malinder"],
        )
        self.assertEqual(
            clean_partner_comment_segments("Philip Barnes\nSharon Webber"),
            ["Philip Barnes", "Sharon Webber"],
        )

    def test_ambiguous_single_token_and_multi_claimant_guards(self):
        rows = [
            {"row_index": 1, "raw_name": "Paul Alpha", "comment": "Paul"},
            {"row_index": 2, "raw_name": "Paul Beta", "comment": ""},
            {"row_index": 3, "raw_name": "Paul Gamma", "comment": ""},
            {"row_index": 4, "raw_name": "Claire One", "comment": "Dan Target"},
            {"row_index": 5, "raw_name": "Alice Two", "comment": "Dan Target"},
            {"row_index": 6, "raw_name": "Dan Target", "comment": ""},
        ]
        res = match_doubles_partners_from_comments(
            event_key="mixed_doubles",
            event_label="Mixed Doubles",
            rows=rows,
        )
        # Neither ambiguous Paul nor multi-claimed Dan Target should be auto-paired
        self.assertEqual(res["suggested_pairs"], [])
        status_by_idx = {u["row_index"]: u["status"] for u in res["unpaired"]}
        self.assertEqual(status_by_idx[1], "ambiguous")
        self.assertEqual(status_by_idx[4], "ambiguous")
        self.assertEqual(status_by_idx[5], "ambiguous")
        self.assertEqual(status_by_idx[6], "ambiguous")


class ClubSolutionsSummerCsvPartnerTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_brookside_rulesets")
        cls.ruleset = HandicapRuleSet.objects.get(year=2026)

        cls.champ_group, _ = Group.objects.get_or_create(
            name=CHAMPIONSHIP_ORGANISER_GROUP
        )
        cls.brookside_group, _ = Group.objects.get_or_create(
            name=BROOKSIDE_ORGANISER_GROUP
        )

        cls.champ_org = User.objects.create_user(
            username="summer_org",
            email="summer.org@example.com",
            password="Password123!",
        )
        cls.champ_org.groups.add(cls.champ_group)

        cls.brookside_org = User.objects.create_user(
            username="brook_org",
            email="brook.org@example.com",
            password="Password123!",
        )
        cls.brookside_org.groups.add(cls.brookside_group)

        cls.championships = Competition.objects.create(
            name="Club Championships",
            slug="championships",
            competition_type=Competition.CompetitionType.CHAMPIONSHIP,
        )
        cls.brookside = Competition.objects.create(
            name="Brookside",
            slug="brookside",
            competition_type=Competition.CompetitionType.HANDICAP,
        )

        cls.champs_2026 = CompetitionEdition.objects.create(
            competition=cls.championships,
            year=2026,
            slug="2026",
            name="Club Championships 2026",
            status=CompetitionEdition.Status.UPCOMING,
            is_public=False,
        )
        cls.brookside_2026 = CompetitionEdition.objects.create(
            competition=cls.brookside,
            year=2026,
            slug="2026",
            name="Brookside 2026",
            status=CompetitionEdition.Status.UPCOMING,
            is_public=False,
            handicap_ruleset=cls.ruleset,
        )

    def _pair_names_set(self, pairing_block: dict, *, only_accepted: bool = False) -> set[frozenset[str]]:
        return {
            frozenset({p["name_a"], p["name_b"]})
            for p in pairing_block["suggested_pairs"]
            if (not only_accepted or p["default_accepted"])
        }

    def test_realistic_clubsolutions_csv_matches_partners_and_commits_cleanly(self):
        prev_resp = self.client.post(
            "/v1/competitions/organiser/competitions/championships/2026/entries/csv-preview/",
            data=json.dumps(
                {
                    "event_key": "auto",
                    "csv_text": REALISTIC_SUMMER_TOURNAMENT_CSV,
                }
            ),
            content_type="application/json",
            **_auth_headers(self.champ_org),
        )
        self.assertEqual(prev_resp.status_code, 200)
        pv = prev_resp.json()

        self.assertEqual(pv["detected_mapping"]["member_id_col"], "Member ID")
        self.assertEqual(pv["detected_mapping"]["notes_col"], "Comment")
        # Trailing "0.00**" footer line must not count as a row
        self.assertEqual(
            pv["events_detected"],
            {
                "mens_doubles": 29,
                "mens_singles": 2,
                "mixed_doubles": 41,
                "womens_doubles": 26,
                "womens_singles": 1,
            },
        )

        by_ev = {d["event_key"]: d for d in pv["doubles_pairings"]}
        self.assertEqual(set(by_ev.keys()), {"mens_doubles", "womens_doubles", "mixed_doubles"})

        # --- Men's Doubles ---
        md = by_ev["mens_doubles"]
        md_accepted = self._pair_names_set(md, only_accepted=True)
        expected_md_accepted = {
            frozenset({"Alex Brown", "Christian Brown"}),
            frozenset({"Antos Tytko", "Caleb Rowlands"}),
            frozenset({"Ben Graves", "Kevin Balon"}),
            frozenset({"Benjy Barron", "Luca Ridard"}),
            frozenset({"Dylan Basdeo", "Paul Guénault"}),
            frozenset({"Jonathan Zahedieh", "Rob Morton"}),
            frozenset({"Martin Wray", "Philip Neville Barnes"}),
            frozenset({"Michael Robinson", "Peter Mattravers"}),
            frozenset({"Oleg Khomenko", "Savva Khomenko"}),
            frozenset({"Richard Rogers", "Steve Scott-Robson"}),
            frozenset({"Robin Watts", "Sasha Calderwood"}),
            frozenset({"Daniel Sanderson", "Antonio Agresta"}),
            frozenset({"Sam Rot", "Bartu Akcaba"}),
        }
        self.assertEqual(md_accepted, expected_md_accepted)

        # Paul Coldwell ("Chris Howe") vs Christopher Howe ("Jane Sumner") flagged as soft conflict
        md_conflicts = [p for p in md["suggested_pairs"] if p["confidence"] == "conflict"]
        self.assertEqual(len(md_conflicts), 1)
        self.assertEqual(
            frozenset({md_conflicts[0]["name_a"], md_conflicts[0]["name_b"]}),
            frozenset({"Paul Coldwell", "Christopher Howe"}),
        )
        self.assertFalse(md_conflicts[0]["default_accepted"])
        self.assertIn("Men's Doubles", md_conflicts[0]["reason"])
        self.assertIn("Mixed Doubles", md_conflicts[0]["reason"])
        self.assertIn("Jane Sumner", md_conflicts[0]["reason"])
        self.assertEqual([u["name"] for u in md["unpaired"]], ["Richard Tusting"])
        self.assertEqual(md["unpaired"][0]["status"], "no_comment")
        self.assertIn("Men's Doubles", md["unpaired"][0]["reason"])

        # --- Mixed Doubles ---
        mx = by_ev["mixed_doubles"]
        mx_accepted = self._pair_names_set(mx, only_accepted=True)
        expected_mx_accepted = {
            frozenset({"Andy Blustin", "Leanne Hoffman"}),
            frozenset({"Anjali Turner", "Jeffrey Shiu"}),
            frozenset({"Antos Tytko", "Hannah Bernsau"}),
            frozenset({"Ben Graves", "Ursule Taujanskaite"}),
            frozenset({"Daniel Sanderson", "Jessica Geary"}),
            frozenset({"Ismilda Mallinder", "James Mallinder"}),
            frozenset({"Martin Wray", "Sharon Webber"}),
            frozenset({"Michela Antonelli", "Pavel Markiewicz"}),
            frozenset({"Rachel Lewis", "Richard Rogers"}),
            frozenset({"Shamama", "Shivam mitra"}),
            frozenset({"Kevin Balon", "Sarah Burke"}),
            frozenset({"Antonio Agresta", "Caterina Pallini"}),
            frozenset({"Jane Sumner", "Christopher Howe"}),
            frozenset({"Roy Maybury", "Kirsty Elizabeth Himpfen-Jones"}),
            frozenset({"Paul Coldwell", "Sue Ellam"}),
        }
        self.assertEqual(mx_accepted, expected_mx_accepted)
        mx_unpaired_by_name = {u["name"]: u for u in mx["unpaired"]}
        mx_unpaired_status = {k: v["status"] for k, v in mx_unpaired_by_name.items()}
        self.assertEqual(mx_unpaired_status["Adam Pozner"], "seeking_partner")
        self.assertEqual(mx_unpaired_status["vince pope"], "seeking_partner")
        self.assertIn("Mixed Doubles", mx_unpaired_by_name["Adam Pozner"]["reason"])
        self.assertIn("Mixed Doubles", mx_unpaired_by_name["vince pope"]["reason"])
        self.assertEqual(mx_unpaired_status["Charlotte arnopp"], "partner_already_paired")
        self.assertIn("Women's Doubles", mx_unpaired_by_name["Charlotte arnopp"]["reason"])
        self.assertIn("Kevin Balon", mx_unpaired_by_name["Charlotte arnopp"]["reason"])
        self.assertEqual(mx_unpaired_status["Kate Stevens"], "partner_not_entered")
        self.assertEqual(mx_unpaired_status["Elise Landor"], "partner_in_other_event")
        self.assertIn("Women's Doubles", mx_unpaired_by_name["Elise Landor"]["reason"])
        self.assertIn("Caroline Jane Coffin", mx_unpaired_by_name["Elise Landor"]["reason"])
        self.assertEqual(mx_unpaired_status["akis patsalides"], "no_comment")

        # --- Women's Doubles ---
        wd = by_ev["womens_doubles"]
        wd_accepted = self._pair_names_set(wd, only_accepted=True)
        expected_wd_accepted = {
            frozenset({"Anjali Turner", "Sophie Clarke"}),
            frozenset({"Caterina Pallini", "Michela Antonelli"}),
            frozenset({"Ismilda Mallinder", "Natalie Crabtree"}),
            frozenset({"Jessica Geary", "Lucy Dean"}),
            frozenset({"Jill Russell", "Sharon Webber"}),
            frozenset({"Kay Taylor", "Sue Barrowcliffe"}),
            frozenset({"Charlotte arnopp", "Sarah Burke"}),
            frozenset({"Elise Landor", "Caroline Jane Coffin"}),
            frozenset({"Jane Sumner", "Patsy Nightingale"}),
            frozenset({"Liu Li", "Sara Zadeh"}),
            frozenset({"Madeleine Maine", "Susan Paterson"}),
            frozenset({"Pippa Hammond", "Diana Muggleston"}),
            frozenset({"Rachel Lewis", "Sheila Kavanagh"}),
        }
        self.assertEqual(wd_accepted, expected_wd_accepted)
        self.assertEqual(wd["unpaired"], [])

        # --- Commit accepted pairs + remaining solos ---
        row_by_idx = {r["row_index"]: r for r in pv["rows"]}
        consumed: set[int] = set()
        commit_rows: list[dict] = []

        for ev_p in pv["doubles_pairings"]:
            for sp in ev_p["suggested_pairs"]:
                if not sp["default_accepted"]:
                    continue
                ra = row_by_idx[sp["row_index_a"]]
                rb = row_by_idx[sp["row_index_b"]]
                consumed.add(ra["row_index"])
                consumed.add(rb["row_index"])
                commit_rows.append(
                    {
                        "event_key": ev_p["event_key"],
                        "members": [
                            {
                                "competitor_id": None,
                                "ladder_player_id": None,
                                "raw_name": ra["members"][0]["raw_name"],
                                "gender": "",
                            },
                            {
                                "competitor_id": None,
                                "ladder_player_id": None,
                                "raw_name": rb["members"][0]["raw_name"],
                                "gender": "",
                            },
                        ],
                        "parsed_team": None,
                        "grade": "",
                        "notes": "",
                        "skip": False,
                    }
                )

        for r in pv["rows"]:
            if r["row_index"] in consumed:
                continue
            commit_rows.append(
                {
                    "event_key": r["event_key"],
                    "members": [
                        {
                            "competitor_id": None,
                            "ladder_player_id": None,
                            "raw_name": m["raw_name"],
                            "gender": "",
                        }
                        for m in r["members"]
                    ],
                    "parsed_team": None,
                    "grade": "",
                    "notes": r["notes"],
                    "skip": False,
                }
            )

        commit_resp = self.client.post(
            "/v1/competitions/organiser/competitions/championships/2026/entries/csv-commit/",
            data=json.dumps(
                {
                    "event_key": "auto",
                    "rows": commit_rows,
                    "create_draw_if_missing": True,
                    "auto_assign_ratings": False,
                }
            ),
            content_type="application/json",
            **_auth_headers(self.champ_org),
        )
        self.assertEqual(commit_resp.status_code, 200)
        c_res = commit_resp.json()
        self.assertEqual(c_res["ratings_created"], 0)
        self.assertEqual(
            EditionRating.objects.filter(edition=self.champs_2026).count(), 0
        )

        wd_draw = Draw.objects.get(edition=self.champs_2026, slug="womens-doubles")
        self.assertEqual(wd_draw.entrants.count(), 13)
        for ent in wd_draw.entrants.all():
            self.assertEqual(ent.members.count(), 2)
            self.assertEqual(ent.effective_grade, "")

        md_draw = Draw.objects.get(edition=self.champs_2026, slug="mens-doubles")
        self.assertEqual(md_draw.entrants.filter(is_bye=False).count(), 16)
        self.assertEqual(
            sum(1 for e in md_draw.entrants.all() if e.members.count() == 2), 13
        )
        self.assertEqual(
            sum(1 for e in md_draw.entrants.all() if e.members.count() == 1), 3
        )

        # Re-previewing after solo entrants remain should allow pairing Paul Coldwell + Richard Tusting cleanly
        re_pv = preview_csv_entries(
            edition=self.champs_2026,
            event_key="auto",
            csv_text=REALISTIC_SUMMER_TOURNAMENT_CSV,
        )
        re_md = next(d for d in re_pv["doubles_pairings"] if d["event_key"] == "mens_doubles")
        # 13 pairs are already paired in draw so excluded; the 3 un-paired solos remain available!
        self.assertEqual(
            frozenset({re_md["suggested_pairs"][0]["name_a"], re_md["suggested_pairs"][0]["name_b"]}),
            frozenset({"Paul Coldwell", "Christopher Howe"}),
        )
        self.assertIn("Mixed Doubles", re_md["suggested_pairs"][0]["reason"])
        self.assertEqual([u["name"] for u in re_md["unpaired"]], ["Richard Tusting"])

        # Brookside handicap preview must remain untouched (doubles_pairings == [])
        brook_pv = preview_csv_entries(
            edition=self.brookside_2026,
            event_key="auto",
            csv_text=REALISTIC_SUMMER_TOURNAMENT_CSV,
        )
        self.assertEqual(brook_pv["doubles_pairings"], [])
