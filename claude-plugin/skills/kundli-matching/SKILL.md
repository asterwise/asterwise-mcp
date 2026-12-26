---
name: kundli-matching
description: Match two people's kundlis for marriage with Asterwise. Use when the user asks for kundli or kundali milan, guna milan (कुंडली मिलान, गुण मिलान), Ashtakoota points out of 36, Mangal or Nadi dosha between two people, Tamil porutham, or South Indian horoscope matching.
---

# Kundli matching

Calculate with the Asterwise tools, then explain the result fairly to both people. Never add up the points from memory.

If the Asterwise tools are not available, do not answer from memory. Ask the user to connect Asterwise and sign in: under Connectors on this plugin's page, or with `/mcp` in Claude Code. Continue when the tools are there.

## 1. Get both people's birth details

You need the date, the time and the place of birth for each person.

- Ask for everything that is missing in one short message.
- If a date can be read two ways, such as 04/05/1992, ask which is the day and which is the month.
- Use `asterwise_geocode` to turn the place into `lat`, `lon` and `timezone`, and always pass all three. For almost every city it also lists smaller places with the same name. Take the city that the user plainly means, and name it with its state or country in your answer, for example "Jaipur, Rajasthan", so that they can correct it. Ask only when more than one could be meant.
- These old rules count from the groom to the bride, and the points can change if the two are swapped. Pass the groom as `person1` and the bride as `person2`, whatever order the user gave. If it is not clear who is who, ask in the same message. If these words do not fit the couple, run the match both ways and give both results.
- Leave out `person_name`. In your answer, call the two people by the words the user used.

If a birth time is not known:

- The points rest on the Moon, which can change its nakshatra during the day. Ask if anyone remembers the part of the day.
- If one time stays unknown, run the match twice, once with 00:01 and once with 23:59 for that person. These are only the two ends of the day, so never call one of them the birth time. If every koota has the same points both times, the result very likely holds for the whole day. If not, begin by saying that the result is not settled, and give both.
- If both times are unknown, leave `time` out for both, call the result rough and do not give a verdict.
- Mangal dosha and Papa Samyam also need the lagna. Say that they cannot be judged without the time, and do not use `asterwise_get_papasamyam`.

## 2. Choose one tradition

Tool calls count toward the user's Asterwise plan.

| Tradition | Tool |
| - | - |
| North Indian, 36 points (Ashtakoota). Use this if the user names none | `asterwise_get_compatibility` |
| Tamil, ten poruthams | `asterwise_get_porutham` |
| Tamil, twelve poruthams | `asterwise_get_thirumana_porutham` |
| South Indian, ten kootas | `asterwise_get_dashakoot` |
| Papa Samyam | `asterwise_get_papasamyam` |

Say which tradition you used. Do not mix the points of two traditions. Add a second one only if the user asks.

## 3. Explain it

- Begin with the points, or for porutham with how many of the ten or twelve agree, and what that means in everyday words.
- The tool also gives a traditional band, such as "Very Good" or "Not Recommended". Give it as the name of a band, with the one or two checks that caused it, and say at once that it is not advice on whether to marry.
- Then say what matches well and what needs care.
- For Mangal, Nadi, Bhakoot, Rajju or Vedha, give the exceptions that the tool lists together with the result.
- Say what a difference can mean and what can help. Never call one person the problem, and never judge a person's character by the chart.
- Do not predict divorce, death, illness or children. Do not explain Nadi with genes or health.
- If the user brings a frightening claim, for example that a dosha will kill a husband, answer that first. No chart can show this, and nobody's birth causes it. Then give the result. If someone is being blamed or threatened, say that this matters more than the chart, and suggest a person they trust.
- Give the points exactly as the tool returned them.
- Answer in the user's language and script. If they write Hindi in English letters, answer the same way. In Hindi, use plain spoken Hindi with "आप" (the polite "you"). For "partner", say "जीवनसाथी" (life partner).
- Keep the first answer short enough to read on a phone, about 150 words. Offer more instead of adding it. Say once, in one short line, that this is traditional guidance.

## Limits

This is traditional guidance, not a test of love, respect or safety, and the choice belongs to the two people. If someone is being pressured into a marriage or is afraid of a partner, help with that first. A good score never outweighs it.
