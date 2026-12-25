# Hebrew translation pitfalls — review checklist

This drives the Step 5 self-review. The errors below are the ones a Hebrew
translation produced from English/other sources reliably falls into, because the
source language doesn't force the distinction that Hebrew does. Read this list, then
sweep the output for each pattern — by eye for meaning, and with Grep for the
mechanical ones (regex catches what reading skims past).

Names and places are exempt: a transliterated name has no "correct" Hebrew form, so
do not flag or "fix" those.

## 1. Verb / adjective gender and number agreement

Hebrew marks gender and number on verbs (present and past), adjectives, and the "you"
pronoun. English does not, so the subject's gender is often invisible in the base and
must be recovered from a reference or context. Check every clause: does the verb/
adjective match the subject the references imply?

- "you" addressing a male → **אתה** + masculine verb; a female → **את** + feminine verb.
  A frequent error is mismatching them: `את מכיר` (fem. pronoun, masc. verb) should be
  `אתה מכיר`; `את יודע` → `אתה יודע` when the addressee is male.
- predicate adjectives agree too: a female speaker saying she is clumsy says
  **מגושמת**, not **מגושם**.
- Grep aids: search `את ` followed by a masculine present form (מכיר, יודע, רוצה…),
  and `אתה ` followed by a feminine form (…ת), and eyeball each hit against who is
  speaking/addressed.

> Note: ל"ה / ל"א root verbs (רוצה, רואה, בוכה, עושה) have **identical** masculine and
> feminine present-tense forms. Do **not** flag these as gender errors — they're a
> common false positive.

## 2. Hollow-root verbs keep their middle letter only in the 3rd person

Verbs whose root has a weak middle letter (ע״ו / ע״י, "hollow" roots) show the middle
vowel-letter in 3rd-person past but **drop it** in 1st/2nd person. Translators copy the
3rd-person spelling into 1st/2nd person — a classic mistake.

- **להביא** (to bring): 3rd person הביא / הביאה / הביאו keep the י, **but**
  1st/2nd person drop it: הבאתי, **הבאת** (you brought), הבאנו.
  - Wrong: `הביאת את אקי?`  → Right: `הבאת את אקי?`
- Same shape for להבין, להכין, etc.
- Grep aid: `הביא[א-ת]` to find any הביא- form and check whether it's actually a
  1st/2nd-person context that should drop the י.

## 3. נהיה ("to become") conjugation

- 1st person past = **נהייתי** ("I became"). The form **נהיית** is 2nd person ("you
  became") and is wrong in a first-person sentence.
  - Wrong: `אני נהיית חלק מזה`  → Right: `אני נהייתי חלק מזה`
- Grep aid: `נהיי[א-ת]` and check person agreement against the subject.

## 4. Invented idioms where Hebrew has a standard one

A literal calque of an English/other idiom is grammatical but reads as nonsense to a
native speaker. Replace with the real Hebrew idiom.

- goosebumps → **עור ברד** (lit. "hail skin"). Not a literal coinage like `קרירת עור`.
- Translate the *meaning* of the idiom, then ask "is there a fixed Hebrew expression
  for this?" before settling on a word-for-word rendering.

## 5. Noun used where an imperative/interjection is wanted

Short interjections often get rendered as the bare noun, which lands flat.

- "Enjoy!" (said to several people, e.g. before a meal) → imperative **תהנו!**, not the
  noun **הנאה** ("enjoyment").
- Watch one-word cues and exclamations especially — they're where this slips through.

## 6. Singular / plural noun agreement with adjectives and numbers

- a single news reel → **סליל** (sing.); the plural **סלילי** ("reels of") used with a
  singular adjective like האחרון is wrong.
  - Wrong: `סלילי החדשות האחרון`  → Right: `סליל החדשות האחרון`

## 7. Direct object marker and "made me [adjective]"

- "made me sad" is "made me" + adjective → **עשתה אותי עצוב** (direct object אותי),
  not the dative **עשתה לי** ("did/made *for* me").

## Naturalness pass (beyond outright errors)

After the mechanical fixes, re-read for lines that are *correct but stilted*:

- word order that mirrors the source instead of natural Hebrew;
- over-literal renderings of phrasal verbs and discourse markers ("well", "you know",
  "I mean");
- register mismatches (overly formal Hebrew for casual dialogue, or vice versa);
- subtitle length — a natural rewrite must still fit the cue's reading time; keep line
  breaks roughly where the base had them.

Rewrite these to what a fluent speaker would actually say, preserving meaning, and add
the notable ones to the Step 6 report so the user can review your calls.
