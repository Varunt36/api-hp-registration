-- ============================================================
-- YDS Germany 2026 — Berlin City Tour Registration
-- Run this in the Supabase SQL Editor.
--
-- RUN THIS BEFORE DEPLOYING THE BACKEND — /city-tour 500s without the
-- kind column below.
--
-- Checkout state lives in payment_intents (kind='city_tour'); the Stripe
-- webhook inserts here only once payment is confirmed. So every row means
-- money received, and there is no pending state to clean up.
--
-- Safe on live production and safe to re-run: one transaction, and
-- lock_timeout caps the brief ACCESS EXCLUSIVE lock this needs on
-- payment_intents, which would otherwise block all traffic to it while
-- queued. ADD COLUMN ... DEFAULT does not rewrite the table (PG 11+).
-- ============================================================

BEGIN;

SET LOCAL lock_timeout = '3s';
SET LOCAL statement_timeout = '30s';


-- ── 0. PAYMENT INTENTS: what is this checkout for? ──────────
-- payload is opaque JSONB and the webhook used to assume it was always a
-- RegistrationInput. kind is the discriminator that lets it route.
ALTER TABLE payment_intents
  ADD COLUMN IF NOT EXISTS kind TEXT NOT NULL DEFAULT 'event_registration'
    CHECK (kind IN ('event_registration', 'city_tour'));


-- ── 1. CITY TOUR REGISTRATIONS ──────────────────────────────
CREATE TABLE IF NOT EXISTS city_tour_registrations (
  id              UUID           PRIMARY KEY DEFAULT gen_random_uuid(),
  seq             BIGSERIAL      UNIQUE,

  -- Generated, so there is no window where a paid booking has no reference
  -- and no second UPDATE to fail. Sequences have gaps — this is a label,
  -- not a count.
  reference       TEXT           GENERATED ALWAYS AS
                                 ('CT-2026-' || lpad(seq::text, 5, '0')) STORED,

  email           TEXT           NOT NULL CHECK (email = lower(email) AND email LIKE '_%@_%._%'),
  country         TEXT           NOT NULL CHECK (country ~ '^[A-Z]{2}$'),
  phone           TEXT           NOT NULL CHECK (phone ~ '^\+[1-9][0-9]{6,14}$'),  -- E.164
  -- Mirrors MAX_ATTENDEES in app/models/city_tour.py. Change both together.
  member_count    INT            NOT NULL CHECK (member_count BETWEEN 1 AND 5),

  -- >= 0, not > 0: promotion codes are on, so a 100%-off code is a valid
  -- EUR 0.00 booking. payments.amount uses the same rule.
  amount          NUMERIC(10, 2) NOT NULL CHECK (amount >= 0),
  currency        TEXT           NOT NULL DEFAULT 'EUR' CHECK (currency ~ '^[A-Z]{3}$'),
  payment_method  TEXT           NOT NULL DEFAULT 'stripe'
                                 CHECK (payment_method IN ('stripe', 'paypal')),

  -- Webhook idempotency guard. NOT NULL matters: UNIQUE does not dedupe NULLs.
  transaction_id  TEXT           NOT NULL UNIQUE,
  intent_id       UUID           UNIQUE REFERENCES payment_intents(id) ON DELETE SET NULL,

  paid_at         TIMESTAMPTZ    NOT NULL DEFAULT now(),
  emails_sent     BOOLEAN        NOT NULL DEFAULT false,
  created_at      TIMESTAMPTZ    NOT NULL DEFAULT now(),
  updated_at      TIMESTAMPTZ    NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_city_tour_created_at ON city_tour_registrations (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_city_tour_email      ON city_tour_registrations (email);


-- ── 2. CITY TOUR MEMBERS ────────────────────────────────────
-- One row per attendee, member_index 1 is the registrant. Name only.
--
-- Nothing enforces COUNT(members) = member_count: a DEFERRABLE constraint
-- trigger only defers to end-of-transaction, and the backend writes parent
-- and members over separate PostgREST calls, so it would fail on every
-- parent insert. city_tour_service inserts members in ONE bulk call
-- instead; check (a) below catches any regression.
CREATE TABLE IF NOT EXISTS city_tour_members (
  id               UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  registration_id  UUID        NOT NULL REFERENCES city_tour_registrations(id) ON DELETE CASCADE,

  -- Not "position": POSITION is a reserved SQL word and needs quoting.
  member_index     INT         NOT NULL CHECK (member_index BETWEEN 1 AND 5),

  full_name        TEXT        NOT NULL CHECK (
                                 length(btrim(full_name)) BETWEEN 1 AND 100
                                 AND full_name !~ '[<>&]'   -- as validate_safe_text()
                               ),
  created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),

  -- Also indexes registration_id, covering the FK join and the cascade.
  UNIQUE (registration_id, member_index)
);

-- CREATE TABLE IF NOT EXISTS is a no-op when an earlier run already made
-- these tables, so the attendee limit is (re)applied explicitly. Widening a
-- CHECK revalidates existing rows, which all satisfy the wider bound.
ALTER TABLE city_tour_registrations DROP CONSTRAINT IF EXISTS city_tour_registrations_member_count_check;
ALTER TABLE city_tour_registrations ADD  CONSTRAINT city_tour_registrations_member_count_check CHECK (member_count BETWEEN 1 AND 5);
ALTER TABLE city_tour_members DROP CONSTRAINT IF EXISTS city_tour_members_member_index_check;
ALTER TABLE city_tour_members ADD  CONSTRAINT city_tour_members_member_index_check CHECK (member_index BETWEEN 1 AND 5);


-- ── 3. updated_at ───────────────────────────────────────────
-- Namespaced, so CREATE OR REPLACE cannot redefine a shared function that
-- other tables' triggers already depend on.
CREATE OR REPLACE FUNCTION city_tour_set_updated_at() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
BEGIN
  NEW.updated_at := now();
  RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_city_tour_updated_at ON city_tour_registrations;
CREATE TRIGGER trg_city_tour_updated_at
  BEFORE UPDATE ON city_tour_registrations
  FOR EACH ROW EXECUTE FUNCTION city_tour_set_updated_at();


-- ── 4. ROW LEVEL SECURITY ───────────────────────────────────
-- These tables hold PII. The API uses the service_role key, which bypasses
-- RLS, so RLS with no policies closes the Data API to the anon key that
-- ships in the frontend bundle while the backend keeps working.
ALTER TABLE city_tour_registrations ENABLE ROW LEVEL SECURITY;
ALTER TABLE city_tour_members       ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON city_tour_registrations FROM anon, authenticated;
REVOKE ALL ON city_tour_members       FROM anon, authenticated;

COMMIT;

-- Verification, rollback and drift checks: sql/city_tour_ops.sql
