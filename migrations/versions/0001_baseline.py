"""baseline schema

The schema as it existed before Alembic was introduced, consolidated from the
CREATE TABLE statements and ad-hoc ALTER TABLE blocks that used to live in
database.checkdb(). Fresh installs get this exact schema; existing installs
are stamped at this revision without running upgrade().

Revision ID: 0001_baseline
Revises:
Create Date: 2026-12-19

"""
from alembic import op

# revision identifiers, used by Alembic.
revision = '0001_baseline'
down_revision = None
branch_labels = None
depends_on = None


_TABLES = [
    # images
    """CREATE TABLE `images` (
        `id` varchar(50) NOT NULL,
        `image` longblob DEFAULT NULL,
        PRIMARY KEY (`id`)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    # playlists
    """CREATE TABLE `playlists` (
        `playlistId` varchar(100),
        `playlistName` varchar(100),
        `channelId` varchar(100),
        `json` longtext,
        `subscribed` int(11),
        PRIMARY KEY (`playlistId`)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    # channels (including the any-site columns)
    """CREATE TABLE `channels` (
        `channelid` varchar(100),
        `channelname` varchar(100),
        `json` longtext,
        `subscribed` int(11) DEFAULT 0,
        `source` varchar(100) DEFAULT NULL,
        `source_url` varchar(2000) DEFAULT NULL,
        `scan_state` longtext DEFAULT NULL,
        `last_scanned_at` datetime DEFAULT NULL,
        PRIMARY KEY (`channelid`)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    # pl2vid
    """CREATE TABLE `pl2vid` (
        `playlistId` varchar(100),
        `videoId` varchar(100),
        PRIMARY KEY (`playlistId`,`videoId`)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    # videos (including all columns/indexes added by later ALTER blocks)
    """CREATE TABLE `videos` (
        `id` varchar(50) COLLATE utf8mb4_bin NOT NULL,
        `channel_name` varchar(255) COLLATE utf8mb4_bin DEFAULT NULL,
        `channelId` varchar(255) DEFAULT NULL,
        `json` longtext COLLATE utf8mb4_bin DEFAULT NULL,
        `filepath` varchar(2000) COLLATE utf8mb4_bin DEFAULT NULL,
        `AddedAt` TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        `PublishedAt` TIMESTAMP DEFAULT NULL,
        `watched` int(11) DEFAULT 0,
        `timestamp` varchar(50) DEFAULT 0,
        `length` varchar(50) DEFAULT 0,
        `lastScanned` datetime DEFAULT CURRENT_TIMESTAMP,
        `isDeleted` int(11) DEFAULT 0,
        `source` varchar(100) DEFAULT 'youtube',
        `title` varchar(2000) DEFAULT NULL,
        `description` text DEFAULT NULL,
        `vcodec` varchar(50) DEFAULT NULL,
        `acodec` varchar(50) DEFAULT NULL,
        `container` varchar(50) DEFAULT NULL,
        `filesize` bigint DEFAULT NULL,
        PRIMARY KEY (`id`),
        INDEX `idx_channelId` (`channelId`),
        INDEX `idx_PublishedAt` (`PublishedAt`),
        INDEX `idx_AddedAt` (`AddedAt`),
        FULLTEXT KEY `ft_search` (`title`, `description`)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin""",
    # collections
    """CREATE TABLE `collections` (
        `id` int NOT NULL AUTO_INCREMENT,
        `name` varchar(200) COLLATE utf8mb4_bin NOT NULL,
        `is_system` tinyint(1) NOT NULL DEFAULT 0,
        `sort_key` varchar(20) NOT NULL DEFAULT 'added_desc',
        `created_at` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (`id`),
        UNIQUE KEY `uq_collection_name` (`name`)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin""",
    # collection2vid
    """CREATE TABLE `collection2vid` (
        `collection_id` int NOT NULL,
        `video_id` varchar(50) COLLATE utf8mb4_bin NOT NULL,
        `position` int NOT NULL DEFAULT 0,
        `added_at` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (`collection_id`, `video_id`),
        KEY `idx_c2v_video` (`video_id`),
        CONSTRAINT `fk_c2v_collection` FOREIGN KEY (`collection_id`)
            REFERENCES `collections` (`id`) ON DELETE CASCADE,
        CONSTRAINT `fk_c2v_video` FOREIGN KEY (`video_id`)
            REFERENCES `videos` (`id`) ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin""",
    # companion_links
    """CREATE TABLE `companion_links` (
        `reaction_id` varchar(50) COLLATE utf8mb4_bin NOT NULL,
        `server_profile_id` varchar(100) NOT NULL DEFAULT 'default',
        `jellyfin_item_id` varchar(128) NOT NULL,
        `sync_offset` double NOT NULL DEFAULT 0,
        `reaction_position` double NOT NULL DEFAULT 0,
        `synced` tinyint(1) NOT NULL DEFAULT 0,
        `created_at` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP,
        `updated_at` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
        PRIMARY KEY (`reaction_id`),
        CONSTRAINT `fk_companion_reaction` FOREIGN KEY (`reaction_id`)
            REFERENCES `videos` (`id`) ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    # IgnoreVid
    """CREATE TABLE `IgnoreVid` (
        `id` varchar(50) COLLATE utf8mb4_bin NOT NULL,
        PRIMARY KEY (`id`)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    # queue (including priority/origin/rescue columns and index)
    """CREATE TABLE `queue` (
        `id` int(11) NOT NULL AUTO_INCREMENT,
        `url` varchar(500) NOT NULL,
        `source` varchar(50) DEFAULT 'youtube',
        `channel_id` varchar(100) DEFAULT '',
        `unsave` tinyint(1) DEFAULT 0,
        `status` varchar(20) DEFAULT 'pending',
        `attempts` int(11) DEFAULT 0,
        `last_error` text DEFAULT NULL,
        `created_at` timestamp DEFAULT CURRENT_TIMESTAMP,
        `updated_at` timestamp DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
        `priority` int NOT NULL DEFAULT 0,
        `origin` varchar(30) NOT NULL DEFAULT 'ordinary',
        `rescue_session_id` char(36) DEFAULT NULL,
        `target_item_id` varchar(255) COLLATE utf8mb4_bin DEFAULT NULL,
        PRIMARY KEY (`id`),
        INDEX `idx_status` (`status`),
        INDEX `idx_queue_priority` (`status`,`priority`,`id`)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    # download_errors
    """CREATE TABLE `download_errors` (
        `id` int(11) NOT NULL AUTO_INCREMENT,
        `url` varchar(500) DEFAULT NULL,
        `error_type` varchar(50) DEFAULT NULL,
        `error_message` text DEFAULT NULL,
        `created_at` timestamp DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (`id`)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    # sentinel_scan_runs
    """CREATE TABLE `sentinel_scan_runs` (
        `id` bigint NOT NULL AUTO_INCREMENT,
        `provider` varchar(50) NOT NULL,
        `scan_type` varchar(50) NOT NULL,
        `source_type` varchar(50) NOT NULL,
        `source_id` varchar(255) NOT NULL,
        `status` varchar(20) NOT NULL DEFAULT 'running',
        `started_at` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP,
        `completed_at` timestamp NULL DEFAULT NULL,
        `items_seen` int NOT NULL DEFAULT 0,
        `requests_made` int NOT NULL DEFAULT 0,
        `error_message` text DEFAULT NULL,
        PRIMARY KEY (`id`),
        INDEX `idx_sentinel_scan_status` (`status`),
        INDEX `idx_sentinel_scan_source` (`provider`,`source_type`,`source_id`)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    # sentinel_video_state
    """CREATE TABLE `sentinel_video_state` (
        `video_id` varchar(50) COLLATE utf8mb4_bin NOT NULL,
        `provider` varchar(50) NOT NULL DEFAULT 'youtube',
        `state` varchar(40) NOT NULL DEFAULT 'available',
        `consecutive_negative_checks` int NOT NULL DEFAULT 0,
        `last_scan_id` bigint DEFAULT NULL,
        `last_checked_at` timestamp NULL DEFAULT NULL,
        `last_positive_at` timestamp NULL DEFAULT NULL,
        `last_negative_at` timestamp NULL DEFAULT NULL,
        PRIMARY KEY (`video_id`),
        INDEX `idx_sentinel_video_state` (`state`),
        CONSTRAINT `fk_sentinel_state_scan` FOREIGN KEY (`last_scan_id`)
            REFERENCES `sentinel_scan_runs` (`id`) ON DELETE SET NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    # sentinel_events (including phase-3 source columns/index)
    """CREATE TABLE `sentinel_events` (
        `id` bigint NOT NULL AUTO_INCREMENT,
        `provider` varchar(50) NOT NULL,
        `entity_type` varchar(50) NOT NULL,
        `entity_id` varchar(255) COLLATE utf8mb4_bin NOT NULL,
        `event_type` varchar(80) NOT NULL,
        `from_state` varchar(40) DEFAULT NULL,
        `to_state` varchar(40) DEFAULT NULL,
        `observed_at` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP,
        `scan_run_id` bigint DEFAULT NULL,
        `evidence_json` longtext DEFAULT NULL,
        `dedupe_key` varchar(255) COLLATE utf8mb4_bin NOT NULL,
        `source_type` varchar(50) DEFAULT NULL,
        `source_id` varchar(255) DEFAULT NULL,
        PRIMARY KEY (`id`),
        UNIQUE KEY `uq_sentinel_event_dedupe` (`dedupe_key`),
        INDEX `idx_sentinel_event_entity` (`provider`,`entity_type`,`entity_id`),
        INDEX `idx_sentinel_event_observed` (`observed_at`),
        CONSTRAINT `fk_sentinel_event_scan` FOREIGN KEY (`scan_run_id`)
            REFERENCES `sentinel_scan_runs` (`id`) ON DELETE SET NULL,
        INDEX `idx_sentinel_event_source` (`provider`,`source_type`,`source_id`)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    # sentinel_inventory_runs
    """CREATE TABLE `sentinel_inventory_runs` (
        `id` bigint NOT NULL AUTO_INCREMENT,
        `provider` varchar(50) NOT NULL DEFAULT 'youtube',
        `source_type` varchar(50) NOT NULL,
        `source_id` varchar(255) NOT NULL,
        `remote_collection_id` varchar(255) NOT NULL,
        `status` varchar(20) NOT NULL DEFAULT 'running',
        `continuation_token` varchar(500) DEFAULT NULL,
        `continuation_history_json` longtext DEFAULT NULL,
        `pages_fetched` int NOT NULL DEFAULT 0,
        `items_seen` int NOT NULL DEFAULT 0,
        `requests_made` int NOT NULL DEFAULT 0,
        `started_at` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP,
        `updated_at` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
        `completed_at` timestamp NULL DEFAULT NULL,
        `error_message` text DEFAULT NULL,
        `failure_class` varchar(40) DEFAULT NULL,
        PRIMARY KEY (`id`),
        INDEX `idx_inventory_run_source` (`provider`,`source_type`,`source_id`,`status`),
        INDEX `idx_inventory_run_completed` (`completed_at`)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    # sentinel_inventory
    """CREATE TABLE `sentinel_inventory` (
        `scan_run_id` bigint NOT NULL,
        `provider` varchar(50) NOT NULL DEFAULT 'youtube',
        `source_type` varchar(50) NOT NULL,
        `source_id` varchar(255) NOT NULL,
        `entity_id` varchar(255) COLLATE utf8mb4_bin NOT NULL,
        `position` int DEFAULT NULL,
        `remote_published_at` timestamp NULL DEFAULT NULL,
        `observed_at` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (`scan_run_id`,`entity_id`),
        INDEX `idx_inventory_source_entity` (`provider`,`source_type`,`source_id`,`entity_id`),
        CONSTRAINT `fk_inventory_run` FOREIGN KEY (`scan_run_id`)
            REFERENCES `sentinel_inventory_runs` (`id`) ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    # sentinel_archaeology_candidates
    """CREATE TABLE `sentinel_archaeology_candidates` (
        `provider` varchar(50) NOT NULL DEFAULT 'youtube',
        `source_type` varchar(50) NOT NULL DEFAULT 'channel',
        `source_id` varchar(255) NOT NULL,
        `entity_id` varchar(255) COLLATE utf8mb4_bin NOT NULL,
        `evidence_source` varchar(50) NOT NULL DEFAULT 'filmot',
        `evidence_filename` varchar(255) DEFAULT NULL,
        `wayback_status` varchar(30) NOT NULL DEFAULT 'unsearched',
        `wayback_checked_at` timestamp NULL DEFAULT NULL,
        `wayback_capture_url` varchar(2000) DEFAULT NULL,
        `wayback_capture_timestamp` varchar(14) DEFAULT NULL,
        `wayback_media_url` text DEFAULT NULL,
        `wayback_metadata_json` longtext DEFAULT NULL,
        `metadata_imported_at` timestamp NULL DEFAULT NULL,
        `recovered_at` timestamp NULL DEFAULT NULL,
        `first_discovered_at` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP,
        `last_observed_at` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (`provider`,`source_type`,`source_id`,`entity_id`),
        INDEX `idx_archaeology_entity` (`provider`,`entity_id`)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    # sentinel_sources
    """CREATE TABLE `sentinel_sources` (
        `provider` varchar(50) NOT NULL DEFAULT 'youtube',
        `source_type` varchar(50) NOT NULL,
        `source_id` varchar(255) NOT NULL,
        `availability_state` varchar(40) NOT NULL DEFAULT 'unknown',
        `consecutive_terminal_checks` int NOT NULL DEFAULT 0,
        `last_observation_scan_id` bigint DEFAULT NULL,
        `last_observed_at` timestamp NULL DEFAULT NULL,
        `risk_score` int NOT NULL DEFAULT 0,
        `risk_level` varchar(20) NOT NULL DEFAULT 'low',
        `risk_reasons_json` longtext DEFAULT NULL,
        `risk_facts_json` longtext DEFAULT NULL,
        `risk_calculated_at` timestamp NULL DEFAULT NULL,
        PRIMARY KEY (`provider`,`source_type`,`source_id`),
        INDEX `idx_sentinel_source_risk` (`risk_score`,`risk_level`),
        CONSTRAINT `fk_sentinel_source_observation_scan`
            FOREIGN KEY (`last_observation_scan_id`)
            REFERENCES `sentinel_scan_runs` (`id`) ON DELETE SET NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    # sentinel_rescue_previews
    """CREATE TABLE `sentinel_rescue_previews` (
        `id` char(36) NOT NULL,
        `provider` varchar(50) NOT NULL DEFAULT 'youtube',
        `source_type` varchar(50) NOT NULL,
        `source_id` varchar(255) NOT NULL,
        `inventory_run_id` bigint NOT NULL,
        `request_json` longtext NOT NULL,
        `summary_json` longtext NOT NULL,
        `created_at` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (`id`),
        INDEX `idx_rescue_preview_source` (`provider`,`source_type`,`source_id`,`created_at`),
        CONSTRAINT `fk_rescue_preview_inventory_run`
            FOREIGN KEY (`inventory_run_id`)
            REFERENCES `sentinel_inventory_runs` (`id`) ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    # sentinel_rescue_preview_items
    """CREATE TABLE `sentinel_rescue_preview_items` (
        `preview_id` char(36) NOT NULL,
        `entity_id` varchar(255) COLLATE utf8mb4_bin NOT NULL,
        `rank_order` int NOT NULL,
        `remote_published_at` timestamp NULL DEFAULT NULL,
        `estimated_duration_seconds` int DEFAULT NULL,
        `estimated_bytes_low` bigint NOT NULL,
        `estimated_bytes_high` bigint NOT NULL,
        `estimate_basis` varchar(80) NOT NULL,
        PRIMARY KEY (`preview_id`,`entity_id`),
        INDEX `idx_rescue_preview_rank` (`preview_id`,`rank_order`),
        CONSTRAINT `fk_rescue_preview_item_preview`
            FOREIGN KEY (`preview_id`)
            REFERENCES `sentinel_rescue_previews` (`id`) ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    # rescue_sessions
    """CREATE TABLE `rescue_sessions` (
        `id` char(36) NOT NULL,
        `preview_id` char(36) NOT NULL,
        `provider` varchar(50) NOT NULL DEFAULT 'youtube',
        `source_type` varchar(50) NOT NULL,
        `source_id` varchar(255) NOT NULL,
        `status` varchar(20) NOT NULL DEFAULT 'active',
        `max_videos` int NOT NULL,
        `max_bytes` bigint DEFAULT NULL,
        `selected_count` int NOT NULL,
        `estimated_bytes_low` bigint NOT NULL,
        `estimated_bytes_high` bigint NOT NULL,
        `download_delay_seconds` int NOT NULL DEFAULT 30,
        `stop_failure_threshold` int NOT NULL DEFAULT 3,
        `consecutive_blocking_failures` int NOT NULL DEFAULT 0,
        `created_at` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP,
        `started_at` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP,
        `updated_at` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
        `completed_at` timestamp NULL DEFAULT NULL,
        PRIMARY KEY (`id`),
        UNIQUE KEY `uq_rescue_session_preview` (`preview_id`),
        INDEX `idx_rescue_session_status` (`status`,`created_at`),
        CONSTRAINT `fk_rescue_session_preview` FOREIGN KEY (`preview_id`)
            REFERENCES `sentinel_rescue_previews` (`id`) ON DELETE RESTRICT
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    # rescue_items
    """CREATE TABLE `rescue_items` (
        `session_id` char(36) NOT NULL,
        `entity_id` varchar(255) COLLATE utf8mb4_bin NOT NULL,
        `rank_order` int NOT NULL,
        `queue_id` int DEFAULT NULL,
        `status` varchar(20) NOT NULL DEFAULT 'pending',
        `estimated_bytes_low` bigint NOT NULL,
        `estimated_bytes_high` bigint NOT NULL,
        `last_error` text DEFAULT NULL,
        `created_at` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP,
        `updated_at` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
        PRIMARY KEY (`session_id`,`entity_id`),
        INDEX `idx_rescue_item_status` (`session_id`,`status`,`rank_order`),
        INDEX `idx_rescue_item_queue` (`queue_id`),
        CONSTRAINT `fk_rescue_item_session` FOREIGN KEY (`session_id`)
            REFERENCES `rescue_sessions` (`id`) ON DELETE CASCADE,
        CONSTRAINT `fk_rescue_item_queue` FOREIGN KEY (`queue_id`)
            REFERENCES `queue` (`id`) ON DELETE SET NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    # sponsorblock_fetch
    """CREATE TABLE `sponsorblock_fetch` (
        `video_id` varchar(50) COLLATE utf8mb4_bin NOT NULL,
        `status` varchar(10) NOT NULL,
        `fetched_at` timestamp NULL DEFAULT NULL,
        `attempted_at` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (`video_id`),
        CONSTRAINT `fk_sbfetch_video` FOREIGN KEY (`video_id`)
            REFERENCES `videos` (`id`) ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin""",
    # skip_segments
    """CREATE TABLE `skip_segments` (
        `video_id` varchar(50) COLLATE utf8mb4_bin NOT NULL,
        `uuid` varchar(80) COLLATE utf8mb4_bin NOT NULL,
        `category` varchar(40) NOT NULL,
        `action_type` varchar(20) NOT NULL,
        `start_s` double NOT NULL,
        `end_s` double NOT NULL,
        `votes` int NOT NULL DEFAULT 0,
        `description` varchar(500) DEFAULT NULL,
        PRIMARY KEY (`video_id`, `uuid`),
        CONSTRAINT `fk_skipseg_video` FOREIGN KEY (`video_id`)
            REFERENCES `videos` (`id`) ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin""",
    # watched_subreddits
    """CREATE TABLE `watched_subreddits` (
        `name` varchar(100) NOT NULL,
        `last_seen_utc` double DEFAULT NULL,
        `last_scanned_at` datetime DEFAULT NULL,
        `added_at` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (`name`)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
]


def upgrade():
    for ddl in _TABLES:
        op.execute(ddl)
    # Seed the pinned system collections (INSERT IGNORE semantics).
    op.execute(
        "INSERT IGNORE INTO collections (id, name, is_system) "
        "VALUES (1, 'Watch Later', 1), (2, 'Favorites', 1)"
    )


def downgrade():
    for table in reversed([
        'watched_subreddits', 'skip_segments', 'sponsorblock_fetch',
        'rescue_items', 'rescue_sessions',
        'sentinel_rescue_preview_items', 'sentinel_rescue_previews',
        'sentinel_sources', 'sentinel_archaeology_candidates',
        'sentinel_inventory', 'sentinel_inventory_runs',
        'sentinel_events', 'sentinel_video_state', 'sentinel_scan_runs',
        'download_errors', 'queue', 'IgnoreVid', 'companion_links',
        'collection2vid', 'collections', 'videos', 'pl2vid',
        'channels', 'playlists', 'images',
    ]):
        op.execute("DROP TABLE `%s`" % table)
