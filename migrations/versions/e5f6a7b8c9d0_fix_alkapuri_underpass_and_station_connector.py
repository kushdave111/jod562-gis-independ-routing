"""fix alkapuri underpass and station connector

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-10-20 11:45:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e5f6a7b8c9d0"
down_revision: str | Sequence[str] | None = "d4e5f6a7b8c9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Ensure underpass tubes are classified as level -1 tunnels
    op.execute(
        """
        UPDATE road_networks
        SET vertical_level = -1.0,
            tunnel = 'yes',
            bridge = 'F'
        WHERE road_id IN ('1036389', '1009130')
           OR id IN (10636646, 10636725);
        """
    )

    # 2. Ensure western approach ramp connects to ground (level 0.0, no bridge)
    op.execute(
        """
        UPDATE road_networks
        SET vertical_level = 0.0,
            bridge = 'no'
        WHERE road_id = '1008271'
           OR id = 10636043;
        """
    )

    # 3. Insert direct bidirectional connector road from underpass exit to Station Road (if not present)
    op.execute(
        """
        INSERT INTO road_networks (
            state_code,
            road_id,
            road_name,
            road_class,
            oneway,
            max_speed_kmh,
            max_speed_car_kmh,
            max_speed_motorcycle_kmh,
            vertical_level,
            surface,
            bridge,
            tunnel,
            toll,
            lane_count,
            access,
            max_speed_walk_kmh,
            max_speed_bicycle_kmh,
            geom,
            status,
            created_by,
            updated_by
        )
        SELECT
            'GJ',
            'conn_alkapuri_station_01',
            'Alkapuri Underpass Station Connector',
            'tertiary',
            'B',
            40,
            40,
            40,
            0.0,
            'asphalt',
            'no',
            'no',
            'no',
            1,
            'public',
            5,
            15,
            ST_SetSRID(ST_GeomFromText('MULTILINESTRING((73.1859356 22.3156106, 73.1847111 22.3153949, 73.1835 22.3142, 73.1825802 22.313252))'), 4326),
            'active',
            'migration',
            'migration'
        WHERE NOT EXISTS (
            SELECT 1 FROM road_networks WHERE road_id = 'conn_alkapuri_station_01'
        );
        """
    )

    # 4. Update Ved Transcube Plaza entrance to Station Road passenger entrance
    op.execute(
        """
        UPDATE points_of_interest
        SET latitude = 22.3135003,
            longitude = 73.1825000,
            geom = ST_SetSRID(ST_MakePoint(73.1825000, 22.3135003), 4326)
        WHERE id IN (2604, 10352, 10917)
           OR place_name ILIKE '%transcube%';
        """
    )


def downgrade() -> None:
    # 1. Remove inserted connector road
    op.execute(
        """
        DELETE FROM road_networks
        WHERE road_id = 'conn_alkapuri_station_01';
        """
    )

    # 2. Revert underpass vertical level and tunnel attributes if rolling back
    op.execute(
        """
        UPDATE road_networks
        SET vertical_level = 0.0,
            tunnel = 'no'
        WHERE road_id IN ('1036389', '1009130')
           OR id IN (10636646, 10636725);
        """
    )

    # 3. Revert western approach ramp
    op.execute(
        """
        UPDATE road_networks
        SET vertical_level = 1.0,
            bridge = 'T'
        WHERE road_id = '1008271'
           OR id = 10636043;
        """
    )

    # 4. Revert POI coordinates back to original location
    op.execute(
        """
        UPDATE points_of_interest
        SET latitude = 22.3135003,
            longitude = 73.1812848,
            geom = ST_SetSRID(ST_MakePoint(73.1812848, 22.3135003), 4326)
        WHERE id IN (2604, 10352, 10917)
           OR place_name ILIKE '%transcube%';
        """
    )
