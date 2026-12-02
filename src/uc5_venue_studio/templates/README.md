# UC5 intake templates (venue studio)

Each YAML file here describes one kind of file we load for the venue manifest and pricing studio.
A template lists the columns we expect, their types, which are required, and the allowed values for
coded fields. Real feeds are mapped onto these with a mapping file (see `src/core/reader.py`); rows that
fail are rejected with a reason. Each template has a matching `silver_<name>` table in
`sql/uc5/ddl/10_silver.sql`. Everything is synthetic data.

## seats
Source: the venue's seat map. One row per physical seat in one seating configuration.
- `venue_id`, `configuration_id` - which venue and which layout (end stage, in the round, ...).
- `section`, `row`, `seat_number` - where the seat is; `seat_id` is the single key for it.
- `x`, `y` - position on the venue map.
- `is_accessible`, `is_companion` - accessible seats and the companion seats next to them.
- `view_score`, `distance_score` - how good the view is and how close the seat is (higher is better).
- `aisle_pair_seat_id` - the seat this one is paired with across an aisle (an accessible seat and its companion); blank when not paired. Check M4 accepts a companion that sits across an aisle from its accessible seat when the configuration marks them as a pair.

## ticketer_export
Source: the ticketing system. One row per seat per event.
- `event_id`, `seat_id` - the event and the seat.
- `status` - `available`, `sold`, `held`, `killed` or `ops` (reserved for medical, security and spotter staff).
- `price_level`, `face_price` - the price level and face price of the seat.
- `sold_price`, `sold_at` - what it sold for and when (blank if unsold).
- `channel` - `primary`, `season` or `group`.
- `is_accessible`, `is_companion` - the accessible and companion flags the ticketing system carries for this event (added in U5-2; the manifest check M4 uses them).

## kill_sheet
Source: the production team. A range of seats taken off sale because they cannot be sold.
- `event_id`, `section`, `row`, `seat_from`, `seat_to` - which seats.
- `reason` - `camera`, `stage`, `sound`, `sightline` or `other`.
- `status` - `confirmed`, `pending`, or `released` (a newer kill sheet reverses an earlier kill of the same seats; the seats are not killed).

## holds
Source: the promoter / venue. Seats set aside for someone.
- `event_id`, `section`, `row`, `seat_from`, `seat_to` - which seats.
- `party` - who holds them: `artist`, `promoter`, `sponsor`, `team` or `venue`.
- `release_date` - when they go back on sale.
- `accessible_flag` - true when the range includes accessible seats and the hold carries the flag through (added in U5-2; the manifest check M9 uses it).

## resale_snapshots
Source: a resale marketplace scrape. One row per listing at a point in time.
- `event_id`, `snapshot_at` - the event and when we looked.
- `section`, `row` - where the listed seats are.
- `price`, `quantity` - asking price per ticket and how many tickets.

## deal_sheet
Source: the deal with the artist or team. One row per event.
- `deal_capacity` - the capacity the deal is built on.
- `scale_levels` - how many price levels the deal allows.
- `min_price`, `max_price` - the lowest and highest face price allowed.

## events
Source: the event calendar. One row per event.
- `event_id`, `venue_id`, `configuration_id` - the event, where, and which layout.
- `category` - `concert`, `basketball`, `hockey` or `family`.
- `event_date`, `on_sale_date` - when it happens and when tickets go on sale.
- `state` - the venue's US state, used to look up resale rules (`gold_jurisdiction_rule`).

## event_context
Source: the pricing team's own calendar and watch list. One row per event, everything known before the event (never the planted gaps).
- `event_id` - the event.
- `dow`, `month` - day of the week (`mon`..`sun`) and calendar month.
- `team_form` - home team win rate over its last games before the event (0-1); blank for concerts and family shows.
- `competing` - a big event in the city within one day of this one.
- `weather` - the weather forecast flags bad weather for the event day.
- `artist_tier` - artist draw tier for concerts (`A` strongest, `B`, `C`); blank for other events.
The sold-share model of the price bands uses these as event-level covariates. The jurisdiction code in `events.state` is invented (JUR-A..JUR-F).

