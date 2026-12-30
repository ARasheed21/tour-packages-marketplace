-- Besides those of the load tests (../load/rules.sql): one row for each kind of broken rule.
SELECT 'A booking was made twice with one key' AS broken, count(*) AS rows FROM (
  SELECT 1 FROM bookings WHERE idempotency_key LIKE 'load-%'
  GROUP BY traveler_id, idempotency_key HAVING count(*) > 1) twice HAVING count(*) > 0
UNION ALL
SELECT 'An event is left behind', count(*) FROM event_outbox WHERE status <> 'processed' HAVING count(*) > 0
UNION ALL
SELECT 'An event took effect twice', count(*) FROM (
  SELECT 1 FROM notifications WHERE source_event_id IS NOT NULL
  GROUP BY source_event_id, recipient_id, type HAVING count(*) > 1) twice HAVING count(*) > 0
UNION ALL
SELECT 'An email is left behind', count(*) FROM notification_deliveries
  WHERE status IN ('pending', 'failed', 'sending', 'dead') HAVING count(*) > 0
UNION ALL
SELECT 'A refund is left behind', count(*) FROM payment_refunds WHERE status <> 'done' HAVING count(*) > 0
UNION ALL
SELECT 'A paid booking that is not accepted, or the reverse', count(*) FROM bookings b
  LEFT JOIN payments p ON p.reference_id = b.id
  WHERE b.payment_required AND (
    (b.status = 'accepted') <> coalesce(p.state = 'paid' AND NOT EXISTS (SELECT 1 FROM payment_refunds r
       WHERE r.payment_id = p.id AND r.reason <> 'paid_twice'), false))
  HAVING count(*) > 0;
