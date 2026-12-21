# Brookside Organiser Handover Guide

This guide walks through running the **Brookside Handicap Tournament** using the website’s **Organiser** workspace—from setting up a new year and importing sign-ups to rating players, generating draws, running the Plate, and entering results.

---

## 1. Signing In & Finding the Workspace

1. Sign in with your normal club account on the website.
2. Any volunteer who has been added to the **`brookside_organiser`** group (or is an admin) sees the **Organiser** button in the top navigation bar.
3. Click **Organiser** to open the Brookside workspace. Regular players cannot see this page or any **Draft** years.

**Top toolbar at a glance:**
- **Brookside YYYY ▾** — switch between years (e.g. draft `2027` vs past years).
- **Draft / Public** pill — click to toggle whether players can see that year on the live website. Keep a new year on **Draft** until you have finished setting handicaps and draws.
- **Ratings | Import | Draw | Matches | Finals | Calc** — the six main tabs of your workflow.
- **⚙ Edition** — open tournament dates, status, notes, and create a new year.
- **Live →** — preview the public tournament page as a player sees it.

---

## 2. Setting Up a New Year (`⚙ Edition`)

1. Click **⚙ Edition** on the right side of the top bar, then click **+ Create New Draft Edition**.
2. Enter the **Edition Year** (for example `2027`), pick the latest handicap ruleset, and optionally fill in **Tournament Dates**:
   - **From**: first day of the tournament.
   - **To (Finals Day)**: closing day of the tournament (Finals Day). Whenever you generate a bracket later, the **Final** round automatically fills in this **To (Finals Day)** date.
3. Keep visibility as **Draft** while you import entries and work through the handicap sheet. You can update **From**, **To (Finals Day)**, **Status**, or **Edition Notes** at any time from **⚙ Edition**.

---

## 3. Importing Sign-Ups (`Import`)

When sign-ups close on ClubSolution:

1. Download the entries spreadsheet/CSV from ClubSolution. You can upload a single combined file containing all five events (`Men's Singles`, `Women's Singles`, `Men's Doubles`, `Women's Doubles`, `Mixed Doubles`) or upload one event at a time.
2. Open the **Import** tab, paste or choose the CSV file, and click **Preview & Match Identities**.
3. The preview table groups repeat entrants into **one row per person**, showing:
   - **Events** — clickable chips for each event they entered (click a chip to skip a single event for that person if needed).
   - **M/W** — set or check their gender (`M` or `W`) so **Mixed Doubles** knows who is in the Men’s pool vs the Women’s pool.
   - **Auto** — the system’s suggested grade from prior Brookside history and ladder position.
   - **Match** — players who already played Brookside or are on the Singles Ladder match automatically. For new players, either click a suggested candidate match, use **Search** to link them to an existing profile, or leave **+ New** selected to create them cleanly.
4. Click **Commit** to add everyone into the selected edition and create any missing draws automatically.
5. **Late entries & dropouts:** Use the quick **+ Add Entry** bar at the bottom of **Import** (or click **+ Import / Add** on **Ratings**) to add latecomers, or remove/withdraw someone cleanly from a draw before or during play.

---

## 4. Setting Handicaps (`Ratings` — `Men`, `Women`, `Mixed`)

The **Ratings** tab works like three side-by-side spreadsheets—**Men**, **Women**, and **Mixed**—with **auto-saving**:

- Change any **M/W**, **Team** (`T1`–`T6` or `Soc`), or **Final** grade dropdown (`A*` through `M`), and it saves immediately and updates every Singles and Doubles draw that player is in.
- Type into **Note / Override Reason** and press **Enter** (or click away) to save coach word-of-mouth notes or explain why you moved someone from the recommended grade.
- **Hover tooltips:**
  - Hover **Ladder** to see their latest Singles Ladder division, recent match count, win rate, and division change since last year.
  - Hover **Prior** to see their last Brookside grade and any recent Brookside or Club Championships titles/finals/semi-finals (`★`).
  - Hover **Rec** to read how the suggested rating was worked out (ladder + team baseline, finish nudges, or live-vs-prior discrepancy warnings).
- **Quick ways to fill ratings:**
  - Click any **Rec** badge to copy that recommendation straight into **Final**.
  - Click **Fill TBC from Rec** at the top right of a sheet to fill all remaining blank/`TBC` rows on that sheet in one click (you can still adjust any row manually afterwards).
- **Filters:** Use the search box or **`TBC`**, **`New/Low`**, and **`Team ?`** pills to focus on newcomers, missing ladies’ club teams (which strongly drive Women’s ratings), or blank grades.
- **Doubles teams (`Men's Doubles`, `Women's Doubles`):** You do not rate same-sex doubles pairs separately—their combined pair grade is automatically looked up from **Table 3** using the two players’ individual **Final** grades.
- **Mixed Doubles (`Mixed` tab):** Once you pair Mixed partners (step 5 below), the **Mixed** sheet lists every pair with a suggested rating (`0.65 × Man + 0.35 × Woman + 0.75`, plus a warning flag when the woman is grade `A` or `A*`). Set or tweak the pair’s **Final** grade directly there.

---

## 5. Pairing Doubles, Generating Brackets & Round Deadlines (`Draw`)

Open the **Draw** tab and pick an event pill along the top (e.g. `Mixed Doubles`, `Men's Singles`):

1. **Random Partner Draws (Doubles & Mixed):**
   - For doubles events, all imported players start in the **Unpaired Players** pool.
   - Make sure Mixed players have **M/W** set (any missing ones appear at the top so you can tag them with one click).
   - Click **Random Partner Draw** to draw random partners (respecting Men + Women for Mixed). To pair two specific people manually, tap two players in the pool and click **Pair Selected (2) Together** (or use **Unpair** in the Paired Teams table before matches are generated).
   - For **Mixed Doubles**, click **Review & Set Mixed Ratings →** after pairing so you can confirm each pair’s Mixed grade on the **Ratings → Mixed** tab before generating the bracket.
2. **Generate Knockout Bracket:**
   - Once ratings and pairings are ready, check the draw size / BYEs summary and click **Generate Knockout Bracket**.
   - BYEs are spread cleanly across the halves of the bracket and auto-advanced into Round 2.
   - As long as no match results have been entered yet, you can click **Regenerate Unplayed Bracket** if you want a fresh draw; once any result is recorded, the bracket locks automatically so results cannot be lost.
3. **Round Play-By Dates (`Round Play-By Dates`):**
   - Right inside the Knockout Bracket card, set a **Play By** date for each round (`Round 1`, `Round 2`, `Quarter-Finals`, `Semi-Finals`, `Final`).
   - Click **Apply to all Main** (or **Apply to all Plate** when viewing a Plate draw) beside any round row to copy that play-by date to the matching round name across every Main (or Plate) draw in the tournament.
   - Regenerating an unplayed bracket keeps your round play-by dates intact.

---

## 6. Going Public & Entering Results (`Matches`)

1. Once draws look good, click the **Draft** pill in the top bar to switch the tournament to **Public**. Players can now view brackets, handicaps, and round play-by dates (only signed-in club members see full surnames; public visitors see `FirstName S.`).
2. Use the **Matches** tab as a single results sheet across all draws:
   - Filter by **Pending**, **No Winner**, **No Score**, or **Browse Draw** (to inspect or fix an already-finished match).
   - Select **Winner**, **Outcome** (`Completed`, `Walkover`, `Retired`, `Default`), type the **Score** (e.g. `6-4 6-3`), and optionally add a **Played** date (`YYYY-MM-DD`).
   - Changes auto-save as you select or leave a field, and winners automatically advance into the next round (or crown the draw Winner & Runner-Up on the Final).

---

## 7. Running the Plate Draw (`Draw` → Plate Draw)

Players who lose their **first actual match** in a Main draw automatically qualify for that event’s **Plate Draw** (`Round 1` losers, plus any `Round 1 BYE` player who loses their first match in `Round 2`).

1. Open the Main draw in the **Draw** tab once Round 1 is mostly played (or even while a few first-round or R1-BYE second-round matches are still pending).
2. Scroll to the **Plate Draw** card below the bracket:
   - **Confirmed** rows show players already knocked out in their first match (any Round 1 **walkovers** are tagged `WO` so you can check whether they dropped out injured or want to play Plate).
   - Untick the **In** checkbox for anyone who opted out or withdrew injured.
   - **Pending unplayed Main matches** appear automatically as conditional slots:
     - **`Player X or Player Y`** — for an unplayed Main Round 1 match (or an unplayed Round 2 match where both sides had Round 1 BYEs).
     - **`Player X (if loses R2 / QF / SF)`** — when `Player X` had a Round 1 BYE and their Round 2 opponent has already played Round 1.
3. Click **Generate Plate Draw**:
   - **Round 1 placement:** Confirmed losers take any Plate Round 1 BYEs first, keeping conditional slots (`X or Y` and `X (if loses ...)`) in active **Round 1** matches of the Plate.
   - If too many Main matches are still unplayed (more conditional slots than Plate Round 1 spots), an amber warning lets you know before you generate.
4. **Automatic live updates as Main results come in:**
   - When an unplayed Main match finishes in **Matches**, its Plate slot automatically fills with the loser, updates their grade and match handicap, and unlocks the Plate match for result entry.
   - If a **`Player X (if loses R2)`** entrant **wins** their Round 2 Main match, their Plate Round 1 slot automatically turns into a **BYE** and advances their Plate Round 1 opponent into Plate Round 2.
   - If you accidentally picked the wrong Main winner and clear/change it before the Plate match is played, the Plate slot updates cleanly (once a Plate match has an entered result, Main changes will never overwrite it).
5. Use **Round Play-By Dates** (`Apply to all Plate`) on the Plate draw to set Plate round deadlines.

---

## 8. Finals Day Order of Play & Sharing (`Finals`)

Once Main and/or Plate brackets exist, open the **Finals** tab to schedule Finals Day matches and share them safely with members:

1. **Assign slots:** Set an **Order** (`↑`/`↓` or number), **Start Time**, **Court** (e.g. `Main 1`, `Brookside 1`, `School 1`), and optional **Note** (e.g. `Followed by`, `Umpired`) for each Final across Main & Plate draws, plus an optional **Finals Day Public Banner Note** (e.g. bar times or trophy presentation).
2. Click **Auto-order by Time & Court** to quickly number scheduled slots, then **Save Order of Play**. Unscheduled brackets still regenerate cleanly without losing your Finals Day slot assignments.
3. **Share & Embed Studio** (always privacy-safe — surnames are never exposed; toggle **First + Initial** vs **First Name Only**):
   - **Live Email HTML (Recommended):** Embeds a live, no-cache PNG graphic that updates automatically in members' emails whenever courts, times, or scores change.
   - **WhatsApp:** Copies a formatted schedule message with a live preview link (and lets you download the PNG to attach directly in chat).
   - **Static Email HTML & Text:** Inline-styled HTML table fallback (zero external images) and clean plain text.
   - **Website Embed (`<iframe>`):** Frameless live HTML schedule ready to paste into club websites.
   - Note: Publish the edition (**Public**) before sharing so external email clients, WhatsApp, and websites can fetch the live schedule.

---

## 9. Handicap Point Checker (`Calc`)

Open the **Calc** tab anytime to look up starting handicaps between any two players or doubles pairs using **Table 1** (Men & Mixed) and **Table 2** (Women), showing exact server/receiver starting scores (`0`, `15`, `-15`, etc.) based on their current **Final** grades.
