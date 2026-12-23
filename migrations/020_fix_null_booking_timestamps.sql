-- Backfill NULL start_ts / end_ts / slot_key on legacy or post-migration seeded bookings.
-- In PostgreSQL, tsrange(NULL, NULL) evaluates to the unbounded range (-infinity, +infinity),
-- which overlaps every time window and falsely reports venues/slots as booked for all times.

UPDATE bookings
   SET start_ts = COALESCE((booking_date + NULLIF(start_time, '')::time), booking_time)
 WHERE start_ts IS NULL;

UPDATE bookings
   SET end_ts = start_ts + make_interval(secs => (COALESCE(duration_hours, 1) * 3600)::int)
 WHERE end_ts IS NULL
   AND start_ts IS NOT NULL;

UPDATE bookings b
   SET slot_key = b.venue_id
  FROM venues v
 WHERE v.venue_id = b.venue_id
   AND v.exclusive
   AND b.slot_key IS NULL
   AND b.start_ts IS NOT NULL
   AND b.end_ts IS NOT NULL
   AND b.status IN ('approved', 'pending', 'checked_in')
   AND NOT EXISTS (
       SELECT 1
         FROM bookings o
        WHERE o.booking_id <> b.booking_id
          AND (
              o.slot_key = b.venue_id
              OR (o.venue_id = b.venue_id AND o.booking_id < b.booking_id AND o.status IN ('approved', 'pending', 'checked_in'))
          )
          AND o.start_ts IS NOT NULL
          AND o.end_ts IS NOT NULL
          AND tsrange(o.start_ts, o.end_ts) && tsrange(b.start_ts, b.end_ts)
   );
