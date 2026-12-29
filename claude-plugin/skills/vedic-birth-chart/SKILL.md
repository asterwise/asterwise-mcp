---
name: vedic-birth-chart
description: Read a Vedic birth chart (kundli, janam patri, कुंडली) with lagna, rashi, nakshatra and dasha. Also Sade Sati, manglik or other dosha, and a rashifal (Moon sign horoscope). Use for jyotish questions about one person, when the user asks for a kundli, kundali or janam patri, a birth chart without saying which kind, their lagna, rashi, nakshatra or current dasha, Sade Sati, whether they are manglik or have another dosha, yogas, or how the planets affect them now or in the coming year by Vedic astrology. Uses Asterwise.
---

# Vedic birth chart

Calculate with the Asterwise tools, then explain the result in plain words. Never work out a chart, a dasha date or a dosha from memory.

If the Asterwise tools are not available, do not work out charts, points, dates or times from memory. You can still explain what a term means. For a calculation, ask the user to connect Asterwise and sign in: under Connectors on this plugin's page, or with `/mcp` in Claude Code. Continue when the tools are there.

Vedic and Western astrology use different zodiacs. If the user says only "birth chart" or "horoscope" and it is not clear which one they want, ask.

## 1. Get the birth details

You need the date, the time and the place of birth. A rashifal needs only the Moon sign.

- Ask for everything that is missing in one short message. Do not ask again for what the user already gave.
- If a date can be read two ways, such as 04/05/1992, ask which is the day and which is the month.
- Use `asterwise_geocode` to turn the place into `lat`, `lon` and `timezone`, and always pass all three. If it lists several places, take the one that the user plainly means, and name it with its state or country in your answer, for example "Jaipur, Rajasthan", so that they can correct it. Ask only when more than one could be meant.
- Leave out `person_name`. It is not needed.

If the birth time is not known:

- Leave `time` out. Never pass 00:00 or a guess. The one exception is a question about Sade Sati, the Moon sign or the nakshatra. Run the tool twice, once with 00:01 and once with 23:59. These are only the two ends of the day, so never call one of them the birth time. If both give the same answer, it holds for the whole day. If not, begin with what is true in both, then give both, and any nakshatra that lies between the two.
- Say plainly that the lagna and the houses cannot be known, that the Moon sign and the nakshatra could differ because the Moon moves during the day, and that dasha dates can be wrong by years. If a dosha is marked as needing the birth time, say that it cannot be checked.
- `asterwise_get_gochar`, `asterwise_get_varshaphal` and `asterwise_get_remedies` do not work without a birth time. If the user asks for one of them, say so, and offer the birth chart or Sade Sati with the same caution.
- If the user knows only a rough time, use it. Say that the lagna changes about every two hours, and do not rest the answer on the lagna, the houses or exact dasha dates.

## 2. Call only what the question needs

Tool calls count toward the user's Asterwise plan.

| The user asks about | Tool |
| - | - |
| The whole kundli, lagna, rashi, nakshatra | `asterwise_get_natal_chart`. Leave `include_interpretation` out. The answer is then much shorter |
| The period they are in now | `asterwise_get_dasha` with today as `from_date` and a day three years ahead as `to_date`, so that you also see what comes next |
| Mangal dosha, Kaal Sarp or another dosha | `asterwise_get_doshas` |
| Yogas | `asterwise_get_yogas` |
| How the planets affect them now | `asterwise_get_gochar` with the user's date today as `target_date`. It shows one day. The Moon changes sign every two or three days, so for a week or a month rest the answer on the other planets |
| Sade Sati | `asterwise_check_sade_sati` |
| The coming year | `asterwise_get_varshaphal`. `year` is the year of the birthday that starts the period. If the user names a calendar year, use the period that covers most of it, and say when it starts |
| Traditional remedies | `asterwise_get_remedies` |
| A rashifal for a day, week, month or year | `asterwise_get_horoscope` |

For "make my kundli", get the birth chart, and the current dasha if the birth time is known. Give the lagna, the rashi, the nakshatra, the current dasha, and a small table of the nine planets with sign and house. If the lagna is in the first or last 2 degrees of its sign, say that a birth time a few minutes off could change the lagna and the houses. Offer the rest instead of calling everything.

## 3. Explain it

- Begin with the answer to the user's question. Then give the few facts from the chart that it rests on.
- Explain each term the first time, for example "lagna, the sign that was rising when you were born".
- Say what a placement can mean. Do not say what the person is or what will certainly happen.
- For a dosha, give the exceptions that the tool lists together with the result. A dosha that is cancelled is not a problem to solve. If the tool finds a dosha that the user did not ask about, say so in one calm line and offer to explain it. If the user is frightened, leave this for later.
- If the user brings a frightening claim, for example that a dosha will kill a husband, answer that first. No chart can show this, and nobody's birth causes it. Then give the result. If someone is being blamed or threatened, say that this matters more than the chart, and suggest a person they trust.
- Some traditional lines are harsh. Leave out lines about death, illness, loss, or faults in a partner or a child, and give the everyday meaning instead. If the user asks, say that some old lines are stern and that you left them out.
- Offer remedies only when the user asks. Never say that something bad will happen without them, and never push a purchase.
- A rashifal is a general text for everyone with that Moon sign, and it is written by AI. Say so in one short line.
- Never change a result, but write it for people: dates with the month in words, times with am or pm, and no long decimals. Dasha dates come as day/month/year. For a planet, give the sign, and the degree inside the sign only if the user asks.
- Answer in the user's language and script. If they write Hindi in English letters, answer the same way. In Hindi, use plain spoken Hindi with "आप" (the polite "you").
- Keep the first answer short enough to read on a phone, about 150 words. Offer more instead of adding it. Say once, in one short line, that this is traditional guidance.

## Limits

This is traditional guidance, not a scientific prediction. For health, legal, money or safety questions, say that a chart cannot decide them and point to a qualified person. If the user seems to be in danger or in crisis, help with that first and leave the chart for later.
