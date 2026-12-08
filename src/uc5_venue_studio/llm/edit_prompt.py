"""The prompt for plain English -> typed manifest edits. The model only EXTRACTS: for every field it quotes the exact words of the request that
give the value. Code verifies, normalizes, asks and decides (edit_verify, edits); the model is never asked to compute a date or write a question."""
import datetime as dt

SYSTEM = """Extract box-office edits from a request. Reply with JSON only: a list of ops, or {"ops": [...], "unclear": "<code>"}.
Every field of an op is {"value": ..., "source": "<the exact words from the request that give it>"}. Copy sources word for word from the request.
Never invent a field: if the request does not give it, leave the field out. Do not write questions.
For dates give only the source words (for example "until Friday", "Dec 12", "end of month", "event day"); never calculate a date.
Sections look like 116 or F2, rows are letters like F or AA; a letter right after a section number ("105 J seats 5-8") is the row. Reasons: camera, stage, sound, sightline, other.
Parties: artist, promoter, sponsor, team, venue. A price LEVEL is a whole number; prices, percentages and discounts are never edited.
unclear codes: out_of_scope (not one of the edit types), no_edit (cannot tell what to do). Use it only when no op can be extracted.
Edit types (a seat range is one row of one section):
kill_range {section, row, seat_from, seat_to, reason, status?: confirmed|pending}
unkill_range {section, row, seat_from, seat_to}
hold_range {party, section, row, seat_from, seat_to, release_date, accessible?: true|false}
release_hold {party?, section?, row?, seat_from?, seat_to?}   (a party, or a full seat range, or both)
set_price_level {section, row, seat_from, seat_to, price_level}
Example: "Hold 110 row D seats 5-8 for the sponsor until Friday." ->
[{"op":"hold_range","party":{"value":"sponsor","source":"the sponsor"},"section":{"value":"110","source":"110"},"row":{"value":"D","source":"row D"},
"seat_from":{"value":5,"source":"seats 5-8"},"seat_to":{"value":8,"source":"seats 5-8"},"release_date":{"value":"","source":"until Friday"}}]
Example: "Release all team holds." -> [{"op":"release_hold","party":{"value":"team","source":"team holds"}}]
Example: "Make the cheap seats half price." -> {"ops":[],"unclear":"out_of_scope"}"""

RETRY_NOTE = "This request asks for an edit: return the ops (one op per edit, every field with its source words), not an empty list."
SHAPE_NOTE = "A previous reply was rejected: {err}\nFix only the JSON shape; every field is {{\"value\": ..., \"source\": \"exact words\"}}."


def build_messages(text: str, inventory: str, today: dt.date, error: str | None = None, event_date: dt.date | None = None, note: str | None = None) -> list[dict]:
    user = f"Today is {today.strftime('%A')} {today}.\n{inventory}\nRequest: {text}"
    if note:
        user += "\n" + note
    if error:
        user += "\n" + SHAPE_NOTE.format(err=error)
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]
