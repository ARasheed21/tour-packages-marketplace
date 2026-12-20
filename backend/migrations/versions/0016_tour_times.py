"""booking fixes B2: tours get a time zone, dates a start time and real start/end instants

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-20 19:00:00
"""

import json
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from uuid6 import uuid7

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_REQUIRED_BEFORE = (
    "short_description",
    "description",
    "category_id",
    "destination_id",
    "duration_days",
    "price_per_person",
    "max_group_size",
    "meeting_point",
)
_REQUIRED_AFTER = (*_REQUIRED_BEFORE, "time_zone")

# Countries with exactly one time zone: the output of scripts/zone_by_country.py, inlined so
# this migration never changes with the installed tzdata. Other countries' tours get UTC, and
# the website asks the provider to check it.
# tzdata 2026f
_ZONE_BY_COUNTRY: tuple[tuple[str, str], ...] = (
    ("AD", "Europe/Andorra"),
    ("AE", "Asia/Dubai"),
    ("AF", "Asia/Kabul"),
    ("AG", "America/Antigua"),
    ("AI", "America/Anguilla"),
    ("AL", "Europe/Tirane"),
    ("AM", "Asia/Yerevan"),
    ("AO", "Africa/Luanda"),
    ("AS", "Pacific/Pago_Pago"),
    ("AT", "Europe/Vienna"),
    ("AW", "America/Aruba"),
    ("AX", "Europe/Mariehamn"),
    ("AZ", "Asia/Baku"),
    ("BA", "Europe/Sarajevo"),
    ("BB", "America/Barbados"),
    ("BD", "Asia/Dhaka"),
    ("BE", "Europe/Brussels"),
    ("BF", "Africa/Ouagadougou"),
    ("BG", "Europe/Sofia"),
    ("BH", "Asia/Bahrain"),
    ("BI", "Africa/Bujumbura"),
    ("BJ", "Africa/Porto-Novo"),
    ("BL", "America/St_Barthelemy"),
    ("BM", "Atlantic/Bermuda"),
    ("BN", "Asia/Brunei"),
    ("BO", "America/La_Paz"),
    ("BQ", "America/Kralendijk"),
    ("BS", "America/Nassau"),
    ("BT", "Asia/Thimphu"),
    ("BW", "Africa/Gaborone"),
    ("BY", "Europe/Minsk"),
    ("BZ", "America/Belize"),
    ("CC", "Indian/Cocos"),
    ("CF", "Africa/Bangui"),
    ("CG", "Africa/Brazzaville"),
    ("CH", "Europe/Zurich"),
    ("CI", "Africa/Abidjan"),
    ("CK", "Pacific/Rarotonga"),
    ("CM", "Africa/Douala"),
    ("CO", "America/Bogota"),
    ("CR", "America/Costa_Rica"),
    ("CU", "America/Havana"),
    ("CV", "Atlantic/Cape_Verde"),
    ("CW", "America/Curacao"),
    ("CX", "Indian/Christmas"),
    ("CZ", "Europe/Prague"),
    ("DJ", "Africa/Djibouti"),
    ("DK", "Europe/Copenhagen"),
    ("DM", "America/Dominica"),
    ("DO", "America/Santo_Domingo"),
    ("DZ", "Africa/Algiers"),
    ("EE", "Europe/Tallinn"),
    ("EG", "Africa/Cairo"),
    ("EH", "Africa/El_Aaiun"),
    ("ER", "Africa/Asmara"),
    ("ET", "Africa/Addis_Ababa"),
    ("FI", "Europe/Helsinki"),
    ("FJ", "Pacific/Fiji"),
    ("FK", "Atlantic/Stanley"),
    ("FO", "Atlantic/Faroe"),
    ("FR", "Europe/Paris"),
    ("GA", "Africa/Libreville"),
    ("GB", "Europe/London"),
    ("GD", "America/Grenada"),
    ("GE", "Asia/Tbilisi"),
    ("GF", "America/Cayenne"),
    ("GG", "Europe/Guernsey"),
    ("GH", "Africa/Accra"),
    ("GI", "Europe/Gibraltar"),
    ("GM", "Africa/Banjul"),
    ("GN", "Africa/Conakry"),
    ("GP", "America/Guadeloupe"),
    ("GQ", "Africa/Malabo"),
    ("GR", "Europe/Athens"),
    ("GS", "Atlantic/South_Georgia"),
    ("GT", "America/Guatemala"),
    ("GU", "Pacific/Guam"),
    ("GW", "Africa/Bissau"),
    ("GY", "America/Guyana"),
    ("HK", "Asia/Hong_Kong"),
    ("HN", "America/Tegucigalpa"),
    ("HR", "Europe/Zagreb"),
    ("HT", "America/Port-au-Prince"),
    ("HU", "Europe/Budapest"),
    ("IE", "Europe/Dublin"),
    ("IL", "Asia/Jerusalem"),
    ("IM", "Europe/Isle_of_Man"),
    ("IN", "Asia/Kolkata"),
    ("IO", "Indian/Chagos"),
    ("IQ", "Asia/Baghdad"),
    ("IR", "Asia/Tehran"),
    ("IS", "Atlantic/Reykjavik"),
    ("IT", "Europe/Rome"),
    ("JE", "Europe/Jersey"),
    ("JM", "America/Jamaica"),
    ("JO", "Asia/Amman"),
    ("JP", "Asia/Tokyo"),
    ("KE", "Africa/Nairobi"),
    ("KG", "Asia/Bishkek"),
    ("KH", "Asia/Phnom_Penh"),
    ("KM", "Indian/Comoro"),
    ("KN", "America/St_Kitts"),
    ("KP", "Asia/Pyongyang"),
    ("KR", "Asia/Seoul"),
    ("KW", "Asia/Kuwait"),
    ("KY", "America/Cayman"),
    ("LA", "Asia/Vientiane"),
    ("LB", "Asia/Beirut"),
    ("LC", "America/St_Lucia"),
    ("LI", "Europe/Vaduz"),
    ("LK", "Asia/Colombo"),
    ("LR", "Africa/Monrovia"),
    ("LS", "Africa/Maseru"),
    ("LT", "Europe/Vilnius"),
    ("LU", "Europe/Luxembourg"),
    ("LV", "Europe/Riga"),
    ("LY", "Africa/Tripoli"),
    ("MA", "Africa/Casablanca"),
    ("MC", "Europe/Monaco"),
    ("MD", "Europe/Chisinau"),
    ("ME", "Europe/Podgorica"),
    ("MF", "America/Marigot"),
    ("MG", "Indian/Antananarivo"),
    ("MK", "Europe/Skopje"),
    ("ML", "Africa/Bamako"),
    ("MM", "Asia/Yangon"),
    ("MO", "Asia/Macau"),
    ("MP", "Pacific/Saipan"),
    ("MQ", "America/Martinique"),
    ("MR", "Africa/Nouakchott"),
    ("MS", "America/Montserrat"),
    ("MT", "Europe/Malta"),
    ("MU", "Indian/Mauritius"),
    ("MV", "Indian/Maldives"),
    ("MW", "Africa/Blantyre"),
    ("MZ", "Africa/Maputo"),
    ("NA", "Africa/Windhoek"),
    ("NC", "Pacific/Noumea"),
    ("NE", "Africa/Niamey"),
    ("NF", "Pacific/Norfolk"),
    ("NG", "Africa/Lagos"),
    ("NI", "America/Managua"),
    ("NL", "Europe/Amsterdam"),
    ("NO", "Europe/Oslo"),
    ("NP", "Asia/Kathmandu"),
    ("NR", "Pacific/Nauru"),
    ("NU", "Pacific/Niue"),
    ("OM", "Asia/Muscat"),
    ("PA", "America/Panama"),
    ("PE", "America/Lima"),
    ("PH", "Asia/Manila"),
    ("PK", "Asia/Karachi"),
    ("PL", "Europe/Warsaw"),
    ("PM", "America/Miquelon"),
    ("PN", "Pacific/Pitcairn"),
    ("PR", "America/Puerto_Rico"),
    ("PW", "Pacific/Palau"),
    ("PY", "America/Asuncion"),
    ("QA", "Asia/Qatar"),
    ("RE", "Indian/Reunion"),
    ("RO", "Europe/Bucharest"),
    ("RS", "Europe/Belgrade"),
    ("RW", "Africa/Kigali"),
    ("SA", "Asia/Riyadh"),
    ("SB", "Pacific/Guadalcanal"),
    ("SC", "Indian/Mahe"),
    ("SD", "Africa/Khartoum"),
    ("SE", "Europe/Stockholm"),
    ("SG", "Asia/Singapore"),
    ("SH", "Atlantic/St_Helena"),
    ("SI", "Europe/Ljubljana"),
    ("SJ", "Arctic/Longyearbyen"),
    ("SK", "Europe/Bratislava"),
    ("SL", "Africa/Freetown"),
    ("SM", "Europe/San_Marino"),
    ("SN", "Africa/Dakar"),
    ("SO", "Africa/Mogadishu"),
    ("SR", "America/Paramaribo"),
    ("SS", "Africa/Juba"),
    ("ST", "Africa/Sao_Tome"),
    ("SV", "America/El_Salvador"),
    ("SX", "America/Lower_Princes"),
    ("SY", "Asia/Damascus"),
    ("SZ", "Africa/Mbabane"),
    ("TC", "America/Grand_Turk"),
    ("TD", "Africa/Ndjamena"),
    ("TF", "Indian/Kerguelen"),
    ("TG", "Africa/Lome"),
    ("TH", "Asia/Bangkok"),
    ("TJ", "Asia/Dushanbe"),
    ("TK", "Pacific/Fakaofo"),
    ("TL", "Asia/Dili"),
    ("TM", "Asia/Ashgabat"),
    ("TN", "Africa/Tunis"),
    ("TO", "Pacific/Tongatapu"),
    ("TR", "Europe/Istanbul"),
    ("TT", "America/Port_of_Spain"),
    ("TV", "Pacific/Funafuti"),
    ("TW", "Asia/Taipei"),
    ("TZ", "Africa/Dar_es_Salaam"),
    ("UG", "Africa/Kampala"),
    ("UY", "America/Montevideo"),
    ("VA", "Europe/Vatican"),
    ("VC", "America/St_Vincent"),
    ("VE", "America/Caracas"),
    ("VG", "America/Tortola"),
    ("VI", "America/St_Thomas"),
    ("VN", "Asia/Ho_Chi_Minh"),
    ("VU", "Pacific/Efate"),
    ("WF", "Pacific/Wallis"),
    ("WS", "Pacific/Apia"),
    ("YE", "Asia/Aden"),
    ("YT", "Indian/Mayotte"),
    ("ZA", "Africa/Johannesburg"),
    ("ZM", "Africa/Lusaka"),
    ("ZW", "Africa/Harare"),
)


def _complete_for_review(columns: tuple[str, ...]) -> str:
    return (
        "status NOT IN ('pending_review', 'published') OR ("
        + " AND ".join(f"{column} IS NOT NULL" for column in columns)
        + ")"
    )


def upgrade() -> None:
    op.add_column("tours", sa.Column("time_zone", sa.String(64), nullable=True))
    op.add_column("tours", sa.Column("default_start_time", sa.Time(), nullable=True))
    op.add_column("tour_dates", sa.Column("start_time", sa.Time(), nullable=True))
    op.add_column("tour_dates", sa.Column("starts_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("tour_dates", sa.Column("ends_at", sa.DateTime(timezone=True), nullable=True))
    conn = op.get_bind()

    # 1. Every tour gets a zone (from its destination's country, else UTC) and starts at 09:00.
    values = ", ".join(f"('{country}', '{zone}')" for country, zone in _ZONE_BY_COUNTRY)
    tours = conn.execute(
        sa.text(f"""
            UPDATE tours AS t
            SET time_zone = coalesce(m.zone, 'UTC'), default_start_time = '09:00'
            FROM tours AS t2
            LEFT JOIN destinations AS d ON d.id = t2.destination_id
            LEFT JOIN (VALUES {values}) AS m (country, zone) ON m.country = d.country_code
            WHERE t2.id = t.id
            RETURNING t.id, t.time_zone
        """)
    ).all()
    if tours:
        # New entries, never edits: the audit log is append-only. The seal job chains them.
        conn.execute(
            sa.text("""
                INSERT INTO audit_events (id, actor_id, actor_type, action, entity_type,
                                          entity_id, changes, reason)
                VALUES (:id, NULL, 'system', 'tour.updated', 'tour', :entity,
                        CAST(:changes AS jsonb), 'migration_tour_times')
            """),
            [
                {
                    "id": uuid7(),
                    "entity": tour_id,
                    "changes": json.dumps(
                        {"time_zone": [None, zone], "default_start_time": [None, "09:00"]}
                    ),
                }
                for tour_id, zone in tours
            ],
        )
    utc = sum(1 for _, zone in tours if zone == "UTC")
    print(f"0016: {len(tours)} tours got a time zone ({utc} of them UTC)")

    # 2. Every date starts at 09:00 local; it ends at local midnight after its last day.
    dates = conn.execute(
        sa.text("""
            UPDATE tour_dates AS d
            SET start_time = '09:00',
                starts_at = (d.date + time '09:00') AT TIME ZONE t.time_zone,
                ends_at = (d.date + coalesce(t.duration_days, 1))::timestamp
                          AT TIME ZONE t.time_zone
            FROM tours AS t
            WHERE t.id = d.tour_id
        """)
    ).rowcount
    print(f"0016: {dates} tour dates got a start time")

    # 3. Who loses time to cancel: deadlines used to count from 00:00 UTC of the date.
    earlier = conn.execute(
        sa.text("""
            SELECT count(*) FROM bookings AS b
            JOIN tour_dates AS d ON d.id = b.tour_date_id
            WHERE b.status = 'accepted' AND d.starts_at > now()
              AND d.starts_at < d.date::timestamp AT TIME ZONE 'UTC'
        """)
    ).scalar_one()
    print(f"0016: {earlier} accepted bookings now have an earlier cancellation deadline")

    op.alter_column("tour_dates", "start_time", nullable=False)
    op.alter_column("tour_dates", "starts_at", nullable=False)
    op.alter_column("tour_dates", "ends_at", nullable=False)
    op.create_index("ix_tour_dates_starts_at", "tour_dates", ["starts_at"])
    op.drop_constraint(op.f("ck_tours_complete_for_review"), "tours", type_="check")
    op.create_check_constraint(
        op.f("ck_tours_complete_for_review"), "tours", _complete_for_review(_REQUIRED_AFTER)
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_tours_complete_for_review"), "tours", type_="check")
    op.create_check_constraint(
        op.f("ck_tours_complete_for_review"), "tours", _complete_for_review(_REQUIRED_BEFORE)
    )
    op.drop_index("ix_tour_dates_starts_at", table_name="tour_dates")
    op.drop_column("tour_dates", "ends_at")
    op.drop_column("tour_dates", "starts_at")
    op.drop_column("tour_dates", "start_time")
    op.drop_column("tours", "default_start_time")
    op.drop_column("tours", "time_zone")
