# GNSS Integrity Watch — jury Q&A prep

3 minutes of Q&A. Answer in one or two sentences, don't repeat the pitch, and hand over to the right person.
**Say it** = the short answer out loud. **If pushed** = the backup detail.

Suggested owners: **Luan** technical/architecture · **Dat** demo/build · **Viet** business · **Haider** threat landscape and sources.

---

## 1. The four judges — most likely questions

### Fingrid (Mikko Jalonen) — grid and timing
**Q: Does this help a power grid, not just ships?**
Say it: Yes. Grids run on GNSS time. Our timing check catches a clock pulled by 30 nanoseconds while the position still looks perfect — a position check alone can't see that — so a substation can switch to its holdover clock before the time is corrupted.
If pushed: The receiver clock is compared with its previous hour; threshold ≈ 23 ns from a clean day. 100 ns caught in 90 s, 1 µs in 30 s, 0 false alarms on 422 clean epochs. Honest limit: tested with controlled injections, and the threshold comes from one clean day — needs more days before we quote it as final.

**Q: How fast would a grid operator get the warning?**
Say it: Minutes today from public files; seconds once we connect the real-time EUREF stream, which needs only a free account.

### National Land Survey / FGI (Zahidul Bhuiyan) — GNSS expert, runs Metsähovi
**Q: How do you compute positions, and how accurate is it?**
Say it: Single-point positioning on two frequencies, ionosphere removed, troposphere modelled, broadcast orbits. 1.6 m median against the official EUREF coordinates over a full day.
If pushed: We don't need PPP or RTK — the alarm level is 20 m, the clean noise tops out under 10 m. Unhealthy satellites are excluded and bad satellite geometry is reported as "insufficient", never as an attack.

**Q: Which reference frame and coordinates do you compare against?**
Say it: The official EPN daily solution in ITRF, plus each antenna's height. We found the RINEX header positions are ETRS89 — 0.7 to 0.95 m off — and that METG's antenna is on a 2 m mast, so we corrected both.
If pushed: Residual median dropped from 1.9 to 1.6 m (LAMA), and live METG from 3.4 to 1.2 m.

**Q: Why is MET300FIN not in your live sweep?**
Say it: It publishes Compact RINEX 3.1, which our decoder library can't read yet. We report it as unsupported instead of silently dropping it. The fix is the official Hatanaka tool.

**Q: Did your stations ever see a real attack?**
Say it: No — and that is a finding. On the six worst interference days, stations 30–60 km from the hotspots showed no change against a far-away control. The interference hits aircraft at altitude, not ground antennas. That's why we added the aircraft layer, and why station detection is proven with controlled attacks injected into real recordings.

**Q: How do you tell jamming from spoofing?**
Say it: Jamming drops the signal strength (C/N₀) on every satellite; spoofing moves the position while the signal stays healthy; a timing attack moves the clock while the position stays put.
If pushed: Jamming = C/N₀ at least 6 dB below that station's own baseline. A total outage is reported as "no data", not as jamming.

**Q: How do you locate the emitter to ±32 km?**
Say it: From how strongly each of seven real stations is affected. Honest: the 32 km comes from a simulated emitter placed on real station geometry. For real events we locate affected areas from aircraft reports — those are areas, not exact transmitters.

### Finnish Meteorological Institute (Anssi Vähämäki) — space weather
**Q: How do you tell space weather from jamming?**
Say it: The two-frequency combination removes most of the ionospheric delay. Space weather hits wide areas, mostly low satellites, and follows geomagnetic activity; jamming drops the signal on every satellite at once, only near the source.
If pushed: Next step: cross-check every alert against FMI's space-weather data. Not built yet — say it as a plan.

### City of Espoo (Heli Hidén) — business
**Q: Who is your first customer and who pays?**
Say it: Cargo shipping lines on Baltic routes, paying a subscription per fleet or per corridor. Next ferries, tankers, ports and coast guards; later aviation, rail, drones and grid timing.
If pushed: No price list yet — the first pilot sets it. Hardware stays optional, only for customers who need pin-point location.

**Q: Is the team continuing after the hackathon?**
Say it: Yes. Next: Galileo OSNMA live, real-time EUREF streaming, and a pilot with a Baltic shipping operator. The code is open on GitHub.

---

## 2. Challenges to what is on the slides

**Slide 1 — Where does €1.8 billion come from?**
UK government study 2023 (London Economics), as cited in the coastguard guidance MGN 719: a 7-day outage costs UK ports, shipping and fishing £1.5 bn, about €1.8 bn at ≈1.20 EUR per GBP (ports ≈ €1.57 bn, shipping ≈ €220 m, fishing ≈ €10 m). It is a UK figure, used as an indication of scale.

**Slide 1 — Was MSC Antonia really GPS?**
"Suspected." Windward and Pole Star attribute the May 2025 Red Sea grounding to GPS interference; MSC has not confirmed it.

**Slide 1 — Where does €3.6–5.4 bn a year come from?**
2025 market estimates for anti-jamming equipment, $4–6 bn a year (MarketsandMarkets and others), converted at ≈1.10 USD per EUR. Quote it as a range.

**Slide 2 — What are the 203 areas?**
Aircraft report their own navigation integrity (ADS-B). GPSJAM aggregates it into hexagons of about 1,770 km². On 14 Oct 2024, 203 Baltic hexes had interference; 143 were more than 100 km from all 15 of our stations.

**Slide 3/6 — "~€0 hardware" — really?**
The data is free (EUREF, IGS, aircraft reports) and the software runs on an ordinary server. Real costs are hosting and people. Hardware (RF sensors, direction finding) only where a customer needs pin-point location.

**Slide 6 — Why alarm only from 20 m if you're accurate to 1.6 m?**
Clean noise reaches about 10 m on bad epochs. We set the alarm at twice that to keep zero false alarms; warning from 15 m.

**Slide 6 — Zero false alarms on 8,640 epochs — is that enough?**
Three clean days at 30-second epochs, plus live sweeps of 7 stations. Honest: a longer evaluation is needed before an operational service.

**Slide 6 — Why 30 seconds?**
The daily files have one epoch every 30 s; we flag on the first epoch past the alarm. On the 1-second live files it can be faster.

**Slide 6 — Is the demo real?**
Real: stations, interference data, emitter location, coastline. Simulated: ship traffic and the attack sequence; the drift follows autopilot logic (the autopilot steers to the fake position, so the real ship drifts the other way).

**Slide 6 — "Built in 48 hours" — what existed before?**
⚠️ Agree the team answer before the pitch: say honestly what was prepared before the event (idea, data sources) and what was built during it (map, scenario, live monitoring…).

**Which EU space data do you use?** (relevance criterion)
Galileo signals (the GPS-vs-Galileo check; OSNMA next) and the EUREF reference network. Not Copernicus or EGNOS today — don't claim them.

---

## 3. Technical depth

**Q: What if the attacker spoofs GPS and Galileo together?**
Then the two agree — that's why we have layers: the reference stations (Tier 1) still see the position jump, the one-antenna test sees that every signal comes from one direction, and OSNMA will authenticate Galileo's navigation messages.

**Q: What is the one-antenna test?**
Real satellites get stronger as they rise; a single spoofer antenna makes every satellite look the same. Clean correlation 0.95; a controlled single-antenna spoof flagged 14 of 15 times, 0 false alarms in 705 epochs.

**Q: What does OSNMA do, and why isn't it built?**
It cryptographically signs Galileo's navigation message, so a forged message is rejected. It does not stop jamming or replayed signals. It's free and next on our list.

**Q: A ship has no known position — how does it detect anything?**
Two ways: it compares its GPS-only and Galileo-only fixes (no truth needed), and it receives our warnings from the stations and aircraft layer before it enters the zone.

**Q: How do warnings reach ships? Military ships won't transmit.**
Design: geofenced alerts through an API into existing fleet software. A military profile is receive-only — it never sends anything back.

**Q: Can an attacker spoof your reference stations?**
That is exactly what we detect — their position is known to the millimetre, so any pull shows up. If they're jammed into silence, it is reported as missing data, not as an attack.

**Q: What about the 98.7% jammer-type library?**
Synthetic signals only. Real use needs RF sensor nodes; an unseen jammer type is detected but may get the nearest known label.

**Q: What's the tech stack?**
Python (georinex, numpy, pandas, h3) with our own positioning solver; the map is deck.gl + MapLibre; 22 automated tests; open repo, map on GitHub Pages.

---

## 4. Tough or hostile

**Q: GPSJAM already shows this map — what's new?**
GPSJAM shows yesterday's aircraft reports. We add ground truth from reference stations, timing-attack detection, locating and labelling the attack, and warnings pushed to ships plus a check they can run themselves.

**Q: Windward and Pole Star already track this.**
They see it after the fact from ship AIS tracks. We work from the signals and reference stations, before a ship is misled — complementary, and they could even be partners.

**Q: Why would a shipping line pay if hardware exists?**
Hardware protects one hull and never says where the attacker is. We cover the whole fleet with no retrofit, and tell them when their hardware matters.

**Q: Who is liable if you miss an attack?**
We are decision support, not a navigation system — every alert carries a confidence level, and the bridge keeps its own procedures.

**Q: Can you use EUREF / IGS data commercially?**
The data is openly published; the licence terms for a commercial service still need checking — say so rather than guess.

---

## What we actually ran (if they ask "show me")
- Live sweep, 28 Nov 2026 14:31 UTC: 7 Baltic stations, data 2–17 min old, all clear, 54 s for the network (`python experiments/fix2_live.py`).
- Full session on real data: spoof flagged at 14:00:30 and labelled at 14:01, source located 32 km from the simulated emitter, 28 s run (`python run_session.py`).
- Live map: elnaul99.github.io/gnss-integrity-watch (Split and Compare buttons).
