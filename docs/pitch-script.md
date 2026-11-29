# GNSS Integrity Watch — 3-minute pitch script

Team 4 · CASSINI Hackathon Finland, Challenge #1 · deck: `GNSS-Integrity-Watch-Team4-Pitch.pptx` (7 slides).
Same text as the deck's speaker notes. Target ~2:45 at a calm pace; the timer sounds at 3:00. All amounts in euros.

## 1. Hook — €1.8 billion (maritime) (~25 s)

One week without satellite navigation would cost British ports and shipping alone about one point eight billion euros. In the Baltic, more than two thousand ships are at sea at any moment, and in 2025 a seven-thousand-container ship ran aground in the Red Sea after suspected GPS interference. Today the answer is hardware, bought ship by ship: up to five and a half billion euros every year. We protect a whole sea in software.

## 2. Problem — the threat is daily (~20 s)

And it happens daily. On one October day, aircraft reported interference in 203 areas over the Baltic — 143 beyond the reach of any ground station. Jamming drowns the signal, spoofing fakes it, timing attacks pull the clock. And a ship can only check itself against the very signals under attack.

## 3. Solution — Prevent · Detect · Solve (~24 s)

We prevent, detect and solve. Prevent: stations locate and fingerprint the source, so ships are warned before they arrive. Detect: within 30 seconds we label jamming, spoofing or a timing attack. Solve: ships cross-check GPS against Galileo and fall back to their own sensors. It runs on Galileo, EUREF stations and open aircraft data — almost no new hardware.

## 4. Four tiers, one platform (~15 s)

Four tiers. Coastal stations prove and locate the attack. A GPS-versus-Galileo check works on any ship, with no known position. On-board sensors keep it navigating once warned. And aircraft data shows us what happens far offshore.

## 5. Proof — measured on real data, cheaper than hardware (~25 s)

And it is measured on real station data: 1.6 metres accuracy, spoofs caught from 20 metres within 30 seconds, timing attacks from 30 nanoseconds, zero false alarms. Compared with hardware on every hull, we protect a whole fleet, locate the attacker, and deploy in days, with no new hardware.

## 6. Demo + business — built in 48 hours, and where it goes next (~35 s)

This is what we built in the last 48 hours, running live on the web. On the left, without our platform: the cargo ship is spoofed, its crew still sees it on course, and it runs aground. On the right, with it: the emitter is located and the ship steers around it. And as the map zooms out, that is our business path: we start with cargo ships in the Baltic, grow to every vessel in Europe, then worldwide, on land and in the air: cars, rail, aviation and drones. Each new field is data and configuration, not new hardware.

## 7. Team (~18 s)

We are Luan, architecture and development; Dat, development; Viet, business analysis; and Haider, research and threat intelligence. Next: Galileo OSNMA live, seconds-level streaming, and a Baltic pilot. GNSS Integrity Watch — so Europe can keep trusting the signals it navigates by. Thank you.

---

Total: 412 words ≈ 170 s at 145 words/min, 154 s at 160 words/min.

Slide 1 sources: UK government GNSS study 2023 (London Economics) as cited in MCA MGN 719 — 7-day outage £1.5 bn ≈ €1.8 bn at ≈1.20 EUR per GBP (ports ≈ €1.57 bn, shipping ≈ €220 m, fishing ≈ €10 m); HELCOM (2,000+ ships in the Baltic at any moment); MSC Antonia grounding, May 2025 — GPS interference per Windward and Pole Star, not confirmed by MSC (say "suspected"); anti-jamming market $4–6 bn (2025 estimates) ≈ €3.6–5.4 bn at ≈1.10 USD per EUR.

Slide 6 plays the looping demo GIF (live map: elnaul99.github.io/gnss-integrity-watch) — it only animates in slideshow mode (F5).
