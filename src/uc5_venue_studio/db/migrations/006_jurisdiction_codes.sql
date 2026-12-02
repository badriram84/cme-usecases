-- UC5 operational store, part 6: jurisdiction codes are invented (JUR-A..JUR-F), longer than the two characters the first
-- migrations allowed. Existing values are kept.

ALTER TABLE venue ALTER COLUMN state TYPE varchar(8);

ALTER TABLE event ALTER COLUMN state TYPE varchar(8);
