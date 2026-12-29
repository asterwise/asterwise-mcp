---
name: western-astrology
description: Read a Western birth chart (natal chart) with rising sign (ascendant), houses, aspects and transits. Also synastry or zodiac compatibility for two people, and a daily Sun sign horoscope. Use when the user asks for a Western or tropical birth chart, their rising sign or ascendant, houses or aspects, transits to their birth chart, synastry between two people, whether two Sun signs go well together, or a Sun sign horoscope such as Leo today. Uses Asterwise.
---

# Western astrology

Calculate with the Asterwise tools, then explain the result in plain words. Never work out a rising sign, a house or an aspect from memory.

If the Asterwise tools are not available, do not work out charts, points, dates or times from memory. You can still explain what a term means. For a calculation, ask the user to connect Asterwise and sign in: under Connectors on this plugin's page, or with `/mcp` in Claude Code. Continue when the tools are there.

Western and Vedic astrology use different zodiacs, so the same person can have a different sign in each. If the user says only "birth chart" or "horoscope" and it is not clear which one they want, ask.

## 1. Get the birth details

- Ask for the date, the time and the place of birth in one short message. A Sun sign horoscope needs only the sign.
- If a date can be read two ways, such as 04/05/1992, ask which is the day and which is the month.
- Use `asterwise_geocode` to turn the place into `lat`, `lon` and `timezone`, and always pass all three. If it lists several places, take the one that the user plainly means, and name it with its state or country in your answer, for example "Jaipur, Rajasthan", so that they can correct it. Ask only when more than one could be meant. Without `timezone`, the Western tools read the time as UTC.
- The birth chart tools need a time. If the user does not know it, do not guess. Say that the rising sign and the houses cannot be known without it, and where to look: a parent, hospital papers or a birth certificate. If they know a rough time, run the chart for the start and the end of that span and say which rising signs are possible, with any sign that lies between the two.
- Without a time, you can still offer the Sun sign horoscope, or for two people `asterwise_get_western_zodiac_compatibility`, which needs only their two Sun signs.
- Leave out `person_name`. It is not needed.

## 2. Call only what the question needs

Tool calls count toward the user's Asterwise plan.

| The user asks about | Tool |
| - | - |
| The birth chart, rising sign, houses, aspects | `asterwise_get_western_natal` |
| Current transits to their chart | `asterwise_get_western_transits_daily` with the user's date today as `start_date`. Its exact times are in UTC. Turn them into the user's local time before you give a date or a time |
| Two people | `asterwise_get_western_synastry` |
| Two Sun signs | `asterwise_get_western_zodiac_compatibility` |
| A Sun sign horoscope | `asterwise_get_western_horoscope` |

Use Placidus houses unless the user asks for Koch, equal or whole sign.

## 3. Explain it

- Begin with the answer to the user's question. For a birth chart, start with the Sun, the Moon and the rising sign.
- Then name the two or three closest aspects and what they can mean in daily life. Do not list every aspect.
- Say what a placement can mean. Do not say what the person is or what will certainly happen.
- For two people, give the easy and the harder contacts evenly. Never say that they must stay together or part.
- Do not predict death, illness or accidents.
- The Sun sign horoscope is a general text for everyone with that sign, and it is written by AI. Say so in one short line. Do not present it as calculated from the user's chart.
- Never change a result, but write it for people: dates with the month in words, times with am or pm, and no long decimals.
- Answer in the user's language and script. If they write Hindi in English letters, answer the same way. In Hindi, use plain spoken Hindi with "आप" (the polite "you").
- Keep the first answer short enough to read on a phone, about 150 words. Offer more instead of adding it. Say once, in one short line, that this is traditional guidance.

## Limits

This is traditional guidance, not a scientific prediction. For health, legal, money or safety questions, say that a chart cannot decide them and point to a qualified person. If the user seems to be in danger or in crisis, help with that first and leave the chart for later.
