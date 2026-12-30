-- What must hold after every test. One row for each kind of broken rule; none is good.
SELECT 'A date has more places taken than it has' AS broken, count(*) AS rows
  FROM tour_dates WHERE reserved_capacity > capacity HAVING count(*) > 0
UNION ALL
SELECT 'The places taken are not those of the bookings', count(*) FROM tour_dates d
  LEFT JOIN (SELECT tour_date_id, sum(number_of_travelers) AS places FROM bookings
             WHERE status IN ('pending', 'awaiting_payment', 'accepted', 'completed', 'no_show')
             GROUP BY 1) held ON held.tour_date_id = d.id
  WHERE d.reserved_capacity <> coalesce(held.places, 0) HAVING count(*) > 0
UNION ALL
SELECT 'A booking without its event', count(*) FROM bookings b
  LEFT JOIN event_outbox e ON e.type = 'BookingCreated' AND e.payload #>> '{data,booking,booking_id}' = b.id::text
  WHERE b.idempotency_key LIKE 'load-%' AND e.id IS NULL HAVING count(*) > 0
UNION ALL
SELECT 'An event that was given up', count(*) FROM event_outbox WHERE status = 'dead' HAVING count(*) > 0;
