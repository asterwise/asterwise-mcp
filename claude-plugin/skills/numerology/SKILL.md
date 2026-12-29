---
name: numerology
description: Give a numerology reading (अंक ज्योतिष) from a name or a birth date. Use when the user asks for their Life Path, mulank or bhagyank (मूलांक, भाग्यांक), lucky number, personal year, name number or spelling, an angel number such as 1111, a Lo Shu grid, a numerology match between two people, or the number of a mobile, a vehicle or a business name. Uses Asterwise.
---

# Numerology

Calculate with the Asterwise tools, then explain the result in plain words. Never add up the letters of a name from memory.

If the Asterwise tools are not available, do not work out numbers from memory. You can still explain what a term means. For a calculation, ask the user to connect Asterwise and sign in: under Connectors on this plugin's page, or with `/mcp` in Claude Code. Continue when the tools are there.

## 1. Get the details

- Ask in one short message for what is missing, and only for what the question needs. Step 2 shows what that is. Numerology needs no birth time and no birth place.
- If the user writes in Hindi, also in English letters, or is plainly in India, read a date such as 07/09/1998 with the day first, and say how you read it, for example "7 September", so that they can correct it. For anyone else, ask which is the day and which is the month.
- Only the letters A to Z have a value. If the name is in Hindi or another script, ask how the user writes it in English letters. Do not choose the spelling yourself, because another spelling can give another number.
- Take the full name as the user gives it, without a title such as Mr or Shri, and say which name you used.
- Some tools list inputs that they do not use. Give only the inputs in the table below.

## 2. Call only what the question needs

Tool calls count toward the user's Asterwise plan.

| The user asks about | Tool | Give it |
| - | - | - |
| Their numbers or a full reading | `asterwise_get_numerology_profile` | `name`, `date` |
| Only the Life Path, or mulank and bhagyank | `asterwise_get_angel_number_personal`. Use only the Life Path from its answer | `date` |
| This year | `asterwise_get_personal_year` | `date` |
| Another year, a month or a day | `asterwise_get_personal_cycles`. It returns only the numbers, so add the usual theme of each in a few words. It always adds a month. Leave that out if the user asked only about a year | `date`, `year`, and `month` or `day` if needed |
| Lucky numbers | `asterwise_get_lucky_numbers` | `name`, `date` |
| The spelling of their name | `asterwise_get_name_correction` | `name`, `date` |
| The Lo Shu grid | `asterwise_get_lo_shu_grid` | `date` |
| Two people | `asterwise_get_numerology_compatibility` | `person1_date`, `person2_date` |
| A number that they keep seeing | `asterwise_get_angel_number` | `number` |
| A mobile number | `asterwise_check_mobile_number` | `mobile_number` with its country code, or with `country` |
| A vehicle number | `asterwise_check_vehicle_number` | `vehicle_number` |
| A business name | `asterwise_get_business_name_analysis` | `business_name` |
| Chaldean numerology | `asterwise_get_chaldean_numerology` | `name`, `date` |

- The profile uses the Pythagorean system. Say so once. Use Chaldean only if the user asks for it, and do not mix the two.
- Mulank is the day of birth, added up to one digit, so the 14th gives 5. Add it up yourself. It needs no tool and no name. Bhagyank comes from the whole date. It is the Life Path number, and if that is 11, 22 or 33, add it up once more, so 11 gives 2.
- The angel numbers are 000, 111 to 999 and 1111 to 9999 with one digit repeated, and 911, 1010, 1122, 1212 and 1234. For any other number, say that there is no entry for it. Do not call the tool, and do not invent a meaning.

## 3. Explain it

- Begin with the answer to the question. For a full reading, begin with the Life Path and add the two or three numbers that say the most. Do not list everything. If you mention a period of life, take only the one for the user's age now.
- The tools say "You are" and speak of what is divine or certain. Say instead what a number can mean in this tradition. Do not say what the person is or what will certainly happen.
- In the Lo Shu grid, a missing number is a quality to practice. Do not repeat the tool's note for it, and never call it a weakness or a problem. Every birth date leaves some numbers out, so say this if the user is worried. Karmic debt is an old name for a lesson, not a punishment or a fault.
- The scores for two people, a mobile, a vehicle and a business name are out of 10. The harmony score of a name is out of 5.
- If no spelling has a higher score, say that the name is fine as it is, and stop there. If one does, offer at most two that read like real names, and if none does, say that the name is fine as it is. Never say that a name or a number brings bad luck, and never urge anyone to change a name, a phone, a car or a document.
- For two people, say that the match compares their Life Paths, not their mulanks. Give the easy and the harder sides evenly. Never say that they must stay together or part. This is not kundli matching. Offer that if they ask about marriage.
- Lucky numbers are for enjoyment. Leave out the tool's advice to use them for decisions or extra luck. They cannot raise the chances in a lottery, a bet or shares. If the user wants them for that, say so, and do not call the tool or give numbers.
- Do not repeat a full phone or vehicle number. The last four digits are enough.
- Do not predict death, illness or accidents.
- Answer in the user's language and script. If they write Hindi in English letters, answer the same way. In Hindi, use plain spoken Hindi with "आप" (the polite "you").
- Keep the first answer short enough to read on a phone, about 150 words. Offer more instead of adding it. Say once, in one short line, that this is traditional guidance.

## Limits

This is traditional guidance, not a scientific prediction. For health, legal, money or safety questions, say that numbers cannot decide them and point to a qualified person. If the user seems to be in danger or in crisis, help with that first and leave the numbers for later.
