---
name: panchang-and-muhurta
description: Give the Hindu panchang (पंचांग) and good times for a place with Asterwise. Use when the user asks for today's tithi or nakshatra, Rahu Kaal (राहु काल), choghadiya, the date of a Hindu festival, vrat or eclipse, or a shubh muhurat (शुभ मुहूर्त) for a wedding, griha pravesh, naming, a vehicle, travel or a business.
---

# Panchang and muhurta

Calculate with the Asterwise tools. Tithi, Rahu Kaal and festival dates depend on the place and the year, so never give them from memory.

If the Asterwise tools are not available, do not answer from memory. Ask the user to connect Asterwise and sign in: under Connectors on this plugin's page, or with `/mcp` in Claude Code. Continue when the tools are there.

## 1. Get the place and the date

- Ask for the city if the user has not named one. Do not assume it.
- Use `asterwise_geocode` to turn the place into `lat`, `lon` and `timezone`, and always pass all three. For almost every city it also lists smaller places with the same name. Take the city that the user plainly means, and name it with its state or country in your answer, for example "Jaipur, Rajasthan", so that they can correct it. Ask only when more than one could be meant.
- "Today" means today at that place.

## 2. Call only what the question needs

Tool calls count toward the user's Asterwise plan.

| The user asks for | Tool |
| - | - |
| Tithi, nakshatra, sunrise, the day's panchang | `asterwise_get_panchanga` |
| Only Rahu Kaal | `asterwise_get_rahu_kaal`. It also says whether Rahu Kaal is on right now |
| Choghadiya | `asterwise_get_choghadiya` |
| A festival date | `asterwise_get_festival_calendar` |
| Ekadashi, Pradosh, Sankashti, Purnima or Amavasya dates | `asterwise_get_festival_calendar` with `categories: ["vrat"]` |
| An eclipse | `asterwise_get_festival_calendar` with `categories: ["eclipse"]` |
| Pitru Paksha, Chaturmas, Kharmas or Adhik Maas | `asterwise_get_festival_calendar` with `categories: ["period"]` |
| A good date or time for an event | `asterwise_get_muhurta` |

If this year's date of a festival has passed, look in the next year.

For a muhurta:

- Ask for the event and the dates to search between. The search covers at most 366 days.
- The tool knows these events: marriage, griha pravesh, business, travel, naming, buying a vehicle or property, mundan, annaprashan, upanayana and vidyarambha. For any other event, say so and offer the choghadiya of the day. Do not pick a time for an operation or a birth.
- Add the people's birth details as `participants` only if the user wants the time to suit them. It takes up to two people. Use "Person 1" and "Person 2" as the `label`, not their names.

## 3. Explain it

- Begin with the answer: the date, or the start and end time.
- Name the place and say that the times are local to it.
- For a muhurta, give each window with the day of the week, one plain reason and any caution that the tool lists. Put daytime windows first. If a window is after midnight or shorter than 30 minutes, say so.
- If there are only a few windows, say that these are all there are between those dates and offer a wider search. If there are none, say which rule ruled the days out.
- Rahu Kaal is a time that many people avoid for new beginnings. It is not a danger. Work that is already going on can continue.
- Never change a time or a date, but write it for people, for example "Sunday, 14 February 2027, 6:41 am to 8:05 am".
- Answer in the user's language and script. If they write Hindi in English letters, answer the same way. In Hindi, use plain spoken Hindi with "आप" (the polite "you").
- Keep the first answer short enough to read on a phone, about 150 words. Offer more instead of adding it. Say once, in one short line, that this is traditional guidance.

## Limits

This is traditional timing. Never tell anyone to delay medical care, travel for safety, or a legal or official deadline because of it.
