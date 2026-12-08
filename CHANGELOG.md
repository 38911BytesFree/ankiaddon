# Changelog

Notable changes per release. Versions match `human_version` in
`src/photo2cards/manifest.json` and the git tag.

## v0.7.1 — 2026-12-08

Fixed LaTeX math rendering across generated flashcards, deck summaries, and Card Chat.

### Fixed
- **Anki MathJax formatting on flashcards.** Updated card generation prompts to
  use Anki's `\(...\)` / `\[...\]` MathJax delimiters instead of `$...$` / `$$...$$`,
  and added automatic `$...$` / `$$...$$` to `\(...\)` / `\[...\]` conversion
  (preserving currency amounts and escaped `\$`) when parsing cards, checking
  duplicates, and writing notes.
- **Readable math in non-MathJax views.** Converted LaTeX math expressions to
  clean Unicode / HTML in deck summaries (Deck Overview does not load MathJax),
  Card Chat (`QTextBrowser`), the Card Chat header preview, and the review
  dialog's card detail preview.

## v0.7.0 — 2026-12-04

Added interactive on-picture underlining in the review dialog and moved batch
summaries to the target deck's description.

### Added
- **Picture / Text view toggle in the review dialog.** Each uploaded photo can
  now be reviewed directly on the image (**Picture**, default) or in the
  verbatim transcript (**Text**), with zoom (`-` / `Fit` / `+` / `Ctrl+Scroll`)
  and `Underline` / `Pan` tools.
- **On-picture underlines and drag-to-create cards.** Gemini returns normalized
  bounding boxes for each card's answer or source passage so underlines appear
  directly on the photo. Clicking an underline selects its card, right-clicking
  removes it, and dragging across text, equations, or diagrams on the photo
  opens a preview dialog to create a new card (either letting Gemini read the
  marked region or typing your own question and answer).
- **Overall upload summary saved to the deck description.** Multi-photo batches
  are synthesized into a single editable overview and appended to the target
  deck's description as a dated, collapsible section (stored as
  `attach_deck_summary`, migrating legacy `attach_page_summary`).
- **New deck… button in the review dialog.** Create a new deck or subdeck
  (`Course::Lecture 1`) directly before adding cards.
- **Deck summary context in Card Chat.** Card Chat now receives the current
  deck's description as study context alongside the active card.

### Changed
- Summaries are no longer attached to individual cards' back fields (`Page
  summary` disclosure removed on new cards; duplicate stripping remains
  backward-compatible with existing cards).

## v0.6.0 — 2026-12-02

Added a card-aware AI study chat panel during review.

### Added
- **Card Chat dock (`Tools → Photo to Flashcards → Card Chat`, `Ctrl+Shift+K`).**
  A dockable side panel that stays beside the reviewer and automatically receives
  the active card's content, deck, tags, and up to 3 local card images.
- **Spoiler-aware card context.** Before you flip a card, only the front/question
  side is sent (with instructions not to reveal the answer unless asked); once
  flipped, the back/answer and extra note fields are included automatically.
- **Per-card or continuous chat.** Starts a fresh chat on each new card (or
  when a card re-queues via *Again*), with a **Keep thread** toggle to preserve
  conversation across cards and **Esc** to jump focus back to the card.

## v0.5.0 — 2026-11-24

Security and stability hardening from an adversarial review, a card level
setting, and a page view in the review dialog.

### Added
- **Page view in the review dialog.** Gemini now transcribes each photo, and the
  review dialog shows that text beside the table with every selected card
  underlined. The underline is on the answer when the page prints it word for
  word, and on the card's source passage otherwise. Clicking an underline shows
  its card. Removing one unticks the card. Selecting text makes a new card, with
  the question written by Gemini (one text-only request) or typed by you.
- **Page summary.** Each photo gets a short, editable summary of what the page
  teaches. It is added to every card from that page in a collapsible "Page
  summary" section on the back. On by default and stored as
  `attach_page_summary`; toggled per batch in the review dialog.
- When Google withholds a verbatim transcription (a recitation block), the page
  is read again without it, so its cards and summary are kept instead of
  failing the photo.
- **Card level setting.** Settings → *Card level* chooses *High school* (the
  default, unchanged prompt) or *University*, which asks for the precise
  definitions, conditions and distinctions an exam at that level expects. Stored
  as `card_level`.
- **Release checksum.** Each release carries `photo2cards.ankiaddon.sha256`.
- Privacy and terms notice in Settings and the README.

### Fixed
- **Model output is escaped before it reaches a card.** Fronts and answers were
  written into fields as raw HTML, so text in a photographed page could inject
  markup or script into cards (and `x < 3` rendered wrongly).
- Cancelling a batch keeps the cards from images already processed, and cancel
  now interrupts retry waits. Server-requested retry delays are capped at 60s.
- Photos load in the background instead of freezing Anki, and phone photos are
  rotated according to their EXIF orientation.
- Hand-edited config values are validated and clamped instead of crashing.
- Duplicate detection matches fronts containing `<`, `>`, `&` or quotes, and a
  front matching several notes offers each of them; one new card can replace
  at most one note.
- Retrying an image that failed to load reloads it from disk. Identical cards
  from a retried image merge into the rows already shown.
- The "skipped" summary counts cards, not matching notes.
- `https` is required for the proxy backend; model ids are validated before use.

### Changed
- The release workflow builds with read-only permissions and hash-pinned tools,
  and publishes from a separate job. Actions are pinned by commit SHA.

## v0.4.0 — 2026-09-05

### Added
- **Explanations for non-trivial cards.** The model now generates concise explanations of why the answer is correct for non-trivial questions, rendered directly below the answer. Self-explanatory questions leave it blank. The review dialog surfaces the explanation in the preview pane.
- **Selective photo attachment.** The review table now features a dedicated "Photo" column and an "Attach photos" batch toggle, allowing users to choose exactly which cards get the source photo attached. Off by default.
- **Collapsible photo display on cards.** Attached photos are enclosed in a collapsible `<details><summary>Source photo</summary>...</details>` disclosure so cards do not show the picture by default during review.
- **Backward-compatible duplicate matching.** `split_back_field` strips explanations and both new and legacy image formats, ensuring seamless duplicate detection across collections.

## v0.3.1 — 2026-07-31

- Refined system prompt to focus on high-value high school level points, capturing core concepts while preferring fewer, high-quality cards without arbitrary card count ranges.

## v0.3.0 — 2026-07-31

Duplicate handling, and a review table that cannot produce a card it will not add.

### Added

- **Duplicate detection against the target deck.** Before anything is written, a
  card whose front already exists in the chosen deck (subdecks included) and note
  type is recognised. Identity is front *and* back — the source quote and the
  attached photo are provenance, not content, so the same card re-read off a
  second photo still counts as the same card.
  - Same front and back, fresher quote → the existing note's citation is updated
    in place. No second card.
  - Same front and back, same quote → nothing is written.
  - Same front, different back → a new **Duplicates detected** dialog shows the
    existing back against the new one and asks which to keep. Defaults to keeping
    what is already in the deck; nothing is overwritten without a deliberate
    choice. Where several new cards land on one note, only one can replace it.
- **In-batch duplicate handling.** Overlapping photos of the same page no longer
  produce the same card twice: exact repeats are collapsed before the review
  dialog opens, keeping the later quote and photo and merging tags. Cards that
  share a front but differ in the back are shown adjacent and tinted, and ticking
  more than one asks for confirmation.
- Rows are marked when their front is already in the target deck, refreshed as
  you edit and when the deck or note type changes.

### Changed

- **A row missing a front or a back now unticks itself and cannot be ticked**,
  greyed and struck through, instead of being silently dropped at add time. The
  "every selected card is missing a front or a back" warning is gone — the state
  is visible in the table instead.
- Adds and updates are written by a single `apply_review_op`, so a review of any
  number of photos undoes with one `Ctrl+Z` rather than one per photo.

### Fixed

- The settings dialog showed "Store the source photo with each note" as ticked on
  a fresh profile, while the shipped default is off.

## v0.2.1 — 2026-07-30

- Cards carry the verbatim source quote instead of the whole page image, which is
  usually noise at card size.
- Add-on author is published as the GitHub profile name.

## v0.2.0 — 2026-07-30

- Rewrote the system prompt to target high-school test recall.
- Fixed default model selection steering users onto a dead free tier.

## v0.1.0

- First release: file and clipboard capture, Gemini vision generation, a
  review-and-edit dialog, and bring-your-own-key setup.
