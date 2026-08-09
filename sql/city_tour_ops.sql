-- ============================================================
-- City Tour — operational queries. Nothing here runs automatically;
-- copy the block you need. Migration itself is sql/city_tour.sql.
-- ============================================================


-- ── Run right after the migration ───────────────────────────
-- Expect one row: event_registration | <your existing intent count>
SELECT kind, count(*) FROM payment_intents GROUP BY kind;

-- Expect true for both
SELECT relname, relrowsecurity FROM pg_class
 WHERE relname IN ('city_tour_registrations', 'city_tour_members');


-- ── Health checks — all three should return zero rows ───────

-- Bookings whose member rows did not all land.
SELECT r.reference, r.member_count, count(m.id) AS actual
  FROM city_tour_registrations r
  LEFT JOIN city_tour_members m ON m.registration_id = r.id
 GROUP BY r.id, r.reference, r.member_count
HAVING count(m.id) <> r.member_count;

-- Paid but never emailed. Safe to re-send to these.
SELECT reference, email, created_at FROM city_tour_registrations
 WHERE emails_sent = false ORDER BY created_at;

-- Money taken with no booking behind it: the post-payment insert failed.
SELECT i.id, i.amount, i.created_at FROM payment_intents i
  LEFT JOIN city_tour_registrations r ON r.intent_id = i.id
 WHERE i.kind = 'city_tour' AND i.status = 'consumed' AND r.id IS NULL;


-- ── Rollback — DESTROYS BOOKINGS, only before launch ────────
-- BEGIN;
--   SET LOCAL lock_timeout = '3s';
--   DROP TABLE IF EXISTS city_tour_members;
--   DROP TABLE IF EXISTS city_tour_registrations;
--   DROP FUNCTION IF EXISTS city_tour_set_updated_at();
--   ALTER TABLE payment_intents DROP COLUMN IF EXISTS kind;
-- COMMIT;
