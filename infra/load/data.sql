-- Fills a migrated, empty database for the load tests. :tours, :people and :bookings are numbers.
\set ON_ERROR_STOP on
SET synchronous_commit = off;
SELECT setseed(0.42);  -- the same data every time

CREATE FUNCTION pg_temp.u7(t timestamptz) RETURNS uuid LANGUAGE sql VOLATILE AS $$
  SELECT (lpad(to_hex((extract(epoch FROM t) * 1000)::bigint), 12, '0') || '7' ||
          substr(md5(random()::text), 1, 3) || '8' || substr(md5(random()::text), 1, 15))::uuid $$;

-- People over two years, 1 of 33 a provider. The last 3 of 10 travelers are the ones who book in
-- the tests: they have no open requests, because everybody may only have a few.
CREATE TEMP TABLE s_u AS
  SELECT g, now() - (:people - g) * interval '730 days' / :people AS ts, gen_random_uuid() AS id
  FROM generate_series(1, :people) g;
INSERT INTO users (id, name, email, password_hash, role, status, created_at, updated_at)
  SELECT id, 'Person ' || g, 'person' || g || '@example.com', :'password_hash',
         (CASE WHEN g % 33 = 0 THEN 'provider' ELSE 'traveler' END)::user_role, 'active', ts, ts
  FROM s_u;
INSERT INTO provider_profiles (id, user_id, business_name, approval_status, created_at, updated_at)
  SELECT pg_temp.u7(ts), id, 'Business ' || g, 'approved', ts, ts FROM s_u WHERE g % 33 = 0;
INSERT INTO categories (id, name, slug, status)
  SELECT gen_random_uuid(), 'Category ' || g, 'category-' || g, 'active' FROM generate_series(1, 12) g;
INSERT INTO destinations (id, name, slug, country_code, status)
  SELECT gen_random_uuid(),
         (ARRAY['Cairo','Luxor','Aswan','Paris','Rome','Athens','Istanbul','Dubai','Petra','Lisbon'])[1 + g % 10] || ' ' || g,
         'destination-' || g, 'EG', 'active'
  FROM generate_series(1, 60) g;
CREATE TEMP TABLE s_p AS SELECT row_number() OVER (ORDER BY id) n, id, user_id FROM provider_profiles;
CREATE TEMP TABLE s_c AS SELECT row_number() OVER (ORDER BY name) n, id FROM categories;
CREATE TEMP TABLE s_d AS SELECT row_number() OVER (ORDER BY name) n, id FROM destinations;

-- Tours. A few providers and places have many of them.
CREATE TEMP TABLE s_t AS
  SELECT g, gen_random_uuid() AS id, now() - (:tours - g) * interval '700 days' / :tours AS ts,
         1 + (random() ^ 2 * (SELECT count(*) - 1 FROM s_p))::int AS pn,
         1 + (random() * 11)::int AS cn, 1 + (random() ^ 2 * 59)::int AS dn,
         (10 + round((random() ^ 3 * 900)::numeric)) AS price,
         1 + (random() ^ 3 * 9)::int AS days, random() AS r
  FROM generate_series(1, :tours) g;
INSERT INTO tours (id, provider_id, category_id, destination_id, title, slug, short_description,
    description, duration_days, price_per_person, from_price, max_group_size, meeting_point,
    included_items, excluded_items, time_zone, cancellation_policy_id, status, published_at,
    submitted_at, created_at, updated_at, is_featured)
  SELECT s_t.id, s_p.id, s_c.id, s_d.id,
         (ARRAY['Nile','Desert','Old town','Food','Museum','Sunset','Diving','Hiking','Temple','Market'])[1 + (random() * 9)::int]
           || ' ' || (ARRAY['day trip','walk','adventure','cruise','tour'])[1 + (random() * 4)::int] || ' ' || g,
         'tour-' || g, 'A day with a local guide, in a small group and without a hurry.',
         repeat('We meet in the morning and walk through the old streets. ', 25), days, price, price,
         12, 'The main gate', ARRAY['Local guide', 'Hotel pickup', 'Lunch'], ARRAY['Flights', 'Tips'],
         'Africa/Cairo', (SELECT id FROM cancellation_policies WHERE is_default),
         (CASE WHEN r < .85 THEN 'published' WHEN r < .93 THEN 'draft' ELSE 'archived' END)::tour_status,
         ts, ts, ts, ts, r < .02
  FROM s_t JOIN s_p ON s_p.n = pn JOIN s_c ON s_c.n = cn JOIN s_d ON s_d.n = dn;
INSERT INTO tour_features (tour_id, feature, offered)
  SELECT id, f, random() < .8 FROM tours
  CROSS JOIN unnest(ARRAY['hotel_pickup','english_guide','family_friendly','air_conditioned']) f
  WHERE random() < .5;

-- Four photos for each.
INSERT INTO media (id, owner_id, purpose, visibility, status, declared_type, variants,
    attached_type, attached_id, created_at, updated_at)
  SELECT gen_random_uuid(), s_p.user_id, 'tour_photo', 'public', 'ready', 'image/jpeg',
         jsonb_build_object(
           'thumb', jsonb_build_object('key', 'media/' || t.id || k || '/thumb.webp', 'width', 320, 'height', 213, 'bytes', 12000),
           'medium', jsonb_build_object('key', 'media/' || t.id || k || '/medium.webp', 'width', 960, 'height', 640, 'bytes', 70000),
           'large', jsonb_build_object('key', 'media/' || t.id || k || '/large.webp', 'width', 2048, 'height', 1365, 'bytes', 250000)),
         'tour', t.id, t.created_at, t.created_at
  FROM tours t JOIN s_p ON s_p.id = t.provider_id CROSS JOIN generate_series(1, 4) k;
INSERT INTO tour_images (id, tour_id, media_id, alt_text, sort_order)
  SELECT pg_temp.u7(created_at), attached_id, id, 'The view from the top',
         row_number() OVER (PARTITION BY attached_id) - 1 FROM media;

-- 40 dates each, half of them over.
INSERT INTO tour_dates (id, tour_id, date, start_time, starts_at, ends_at, price_per_person,
    capacity, reserved_capacity, status, created_at, updated_at)
  SELECT pg_temp.u7(t.created_at), t.id, d, '09:00', (d + time '09:00') AT TIME ZONE 'Africa/Cairo',
         (d + t.duration_days)::timestamp AT TIME ZONE 'Africa/Cairo',
         CASE WHEN random() < .1 THEN t.price_per_person + 5 END, 12, 0, 'open', t.created_at, t.created_at
  FROM tours t CROSS JOIN generate_series(-20, 19) k
  CROSS JOIN LATERAL (SELECT (current_date + k * 5 + 3)::date AS d) x;

-- Bookings, 3 of 4 for dates that are over.
CREATE TEMP TABLE s_bd AS
  SELECT row_number() OVER (PARTITION BY d.starts_at < now() ORDER BY d.id) n, d.starts_at < now() AS over,
         d.id, d.tour_id, d.starts_at, d.ends_at, coalesce(d.price_per_person, t.price_per_person) AS price
  FROM tour_dates d JOIN tours t ON t.id = d.tour_id WHERE t.status = 'published';
CREATE TEMP TABLE s_tr AS
  SELECT row_number() OVER (ORDER BY g) n, id, g > :people * .7 AS books FROM s_u WHERE g % 33 <> 0;
CREATE TEMP TABLE s_b AS
  SELECT g, random() < .75 AS over, random() AS dn, random() AS tn, 1 + (random() * 2)::int AS pax, random() AS r,
         random() * interval '50 days' AS lead
  FROM generate_series(1, :bookings) g;
CREATE INDEX ON s_bd (over, n);
CREATE INDEX ON s_tr (n);
CREATE TEMP TABLE s_new AS
  SELECT b.g, b.pax, b.r, d.id AS date_id, d.tour_id, d.price, d.ends_at, t.id AS traveler_id,
         least(now() - interval '1 hour', d.starts_at - b.lead - interval '1 day') AS ts,
         CASE WHEN b.over THEN CASE WHEN b.r < .8 THEN 'completed' WHEN b.r < .95 THEN 'cancelled' ELSE 'expired' END
              WHEN b.r < .05 AND NOT t.books THEN 'pending' WHEN b.r < .85 THEN 'accepted' ELSE 'cancelled' END AS status
  FROM s_b b
  CROSS JOIN (SELECT max(n) FILTER (WHERE over) AS past, max(n) FILTER (WHERE NOT over) AS coming FROM s_bd) m
  JOIN s_bd d ON d.over = b.over AND d.n = 1 + floor(b.dn * CASE WHEN b.over THEN m.past ELSE m.coming END)::int
  JOIN s_tr t ON t.n = 1 + floor(b.tn * (SELECT max(n) FROM s_tr))::int;
INSERT INTO bookings (id, tour_id, tour_date_id, traveler_id, number_of_travelers, unit_price,
    total_price, status, contact_name, contact_email, cancellation_terms, created_at, updated_at,
    cancelled_at, cancelled_by, completed_at, completed_by, expired_reason, penalty_percent, penalty_amount)
  SELECT pg_temp.u7(ts), tour_id, date_id, traveler_id, pax, price, price * pax, s_new.status::booking_status,
         'Contact Person', 'person@example.com',
         jsonb_build_object('policy_id', p.id, 'name', p.name, 'description', p.description, 'rules', p.rules),
         ts, ts, CASE WHEN s_new.status = 'cancelled' THEN ts + interval '1 minute' END,
         CASE WHEN s_new.status = 'cancelled' THEN 'traveler' END,
         CASE WHEN s_new.status = 'completed' THEN ends_at END, CASE WHEN s_new.status = 'completed' THEN 'system' END,
         CASE WHEN s_new.status = 'expired' THEN 'no_answer' END,
         CASE WHEN s_new.status = 'cancelled' THEN 0 END, CASE WHEN s_new.status = 'cancelled' THEN 0 END
  FROM s_new CROSS JOIN (
    SELECT id, name, description, (SELECT jsonb_agg(jsonb_build_object('min_hours_before', min_hours_before,
      'penalty_percent', penalty_percent) ORDER BY min_hours_before DESC)
      FROM cancellation_policy_rules WHERE policy_id = cancellation_policies.id) AS rules
    FROM cancellation_policies WHERE is_default) p ORDER BY ts;
UPDATE tour_dates d SET reserved_capacity = held.places, capacity = greatest(12, held.places)
  FROM (SELECT tour_date_id, sum(number_of_travelers) AS places FROM bookings
        WHERE status IN ('pending', 'accepted', 'completed') GROUP BY 1) held WHERE held.tour_date_id = d.id;
UPDATE tours t SET booking_count = c.n FROM (SELECT tour_id, count(*) AS n FROM bookings
  WHERE status IN ('accepted', 'completed') GROUP BY 1) c WHERE c.tour_id = t.id;
INSERT INTO reviews (id, booking_id, tour_id, traveler_id, rating, comment, status, created_at, updated_at, confirmed)
  SELECT pg_temp.u7(completed_at), id, tour_id, traveler_id, 3 + (random() * 2)::int,
         'A really nice day with a great guide. We would do it again.', 'visible', completed_at, completed_at, true
  FROM bookings WHERE status = 'completed' AND random() < .42;
UPDATE tours t SET average_rating = r.rating, review_count = r.n
  FROM (SELECT tour_id, round(avg(rating), 2) AS rating, count(*) AS n FROM reviews GROUP BY 1) r WHERE r.tour_id = t.id;

-- One open sign-in for each person.
INSERT INTO auth_sessions (id, user_id, auth_method, created_at, last_used_at, expires_at)
  SELECT gen_random_uuid(), id, 'password', now(), now(), now() + interval '30 days' FROM users;

-- One date with 10 places left, for the test where everybody wants them.
UPDATE tour_dates SET capacity = reserved_capacity + 10 WHERE id = (
  SELECT d.id FROM tour_dates d JOIN tours t ON t.id = d.tour_id
  WHERE t.status = 'published' AND d.starts_at > now() + interval '30 days' ORDER BY t.slug, d.starts_at LIMIT 1);
