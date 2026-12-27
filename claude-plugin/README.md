# Asterwise: Vedic & Western Astrology

Ask Claude for a kundli (Vedic birth chart), a kundli match for marriage, today's panchang (the Hindu calendar for the day) or a Western birth chart. Asterwise calculates it from the details you give, and Claude explains it in plain words, in your language.

## What you can ask

- "Make my kundli. I was born on 14 August 1994 at 6:20 am in Jaipur."
- "I was born on 14 August 1994 at 6:20 am in Jaipur. Which dasha am I in now, and until when?"
- "Match these two for marriage. He was born on 3 March 1992 at 9:15 am in Pune. She was born on 21 July 1994 at 4:40 pm in Nagpur."
- "What time is Rahu Kaal in Mumbai today?"
- "Find good dates for a griha pravesh (housewarming) in Pune in the next three months."
- "What is my rising sign in Western astrology? I was born on 9 May 1990 at 2:30 pm in Chicago."

## What is inside

**Four skills** that show Claude how to ask for the right birth details, choose the right calculation and explain the result clearly:

- **Vedic birth chart:** kundli, lagna (rising sign), rashi (Moon sign), nakshatra (the Moon's star group), dasha (planetary periods), doshas and yogas (traditional chart patterns), transits, Sade Sati (a Saturn period), and Moon sign horoscopes (general texts written by AI).
- **Kundli matching:** the 36 points of Ashtakoota, and the Tamil and South Indian checks.
- **Panchang and muhurta:** tithi, Rahu Kaal, choghadiya, festival dates and good times for an event.
- **Western astrology:** birth chart, transits, synastry, and Sun sign horoscopes (general texts written by AI).

**The Asterwise connector**, with 120 tools. They only read and calculate, and none of them changes any data. It also covers numerology, tarot, crystals and dream symbols.

## Set it up

1. Add the plugin.
2. On the plugin's page, open **Connectors** and connect Asterwise. In Claude Code, type `/mcp` and choose asterwise. On a Team or Enterprise plan, an Owner may have to add the connector first.
3. Sign in to Asterwise, or create an account. The free plan has a monthly limit on tool calls.

If Claude says that the Asterwise tools are missing, connect Asterwise again in the same place.

## Your data

- When you ask for a reading, Claude sends only what the calculation needs to `https://mcp.asterwise.com/mcp`: the birth date, the birth time, and the place with its coordinates and time zone. Panchang needs the place and the date. A muhurta search needs the place, the dates and the event, and the birth details of one or two people if you want the time to suit them.
- Matching needs these details for both people. Please make sure that the other person agrees.
- Other tools need other details: a name, mobile number, vehicle number or business name for numerology, your question for tarot, or the text of a dream.
- The plugin has no scripts, stores nothing itself and connects to no other service.
- Asterwise does not write these details to its database. It can keep a result, which can include the birth date and time, for up to 30 days, so that it can answer the same request faster. It also logs which calls your account made and when, without these details. Full details: https://asterwise.com/privacy/

## Good to know

Astrology is traditional guidance for you to weigh. It is not a scientific prediction, and it does not replace medical, legal or financial advice.

Help: https://asterwise.com/contact/ or support@asterwise.com. Setup guide for other apps: https://docs.asterwise.com/guides/mcp-setup/
