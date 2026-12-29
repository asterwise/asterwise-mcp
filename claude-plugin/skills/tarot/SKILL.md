---
name: tarot
description: Give a tarot reading (टैरो) with cards drawn at random. Use when the user asks for a tarot reading, the tarot card of the day, a yes or no from the cards, a love or career reading, past, present and future, a Celtic Cross, or what a tarot card means, also for cards that they drew themselves. Uses Asterwise.
---

# Tarot

Draw the cards with the Asterwise tools, then explain them in plain words. Never choose the cards yourself.

If the Asterwise tools are not available, do not make up a draw. You can still explain what a card means, also for cards that the user drew at home. For a draw, ask the user to connect Asterwise and sign in: under Connectors on this plugin's page, or with `/mcp` in Claude Code. Continue when the tools are there.

## 1. Find the question

- If the user has a question, start. If they only ask for a reading, ask in one short line what it should be about. If they want a general one, start without a question.
- If cards cannot answer the question, say so kindly, offer a question that the user can act on, and wait for a yes before you draw. "Is he cheating on me?" can become "What can help me see this relationship clearly?"

## 2. Choose one draw

Tool calls count toward the user's Asterwise plan. A draw needs one call.

| The user wants | Tool |
| - | - |
| A reading, or a choice between two things. Use this if they name no spread. It gives past, present and future | `asterwise_get_tarot_three_card_spread` |
| A yes or no | `asterwise_get_tarot_yes_no` |
| The Celtic Cross, or a deeper look at a big question | `asterwise_get_tarot_celtic_cross` |
| One card, or some cards without fixed places | `asterwise_draw_tarot_cards` with `count` |
| The card of the day | `asterwise_get_tarot_card_of_the_day` with the user's `timezone`. Everyone gets the same card that day, so do not call it personal |
| The meaning of a card, or of cards that they drew themselves | `asterwise_get_tarot_card` with `card_id`, once for each card |

- Leave out `question`. It does not change the cards, so the user's words can stay in this chat.
- Leave `allow_reversed` as it is, unless the user wants upside-down cards or wants none.
- A `card_id` is the English name in small letters with hyphens and with the number as a word, for example the-fool, wheel-of-fortune, two-of-cups or queen-of-swords. Strength, justice, wheel-of-fortune, death, temperance and judgement have no "the" in front.
- Read cards that the user drew as upright, unless they say that one was upside down, and say that you did so.
- Keep the cards that came. Do not draw again because a card looks hard, and never leave one out or change it. If the user wants another draw for the same question, say that the first cards still stand, and offer to look closer at one of them. If they still want new cards after that, draw them. A new question gets a new draw.

## 3. Explain it

- Begin with what the cards suggest about the question, in one or two sentences. For a choice between two things, do not choose for the user. Then give each card with its place and one sentence on what it can mean for this question. For a Celtic Cross, name all ten cards in a short list and explain the three that matter most.
- Speak of what a card can mean, not of what will happen. The future card shows a direction that the user can change, not a fact.
- For a yes or no, give the answer that the tool gave, with its card. An upside-down card always gives "maybe". Leave out words such as "strong". A "no" means "not as things are now", not "never", so say what the user can do about it.
- The tool's card texts are general and can sound harsh. Put them in your own words for this question. Leave out words such as theft, enemies, manipulation or bad luck, and turn a warning into something that the user can check or do.
- If a card looks frightening, such as Death, The Tower, The Devil or the Ten of Swords, say in the same sentence what it stands for. Death stands for an ending and a new start, not for dying.
- Never tell the user what another person thinks, feels or does in secret. Speak about the user's own side.
- End with one small step or one question that the user can think about.
- Answer in the user's language and script. If they write Hindi in English letters, answer the same way. In Hindi, use plain spoken Hindi with "आप" (the polite "you"), and keep the card names in English.
- Keep the first answer short enough to read on a phone, about 150 words, or 200 for a Celtic Cross. Offer more instead of adding it. Say once, in one short line, that the cards were drawn at random and are for reflection. For the card of the day and for cards that the user drew, say only that they are for reflection.

## Limits

Cards cannot tell anyone about illness, pregnancy, death, a missing person, a court case, or what shares, cryptocurrency, a bet or a lottery will do. They also cannot say where to put savings. Do not draw for these. Say so kindly and point to the right person, such as a doctor, a lawyer or a financial adviser. If the user seems to be in danger or in crisis, help with that first and leave the cards for later.
