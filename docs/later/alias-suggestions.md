# Alias suggestions in a UI — design (2026-12-18)

A screen where the owner manages aliases, and the app suggests the merchant for each new merchant key. This
document gives direction, not a plan. Nothing in it is part of the MVP (`mvp-roadmap.md`), and nothing in it
is decided (`architecture.md`). **All example values below are made up.**

## Problem

An alias matches a whole merchant key only (D17). When a later export has a new spelling of a known merchant,
such as `GROCER HILLSIDE` next to the aliases `grocer` and `grocer northside`, its key gets no merchant.
Nothing tells the owner: the key only shows in `merchant-keys` with an empty merchant column. With a few
hundred keys, finding the new ones by hand is tedious, and missed keys leave spend uncategorized.

## Constraint that stays

The owner confirms every alias. A suggestion never writes an alias, so D17 stays as it is. Accepting
suggestions without the owner, even above a high score, would change D17 and needs a new decision first.

## The screen

An inbox of unassigned merchant keys, with the largest spend first. Each row shows:

- the merchant key, two or three of its descriptions as the sources gave them, its account, its number of
  transactions and their sum;
- up to three suggested merchants, each with a score and a short reason ("shares the words *grocer*",
  "similar to the alias *grocer northside*");
- actions: **accept** a suggestion (adds the alias), **choose** a different merchant, **new merchant** from
  this key (the name is prefilled from the best-looking description), **dismiss** (the key is not a
  merchant of its own interest, for example a one-off Swish payment).

Each action updates only its row (an HTMX partial, if the UI follows the Leaning entry). Keyboard shortcuts
make a session of 50 keys take minutes. A **review** mode lists the suggestions above a chosen score and
accepts the ticked ones in one step. The owner still sees and ticks each one.

A merchant page lists its aliases with their counts, removes an alias, and **merges** two merchants (moves
all aliases of one merchant to the other and deletes it).

The inbox leaves out keys whose transactions are all transfers, so card bills and top-ups do not ask for a
merchant.

## Matching behind a port

A driven port, so each technique is one adapter and they can be compared:

```
MerchantMatcher.suggest(keys, merchants) -> tuple[Suggestion(merchant_key, merchant, score, reason), ...]
```

The input is the unassigned keys with their descriptions, amounts and accounts, and the merchants with their
aliases. The output is ranked suggestions with a score from 0 to 1.

| Adapter | Idea | Cost |
|---|---|---|
| Shared words | The key starts with an alias, or shares its first words | Small, no dependency |
| Weighted words | Like shared words, but a word that appears in many unrelated keys counts less (IDF). This handles payment-processor prefixes such as `payco doo …` and `www …` | Small |
| Fuzzy text | A string-similarity score (for example rapidfuzz), for truncated names such as `bookshop centr` / `bookshop central` | One dependency |
| Own history | A classifier trained on the owner's aliases (the idea of Beancount's `smart_importer`) | Medium |
| Local LLM | A model on the owner's machine (for example Ollama) gets the key, its descriptions and the merchant list, and picks one or none | Medium; slow; needs a check that its answer names a real merchant |
| Brand list | An offline copy of OpenStreetMap's name-suggestion-index, to name new chain merchants | Small; only helps big chains |

A combined adapter can take the best score of several adapters, with the reason of the one that won.

What the real data shows (measured 2026-12-18 on the owner's exports): grouping the 306 keys by their first
word gives 32 groups. About 25 of them are right by eye. The wrong ones come from processor prefixes, from
transfers next to a merchant of the same name, and from keys whose merchant word is not the first word.
Weighted words and the transfer filter target exactly these.

## A score must be measured

A score is only shown after it is measured. The owner's own aliases are labeled data: hide one alias, ask the
matcher, and record whether the right merchant ranks first, and at which score. Over all aliases this gives
the share of right first suggestions for each band of scores. The UI then shows bands (likely, possible)
that mean what they say. The same script compares adapters, so a new adapter is added only if it wins.

## Privacy

Descriptions and amounts are financial data. Matching runs on the owner's machine: no cloud LLM and no
commercial enrichment API (Tink, Plaid, Ntropy and similar) unless that is decided separately. A brand list
is an offline copy.

## Owner data this adds

- **Dismissed keys**, so the inbox does not ask again. They are owner data like aliases: a rebuild does not
  touch them, and the merchant list backup includes them (a new format version).

## Possible order

1. `merchant-keys --unassigned`, the inbox as a CLI list. Useful before any UI.
2. The matcher port, the weighted-words adapter and the hidden-alias measurement, shown as a "maybe" column
   in the CLI list.
3. The inbox screen, when the UI is built (after the MVP).
4. Fuzzy text, own history or a local LLM, each only if the measurement shows that it ranks the right
   merchant first more often.

## Open questions

- Should a suggestion also offer a **new** merchant when no known merchant fits (for example, a cleaned
  name for a key that looks like a chain)?
- Does a dismissed key come back when its spend grows past a limit?
- Is the merchant list backup the right home for dismissed keys, or do they need their own export?
