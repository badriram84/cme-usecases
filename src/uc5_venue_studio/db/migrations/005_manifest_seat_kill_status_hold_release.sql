-- UC5 operational store, part 5: two columns the manifest engine needs on manifest_seat.
-- kill_status separates confirmed kills from pending kills (a pending kill is never sellable but is not a confirmed kill);
-- hold_release_date is when a held seat goes back on sale. Existing rows keep NULL.

ALTER TABLE manifest_seat ADD COLUMN kill_status text CHECK (kill_status IN ('confirmed', 'pending'));

ALTER TABLE manifest_seat ADD COLUMN hold_release_date date;

ALTER TABLE manifest_seat ADD CONSTRAINT manifest_seat_kill_status_ck CHECK (kill_status IS NULL OR status = 'kill');

ALTER TABLE manifest_seat ADD CONSTRAINT manifest_seat_hold_release_ck CHECK (hold_release_date IS NULL OR status = 'hold');
