"""
Database migrations for the OmniTrackr API.
Handles schema migrations and table creation.
"""
from sqlalchemy import inspect, text

from . import database, models
from .database import engine


MEDIA_TABLES = {
    "movies": models.Movie, "tv_shows": models.TVShow, "anime": models.Anime,
    "video_games": models.VideoGame, "music": models.Music, "books": models.Book,
}


class MigrationIntegrityError(RuntimeError):
    """An ambiguous or interrupted schema upgrade needs explicit recovery."""


def _restore_interrupted_sqlite_review_tables():
    """Restore the original table only for the prior rebuild's empty destination."""
    if engine.dialect.name != "sqlite":
        return
    tables = set(inspect(engine).get_table_names())
    candidates = [table for table in MEDIA_TABLES if table + "_old" in tables]
    if not candidates:
        return
    with engine.connect() as conn:
        try:
            # sqlite3's legacy transaction mode does not begin transactions for
            # DDL. An explicit transaction makes the drop/rename recoverable.
            conn.exec_driver_sql("BEGIN IMMEDIATE")
            for table in candidates:
                old = table + "_old"
                if table not in tables:
                    raise MigrationIntegrityError(f"Cannot safely restore {old}: its replacement is missing")
                inspector = inspect(conn)
                source = {column["name"]: column for column in inspector.get_columns(old)}
                target = {column["name"]: column for column in inspector.get_columns(table)}
                expected = set(MEDIA_TABLES[table].__table__.columns.keys())
                # The interrupted rebuild predates nullable added-at tracking.
                # Restore its complete source first; the normal column upgrade
                # below then leaves those historical dates unknown.
                required = expected - {"added_at"}
                recognized = (
                    required <= source.keys()
                    and set(target) - {"added_at"} in (required, required - {"review_public"})
                    and all(
                        "added_at" not in columns
                        or (columns["added_at"]["nullable"]
                            and str(columns["added_at"]["type"]).upper() in {"DATETIME", "TIMESTAMP"})
                        for columns in (source, target)
                    )
                    and "TEXT" not in str(source["review"]["type"]).upper()
                    and "TEXT" in str(target["review"]["type"]).upper()
                )
                if not recognized:
                    raise MigrationIntegrityError(f"Cannot safely restore {old}: unrecognized interrupted schema")
                if conn.exec_driver_sql(f'SELECT 1 FROM "{table}" LIMIT 1').first() is not None:
                    raise MigrationIntegrityError(f"Cannot safely restore {old}: replacement {table} has rows; ownership and ID conflicts require explicit recovery")
                if conn.exec_driver_sql("SELECT 1 FROM sqlite_schema WHERE type='trigger' AND tbl_name=? LIMIT 1", (table,)).first():
                    raise MigrationIntegrityError(f"Cannot safely restore {old}: replacement {table} has triggers")
                conn.exec_driver_sql(f'DROP TABLE "{table}"')
                # SQLite updates inbound FK and trigger references that the
                # original rename had redirected to the *_old table.
                conn.exec_driver_sql(f'ALTER TABLE "{old}" RENAME TO "{table}"')
            conn.commit()
        except Exception as exc:
            conn.rollback()
            if isinstance(exc, MigrationIntegrityError):
                raise
            raise MigrationIntegrityError("Interrupted media-table restoration rolled back") from exc
    for table in candidates:
        print(f"Restored {table} from an interrupted review migration")


def _migrate_legacy_tv_columns():
    inspector = inspect(engine)
    if not inspector.has_table("tv_shows"):
        return
    columns = {column["name"] for column in inspector.get_columns("tv_shows")}
    if not {"creator", "year_started"} <= columns:
        return
    with engine.connect() as conn:
        try:
            if engine.dialect.name == "sqlite":
                conn.exec_driver_sql("BEGIN IMMEDIATE")
            if "year" in columns:
                raise MigrationIntegrityError("Legacy TV table contains both year and year_started; explicit recovery is required")
            if "user_id" not in columns:
                if conn.execute(text("SELECT 1 FROM tv_shows LIMIT 1")).first() is not None:
                    raise MigrationIntegrityError("Legacy TV rows have no user_id; explicit ownership assignment is required")
                conn.execute(text("ALTER TABLE tv_shows ADD COLUMN user_id INTEGER NOT NULL REFERENCES users(id)"))
                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_tv_shows_user_id ON tv_shows(user_id)"))
            # Renaming one column preserves every other column, FK, index,
            # privacy flag and nullable value instead of copying a short list.
            conn.execute(text("ALTER TABLE tv_shows RENAME COLUMN year_started TO year"))
            conn.commit()
        except Exception as exc:
            conn.rollback()
            if isinstance(exc, MigrationIntegrityError):
                raise
            raise MigrationIntegrityError("Legacy TV column migration rolled back") from exc
    print("Renamed legacy tv_shows.year_started to year")


def _migrate_review_column_types():
    # SQLite VARCHAR and TEXT both have TEXT affinity, with no VARCHAR length
    # restriction. Rebuilding a legacy table changes no storage behavior and
    # risks losing columns, indexes and references, so leave it intact.
    if engine.dialect.name == "sqlite":
        return
    for table in MEDIA_TABLES:
        inspector = inspect(engine)
        if not inspector.has_table(table):
            continue
        review = next((column for column in inspector.get_columns(table) if column["name"] == "review"), None)
        if review and "TEXT" not in str(review["type"]).upper():
            with engine.begin() as conn:
                conn.execute(text(f'ALTER TABLE "{table}" ALTER COLUMN review TYPE TEXT'))
            print(f"Migrated {table}.review to TEXT")


def run_migrations():
    """Run all database migrations."""
    try:
        _restore_interrupted_sqlite_review_tables()
        _migrate_legacy_tv_columns()
        inspector = inspect(engine)

        if inspector.has_table("users"):
            user_columns = {col["name"] for col in inspector.get_columns("users")}
            if "is_verified" not in user_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE users ADD COLUMN is_verified BOOLEAN DEFAULT FALSE"))
                    conn.commit()
                    print("Added is_verified column to users table")
            if "verification_token" not in user_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE users ADD COLUMN verification_token VARCHAR"))
                    conn.commit()
                    print("Added verification_token column to users table")
            if "reset_token" not in user_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE users ADD COLUMN reset_token VARCHAR"))
                    conn.commit()
                    print("Added reset_token column to users table")
            if "reset_token_expires" not in user_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE users ADD COLUMN reset_token_expires TIMESTAMP"))
                    conn.commit()
                    print("Added reset_token_expires column to users table")
            if "created_at" not in user_columns:
                with engine.connect() as conn:
                    if database.DATABASE_URL.startswith("sqlite"):
                        conn.execute(text("ALTER TABLE users ADD COLUMN created_at TIMESTAMP"))
                        conn.execute(text("UPDATE users SET created_at = CURRENT_TIMESTAMP WHERE created_at IS NULL"))
                    else:
                        conn.execute(text("ALTER TABLE users ADD COLUMN created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP"))
                    conn.commit()
                    print("Added created_at column to users table")
            if "deactivated_at" not in user_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE users ADD COLUMN deactivated_at TIMESTAMP"))
                    conn.commit()
                    print("Added deactivated_at column to users table")
            if "movies_private" not in user_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE users ADD COLUMN movies_private BOOLEAN DEFAULT FALSE"))
                    conn.commit()
                    print("Added movies_private column to users table")
            if "tv_shows_private" not in user_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE users ADD COLUMN tv_shows_private BOOLEAN DEFAULT FALSE"))
                    conn.commit()
                    print("Added tv_shows_private column to users table")
            if "anime_private" not in user_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE users ADD COLUMN anime_private BOOLEAN DEFAULT FALSE"))
                    conn.commit()
                    print("Added anime_private column to users table")
            if "video_games_private" not in user_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE users ADD COLUMN video_games_private BOOLEAN DEFAULT FALSE"))
                    conn.commit()
                    print("Added video_games_private column to users table")
            if "statistics_private" not in user_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE users ADD COLUMN statistics_private BOOLEAN DEFAULT FALSE"))
                    conn.commit()
                    print("Added statistics_private column to users table")
            if "reviews_public" not in user_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE users ADD COLUMN reviews_public BOOLEAN DEFAULT FALSE"))
                    conn.commit()
                    print("Added reviews_public column to users table")
            if "movies_visible" not in user_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE users ADD COLUMN movies_visible BOOLEAN DEFAULT TRUE"))
                    conn.commit()
                    print("Added movies_visible column to users table")
            if "tv_shows_visible" not in user_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE users ADD COLUMN tv_shows_visible BOOLEAN DEFAULT TRUE"))
                    conn.commit()
                    print("Added tv_shows_visible column to users table")
            if "anime_visible" not in user_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE users ADD COLUMN anime_visible BOOLEAN DEFAULT TRUE"))
                    conn.commit()
                    print("Added anime_visible column to users table")
            if "video_games_visible" not in user_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE users ADD COLUMN video_games_visible BOOLEAN DEFAULT TRUE"))
                    conn.commit()
                    print("Added video_games_visible column to users table")
            if "music_private" not in user_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE users ADD COLUMN music_private BOOLEAN DEFAULT FALSE"))
                    conn.commit()
                    print("Added music_private column to users table")
            if "books_private" not in user_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE users ADD COLUMN books_private BOOLEAN DEFAULT FALSE"))
                    conn.commit()
                    print("Added books_private column to users table")
            if "music_visible" not in user_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE users ADD COLUMN music_visible BOOLEAN DEFAULT TRUE"))
                    conn.commit()
                    print("Added music_visible column to users table")
            if "books_visible" not in user_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE users ADD COLUMN books_visible BOOLEAN DEFAULT TRUE"))
                    conn.commit()
                    print("Added books_visible column to users table")
            if "manga_private" not in user_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE users ADD COLUMN manga_private BOOLEAN NOT NULL DEFAULT FALSE"))
                    conn.commit()
                    print("Added manga_private column to users table")
            if "manga_visible" not in user_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE users ADD COLUMN manga_visible BOOLEAN NOT NULL DEFAULT TRUE"))
                    conn.commit()
                    print("Added manga_visible column to users table")
            if "podcasts_private" not in user_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE users ADD COLUMN podcasts_private BOOLEAN NOT NULL DEFAULT FALSE"))
                    conn.commit()
                    print("Added podcasts_private column to users table")
            if "podcasts_visible" not in user_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE users ADD COLUMN podcasts_visible BOOLEAN NOT NULL DEFAULT TRUE"))
                    conn.commit()
                    print("Added podcasts_visible column to users table")
            if "audiobooks_private" not in user_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE users ADD COLUMN audiobooks_private BOOLEAN NOT NULL DEFAULT FALSE"))
                    conn.commit()
                    print("Added audiobooks_private column to users table")
            if "audiobooks_visible" not in user_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE users ADD COLUMN audiobooks_visible BOOLEAN NOT NULL DEFAULT TRUE"))
                    conn.commit()
                    print("Added audiobooks_visible column to users table")
            if "profile_picture_url" not in user_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE users ADD COLUMN profile_picture_url VARCHAR"))
                    conn.commit()
                    print("Added profile_picture_url column to users table")
            if "profile_picture_data" not in user_columns:
                with engine.connect() as conn:
                    if database.DATABASE_URL.startswith("postgresql"):
                        conn.execute(text("ALTER TABLE users ADD COLUMN profile_picture_data BYTEA"))
                    else:
                        conn.execute(text("ALTER TABLE users ADD COLUMN profile_picture_data BLOB"))
                    conn.commit()
                    print("Added profile_picture_data column to users table")
            if "profile_picture_mime_type" not in user_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE users ADD COLUMN profile_picture_mime_type VARCHAR"))
                    conn.commit()
                    print("Added profile_picture_mime_type column to users table")
            if "failed_login_attempts" not in user_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE users ADD COLUMN failed_login_attempts INTEGER DEFAULT 0"))
                    conn.commit()
                    print("Added failed_login_attempts column to users table")
            if "locked_until" not in user_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE users ADD COLUMN locked_until TIMESTAMP"))
                    conn.commit()
                    print("Added locked_until column to users table")
            if "last_login_at" not in user_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE users ADD COLUMN last_login_at TIMESTAMP"))
                    conn.commit()
                    print("Added last_login_at column to users table")
            if "login_count" not in user_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE users ADD COLUMN login_count INTEGER DEFAULT 0"))
                    conn.execute(text("UPDATE users SET login_count = 0 WHERE login_count IS NULL"))
                    conn.commit()
                    print("Added login_count column to users table")
            if "last_seen_on" not in user_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE users ADD COLUMN last_seen_on DATE"))
                    conn.commit()
                    print("Added last_seen_on column to users table")
            if "visit_days" not in user_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE users ADD COLUMN visit_days INTEGER DEFAULT 0"))
                    conn.execute(text("UPDATE users SET visit_days = 0 WHERE visit_days IS NULL"))
                    conn.commit()
                    print("Added visit_days column to users table")
            if "google_sub" not in user_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE users ADD COLUMN google_sub VARCHAR"))
                    conn.commit()
                    print("Added google_sub column to users table")
            if "password_set" not in user_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE users ADD COLUMN password_set BOOLEAN"))
                    conn.commit()
                    print("Added password_set column to users table")
            with engine.connect() as conn:
                conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_google_sub ON users(google_sub)"))
                conn.commit()
            if database.DATABASE_URL.startswith("postgresql"):
                with engine.connect() as conn:
                    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_users_username ON users(username)"))
                    conn.commit()

        if inspector.has_table("collections"):
            collection_columns = {col["name"] for col in inspector.get_columns("collections")}
            if "is_public" not in collection_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE collections ADD COLUMN is_public BOOLEAN DEFAULT FALSE"))
                    conn.execute(text("UPDATE collections SET is_public = FALSE WHERE is_public IS NULL"))
                    conn.commit()
                    print("Added is_public column to collections table")
            if "published_at" not in collection_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE collections ADD COLUMN published_at TIMESTAMP"))
                    conn.commit()
                    print("Added published_at column to collections table")
            collection_additions = {
                "cover_url": "VARCHAR",
                "moderation_status": "VARCHAR DEFAULT 'pending'",
                "approved_at": "TIMESTAMP",
                "approved_content_hash": "VARCHAR",
                "view_count": "INTEGER DEFAULT 0",
                "helpful_count": "INTEGER DEFAULT 0",
                "report_count": "INTEGER DEFAULT 0",
                "report_content_hash": "VARCHAR",
                "suspended_at": "TIMESTAMP",
                # Nov 2026 share links and ranked lists. Existing collections start
                # with no link and unranked, so nothing new is shared.
                "link_token": "VARCHAR(32)",
                "ranked": "BOOLEAN NOT NULL DEFAULT FALSE",
            }
            for column_name, column_type in collection_additions.items():
                if column_name not in collection_columns:
                    with engine.connect() as conn:
                        conn.execute(text(f"ALTER TABLE collections ADD COLUMN {column_name} {column_type}"))
                        conn.commit()
                        print(f"Added {column_name} column to collections table")
            with engine.connect() as conn:
                conn.execute(text("UPDATE collections SET moderation_status = 'pending' WHERE moderation_status IS NULL"))
                conn.execute(text("UPDATE collections SET view_count = 0 WHERE view_count IS NULL"))
                conn.execute(text("UPDATE collections SET helpful_count = 0 WHERE helpful_count IS NULL"))
                conn.execute(text("UPDATE collections SET report_count = 0 WHERE report_count IS NULL"))
                conn.commit()
            with engine.connect() as conn:
                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_collections_is_public ON collections(is_public)"))
                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_collections_moderation_status ON collections(moderation_status)"))
                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_collections_suspended_at ON collections(suspended_at)"))
                conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_collections_link_token ON collections(link_token)"))
                conn.commit()

        if inspector.has_table("collection_items"):
            collection_item_columns = {col["name"] for col in inspector.get_columns("collection_items")}
            if "curator_note" not in collection_item_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE collection_items ADD COLUMN curator_note TEXT"))
                    conn.commit()
                    print("Added curator_note column to collection_items table")

        review_public_columns_added = set()

        if inspector.has_table("movies"):
            existing_columns = {col["name"] for col in inspector.get_columns("movies")}
            if "review" not in existing_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE movies ADD COLUMN review TEXT"))
                    conn.commit()
            if "poster_url" not in existing_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE movies ADD COLUMN poster_url VARCHAR"))
                    conn.commit()
            if "review_public" not in existing_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE movies ADD COLUMN review_public BOOLEAN DEFAULT FALSE"))
                    conn.commit()
                    print("Added review_public column to movies table")
                review_public_columns_added.add("movies")
            
            rating_column = next((col for col in inspector.get_columns("movies") if col["name"] == "rating"), None)
            if rating_column:
                if database.DATABASE_URL.startswith("postgresql"):
                    col_type = str(rating_column.get("type", "")).upper()
                    if "INT" in col_type and "FLOAT" not in col_type and "NUMERIC" not in col_type and "REAL" not in col_type:
                        try:
                            with engine.connect() as conn:
                                conn.execute(text("ALTER TABLE movies ALTER COLUMN rating TYPE FLOAT USING rating::float"))
                                conn.commit()
                                print("Converted movies.rating column from INTEGER to FLOAT")
                        except Exception as e:
                            print(f"Note: Could not convert movies.rating column type (may already be correct): {e}")

        if inspector.has_table("tv_shows"):
            tv_columns = {col["name"] for col in inspector.get_columns("tv_shows")}

            if "poster_url" not in tv_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE tv_shows ADD COLUMN poster_url VARCHAR"))
                    conn.commit()
            if "review_public" not in tv_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE tv_shows ADD COLUMN review_public BOOLEAN DEFAULT FALSE"))
                    conn.commit()
                    print("Added review_public column to tv_shows table")
                review_public_columns_added.add("tv_shows")

            rating_column = next((col for col in inspector.get_columns("tv_shows") if col["name"] == "rating"), None)
            if rating_column:
                if database.DATABASE_URL.startswith("postgresql"):
                    col_type = str(rating_column.get("type", "")).upper()
                    if "INT" in col_type and "FLOAT" not in col_type and "NUMERIC" not in col_type and "REAL" not in col_type:
                        try:
                            with engine.connect() as conn:
                                conn.execute(text("ALTER TABLE tv_shows ALTER COLUMN rating TYPE FLOAT USING rating::float"))
                                conn.commit()
                                print("Converted tv_shows.rating column from INTEGER to FLOAT")
                        except Exception as e:
                            print(f"Note: Could not convert tv_shows.rating column type (may already be correct): {e}")

        if not inspector.has_table("anime"):
            print("Anime table will be created by Base.metadata.create_all")
        else:
            anime_columns = {col["name"] for col in inspector.get_columns("anime")}
            if "poster_url" not in anime_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE anime ADD COLUMN poster_url VARCHAR"))
                    conn.commit()
                    print("Added poster_url column to anime table")
            if "review_public" not in anime_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE anime ADD COLUMN review_public BOOLEAN DEFAULT FALSE"))
                    conn.commit()
                    print("Added review_public column to anime table")
                review_public_columns_added.add("anime")
            
            rating_column = next((col for col in inspector.get_columns("anime") if col["name"] == "rating"), None)
            if rating_column:
                if database.DATABASE_URL.startswith("postgresql"):
                    col_type = str(rating_column.get("type", "")).upper()
                    if "INT" in col_type and "FLOAT" not in col_type and "NUMERIC" not in col_type and "REAL" not in col_type:
                        try:
                            with engine.connect() as conn:
                                conn.execute(text("ALTER TABLE anime ALTER COLUMN rating TYPE FLOAT USING rating::float"))
                                conn.commit()
                                print("Converted anime.rating column from INTEGER to FLOAT")
                        except Exception as e:
                            print(f"Note: Could not convert anime.rating column type (may already be correct): {e}")

        if not inspector.has_table("video_games"):
            print("Video games table will be created by Base.metadata.create_all")
        else:
            video_game_columns = {col["name"] for col in inspector.get_columns("video_games")}
            if "cover_art_url" not in video_game_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE video_games ADD COLUMN cover_art_url VARCHAR"))
                    conn.commit()
                    print("Added cover_art_url column to video_games table")
            if "rawg_link" not in video_game_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE video_games ADD COLUMN rawg_link VARCHAR"))
                    conn.commit()
                    print("Added rawg_link column to video_games table")
            if "genres" not in video_game_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE video_games ADD COLUMN genres VARCHAR"))
                    conn.commit()
                    print("Added genres column to video_games table")
            if "release_date" not in video_game_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE video_games ADD COLUMN release_date TIMESTAMP"))
                    conn.commit()
                    print("Added release_date column to video_games table")
            if "review_public" not in video_game_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE video_games ADD COLUMN review_public BOOLEAN DEFAULT FALSE"))
                    conn.commit()
                    print("Added review_public column to video_games table")
                review_public_columns_added.add("video_games")
            rating_column = next((col for col in inspector.get_columns("video_games") if col["name"] == "rating"), None)
            if rating_column:
                if database.DATABASE_URL.startswith("postgresql"):
                    col_type = str(rating_column.get("type", "")).upper()
                    if "INT" in col_type and "FLOAT" not in col_type and "NUMERIC" not in col_type and "REAL" not in col_type:
                        try:
                            with engine.connect() as conn:
                                conn.execute(text("ALTER TABLE video_games ALTER COLUMN rating TYPE FLOAT USING rating::float"))
                                conn.commit()
                                print("Converted video_games.rating column from INTEGER to FLOAT")
                        except Exception as e:
                            print(f"Note: Could not convert video_games.rating column type (may already be correct): {e}")

        if not inspector.has_table("music"):
            print("Music table will be created by Base.metadata.create_all")
        else:
            music_columns = {col["name"] for col in inspector.get_columns("music")}
            if "cover_art_url" not in music_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE music ADD COLUMN cover_art_url VARCHAR"))
                    conn.commit()
                    print("Added cover_art_url column to music table")
            if "review_public" not in music_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE music ADD COLUMN review_public BOOLEAN DEFAULT FALSE"))
                    conn.commit()
                    print("Added review_public column to music table")
                review_public_columns_added.add("music")
            rating_column = next((col for col in inspector.get_columns("music") if col["name"] == "rating"), None)
            if rating_column:
                if database.DATABASE_URL.startswith("postgresql"):
                    col_type = str(rating_column.get("type", "")).upper()
                    if "INT" in col_type and "FLOAT" not in col_type and "NUMERIC" not in col_type and "REAL" not in col_type:
                        try:
                            with engine.connect() as conn:
                                conn.execute(text("ALTER TABLE music ALTER COLUMN rating TYPE FLOAT USING rating::float"))
                                conn.commit()
                                print("Converted music.rating column from INTEGER to FLOAT")
                        except Exception as e:
                            print(f"Note: Could not convert music.rating column type (may already be correct): {e}")

        if not inspector.has_table("books"):
            print("Books table will be created by Base.metadata.create_all")
        else:
            book_columns = {col["name"] for col in inspector.get_columns("books")}
            if "cover_art_url" not in book_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE books ADD COLUMN cover_art_url VARCHAR"))
                    conn.commit()
                    print("Added cover_art_url column to books table")
            if "review_public" not in book_columns:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE books ADD COLUMN review_public BOOLEAN DEFAULT FALSE"))
                    conn.commit()
                    print("Added review_public column to books table")
                review_public_columns_added.add("books")
            rating_column = next((col for col in inspector.get_columns("books") if col["name"] == "rating"), None)
            if rating_column:
                if database.DATABASE_URL.startswith("postgresql"):
                    col_type = str(rating_column.get("type", "")).upper()
                    if "INT" in col_type and "FLOAT" not in col_type and "NUMERIC" not in col_type and "REAL" not in col_type:
                        try:
                            with engine.connect() as conn:
                                conn.execute(text("ALTER TABLE books ALTER COLUMN rating TYPE FLOAT USING rating::float"))
                                conn.commit()
                                print("Converted books.rating column from INTEGER to FLOAT")
                        except Exception as e:
                            print(f"Note: Could not convert books.rating column type (may already be correct): {e}")

        if review_public_columns_added and inspector.has_table("users"):
            try:
                with engine.begin() as conn:
                    # Existing per-item false flags are an explicit privacy
                    # choice. Only initialize a column added in this run.
                    for table in sorted(review_public_columns_added):
                        conn.execute(text(f"""
                            UPDATE "{table}" SET review_public = TRUE WHERE user_id IN
                            (SELECT id FROM users WHERE reviews_public = TRUE)
                            AND review IS NOT NULL AND review != ''
                        """))
                print("Backfilled review_public for legacy public reviews")
            except Exception as e:
                print(f"Note: Could not backfill review_public values: {e}")

        # Responses now require a boolean. Old API writes could store NULL,
        # which public pages already treated as private, so keep it private.
        try:
            with engine.begin() as conn:
                for table in ("movies", "tv_shows", "anime", "video_games", "music", "books", "manga", "podcasts", "audiobooks"):
                    if inspector.has_table(table) and "review_public" in {
                        col["name"] for col in inspect(engine).get_columns(table)
                    }:
                        conn.execute(text(f'UPDATE "{table}" SET review_public = FALSE WHERE review_public IS NULL'))
        except Exception as e:
            print(f"Note: Could not clear empty review_public values: {e}")

        if not inspector.has_table("friend_requests"):
            with engine.connect() as conn:
                if database.DATABASE_URL.startswith("postgresql"):
                    conn.execute(text("""
                        CREATE TABLE friend_requests (
                            id SERIAL PRIMARY KEY,
                            sender_id INTEGER NOT NULL REFERENCES users(id),
                            receiver_id INTEGER NOT NULL REFERENCES users(id),
                            status VARCHAR DEFAULT 'pending',
                            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                            expires_at TIMESTAMP NOT NULL
                        )
                    """))
                    conn.execute(text("CREATE INDEX ix_friend_requests_sender_id ON friend_requests(sender_id)"))
                    conn.execute(text("CREATE INDEX ix_friend_requests_receiver_id ON friend_requests(receiver_id)"))
                    conn.execute(text("CREATE INDEX ix_friend_requests_status ON friend_requests(status)"))
                else:
                    conn.execute(text("""
                        CREATE TABLE friend_requests (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            sender_id INTEGER NOT NULL REFERENCES users(id),
                            receiver_id INTEGER NOT NULL REFERENCES users(id),
                            status VARCHAR DEFAULT 'pending',
                            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                            expires_at TIMESTAMP NOT NULL
                        )
                    """))
                    conn.execute(text("CREATE INDEX ix_friend_requests_sender_id ON friend_requests(sender_id)"))
                    conn.execute(text("CREATE INDEX ix_friend_requests_receiver_id ON friend_requests(receiver_id)"))
                    conn.execute(text("CREATE INDEX ix_friend_requests_status ON friend_requests(status)"))
                conn.commit()
                print("Created friend_requests table")

        if not inspector.has_table("friendships"):
            with engine.connect() as conn:
                if database.DATABASE_URL.startswith("postgresql"):
                    conn.execute(text("""
                        CREATE TABLE friendships (
                            id SERIAL PRIMARY KEY,
                            user1_id INTEGER NOT NULL REFERENCES users(id),
                            user2_id INTEGER NOT NULL REFERENCES users(id),
                            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                            CONSTRAINT _friendship_uc UNIQUE (user1_id, user2_id)
                        )
                    """))
                    conn.execute(text("CREATE INDEX ix_friendships_user1_id ON friendships(user1_id)"))
                    conn.execute(text("CREATE INDEX ix_friendships_user2_id ON friendships(user2_id)"))
                else:
                    conn.execute(text("""
                        CREATE TABLE friendships (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            user1_id INTEGER NOT NULL REFERENCES users(id),
                            user2_id INTEGER NOT NULL REFERENCES users(id),
                            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                            UNIQUE(user1_id, user2_id)
                        )
                    """))
                    conn.execute(text("CREATE INDEX ix_friendships_user1_id ON friendships(user1_id)"))
                    conn.execute(text("CREATE INDEX ix_friendships_user2_id ON friendships(user2_id)"))
                conn.commit()
                print("Created friendships table")

        if not inspector.has_table("notifications"):
            with engine.connect() as conn:
                if database.DATABASE_URL.startswith("postgresql"):
                    conn.execute(text("""
                        CREATE TABLE notifications (
                            id SERIAL PRIMARY KEY,
                            user_id INTEGER NOT NULL REFERENCES users(id),
                            type VARCHAR NOT NULL,
                            message VARCHAR NOT NULL,
                            friend_request_id INTEGER REFERENCES friend_requests(id),
                            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                            read_at TIMESTAMP
                        )
                    """))
                    conn.execute(text("CREATE INDEX ix_notifications_user_id ON notifications(user_id)"))
                    conn.execute(text("CREATE INDEX ix_notifications_friend_request_id ON notifications(friend_request_id)"))
                    conn.execute(text("CREATE INDEX ix_notifications_created_at ON notifications(created_at)"))
                    conn.execute(text("CREATE INDEX ix_notifications_user_id_unread ON notifications(user_id) WHERE read_at IS NULL"))
                else:
                    conn.execute(text("""
                        CREATE TABLE notifications (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            user_id INTEGER NOT NULL REFERENCES users(id),
                            type VARCHAR NOT NULL,
                            message VARCHAR NOT NULL,
                            friend_request_id INTEGER REFERENCES friend_requests(id),
                            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                            read_at TIMESTAMP
                        )
                    """))
                    conn.execute(text("CREATE INDEX ix_notifications_user_id ON notifications(user_id)"))
                    conn.execute(text("CREATE INDEX ix_notifications_friend_request_id ON notifications(friend_request_id)"))
                    conn.execute(text("CREATE INDEX ix_notifications_created_at ON notifications(created_at)"))
                conn.commit()
                print("Created notifications table")

        if inspector.has_table("notifications") and database.DATABASE_URL.startswith("postgresql"):
            with engine.connect() as conn:
                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_notifications_user_id_unread ON notifications(user_id) WHERE read_at IS NULL"))
                conn.commit()

        if not inspector.has_table("custom_tabs"):
            with engine.connect() as conn:
                if database.DATABASE_URL.startswith("postgresql"):
                    conn.execute(text("""
                        CREATE TABLE custom_tabs (
                            id SERIAL PRIMARY KEY,
                            user_id INTEGER NOT NULL REFERENCES users(id),
                            name VARCHAR NOT NULL,
                            slug VARCHAR NOT NULL,
                            source_type VARCHAR NOT NULL DEFAULT 'none',
                            allow_uploads BOOLEAN DEFAULT TRUE NOT NULL,
                            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                        )
                    """))
                    conn.execute(text("CREATE INDEX ix_custom_tabs_user_id ON custom_tabs(user_id)"))
                    conn.execute(text("CREATE INDEX ix_custom_tabs_slug ON custom_tabs(slug)"))
                else:
                    conn.execute(text("""
                        CREATE TABLE custom_tabs (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            user_id INTEGER NOT NULL REFERENCES users(id),
                            name VARCHAR NOT NULL,
                            slug VARCHAR NOT NULL,
                            source_type VARCHAR NOT NULL DEFAULT 'none',
                            allow_uploads BOOLEAN DEFAULT 1 NOT NULL,
                            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                        )
                    """))
                    conn.execute(text("CREATE INDEX ix_custom_tabs_user_id ON custom_tabs(user_id)"))
                    conn.execute(text("CREATE INDEX ix_custom_tabs_slug ON custom_tabs(slug)"))
                conn.commit()
                print("Created custom_tabs table")

        if not inspector.has_table("custom_tab_fields"):
            with engine.connect() as conn:
                if database.DATABASE_URL.startswith("postgresql"):
                    conn.execute(text("""
                        CREATE TABLE custom_tab_fields (
                            id SERIAL PRIMARY KEY,
                            tab_id INTEGER NOT NULL REFERENCES custom_tabs(id),
                            key VARCHAR NOT NULL,
                            label VARCHAR NOT NULL,
                            field_type VARCHAR NOT NULL,
                            required BOOLEAN DEFAULT FALSE NOT NULL,
                            "order" INTEGER NOT NULL DEFAULT 0
                        )
                    """))
                    conn.execute(text("CREATE INDEX ix_custom_tab_fields_tab_id ON custom_tab_fields(tab_id)"))
                else:
                    conn.execute(text("""
                        CREATE TABLE custom_tab_fields (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            tab_id INTEGER NOT NULL REFERENCES custom_tabs(id),
                            key VARCHAR NOT NULL,
                            label VARCHAR NOT NULL,
                            field_type VARCHAR NOT NULL,
                            required BOOLEAN DEFAULT 0 NOT NULL,
                            "order" INTEGER NOT NULL DEFAULT 0
                        )
                    """))
                    conn.execute(text("CREATE INDEX ix_custom_tab_fields_tab_id ON custom_tab_fields(tab_id)"))
                conn.commit()
                print("Created custom_tab_fields table")

        if not inspector.has_table("custom_tab_items"):
            with engine.connect() as conn:
                if database.DATABASE_URL.startswith("postgresql"):
                    conn.execute(text("""
                        CREATE TABLE custom_tab_items (
                            id SERIAL PRIMARY KEY,
                            tab_id INTEGER NOT NULL REFERENCES custom_tabs(id),
                            title VARCHAR NOT NULL,
                            field_values TEXT,
                            poster_url VARCHAR,
                            poster_data BYTEA,
                            poster_mime_type VARCHAR,
                            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                        )
                    """))
                    conn.execute(text("CREATE INDEX ix_custom_tab_items_tab_id ON custom_tab_items(tab_id)"))
                    conn.execute(text("CREATE INDEX ix_custom_tab_items_title ON custom_tab_items(title)"))
                else:
                    conn.execute(text("""
                        CREATE TABLE custom_tab_items (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            tab_id INTEGER NOT NULL REFERENCES custom_tabs(id),
                            title VARCHAR NOT NULL,
                            field_values TEXT,
                            poster_url VARCHAR,
                            poster_data BLOB,
                            poster_mime_type VARCHAR,
                            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                        )
                    """))
                    conn.execute(text("CREATE INDEX ix_custom_tab_items_tab_id ON custom_tab_items(tab_id)"))
                    conn.execute(text("CREATE INDEX ix_custom_tab_items_title ON custom_tab_items(title)"))
                conn.commit()
                print("Created custom_tab_items table")

        _migrate_review_column_types()

        if inspector.has_table("activity_entries"):
            with engine.connect() as conn:
                conn.execute(text(
                    "CREATE INDEX IF NOT EXISTS ix_activity_entries_user_occurred_at "
                    "ON activity_entries(user_id, occurred_at)"
                ))
                conn.commit()

    except MigrationIntegrityError:
        # A partially restored/ambiguous library must not serve an empty or
        # conflicting replacement while hiding the source under another name.
        raise
    except Exception as e:
        print(f"Migration warning: {e}")
        pass

    add_library_added_at_columns()
    add_notification_link_column()
    add_supporter_wall_column()
    add_supporter_banner_column()
    add_membership_columns()
    add_supporter_style_columns()
    add_supporter_number_column()
    add_public_diary_column()
    add_taste_match_link_column()
    add_profile_now_column()
    add_showcase_note_column()
    add_calendar_episodes_column()
    add_invite_taste_test_column()
    add_next_up_started_column()
    add_poll_round_column()
    add_lookup_indexes()
    add_kofi_matching_columns()
    fold_unreadable_traffic_sources()
    fold_private_link_pages()
    split_shared_regular_badge()
    add_week_one_start_column()
    add_follow_suggest_column()
    add_break_item_undo_column()
    add_kofi_gift_column()
    add_sessions_valid_from_column()
    add_support_look_columns()
    add_recommend_me_columns()


def add_recommend_me_columns():
    """The "Recommend me something" link (Dec 2026). Existing postcards get standing/on_profile FALSE and
    existing replies get empty year/creator/image, so everything already there reads as before."""
    try:
        inspector = inspect(engine)
        with engine.connect() as conn:
            if inspector.has_table("recommendation_requests"):
                columns = {col["name"] for col in inspector.get_columns("recommendation_requests")}
                if "standing" not in columns:
                    conn.execute(text("ALTER TABLE recommendation_requests ADD COLUMN standing BOOLEAN NOT NULL DEFAULT FALSE"))
                    print("Added standing column to recommendation_requests table")
                if "on_profile" not in columns:
                    conn.execute(text("ALTER TABLE recommendation_requests ADD COLUMN on_profile BOOLEAN NOT NULL DEFAULT FALSE"))
                    print("Added on_profile column to recommendation_requests table")
            if inspector.has_table("recommendation_submissions"):
                columns = {col["name"] for col in inspector.get_columns("recommendation_submissions")}
                for name, kind in (("year", "INTEGER"), ("creator", "VARCHAR"), ("image", "VARCHAR")):
                    if name not in columns:
                        conn.execute(text(f"ALTER TABLE recommendation_submissions ADD COLUMN {name} {kind}"))
                        print(f"Added {name} column to recommendation_submissions table")
            conn.commit()
    except Exception as e:
        print(f"Migration warning (recommend me): {e}")


def add_kofi_gift_column():
    """Mark Ko-fi payments that bought a gift (Nov 23 2026). Every recorded payment gets FALSE, so it reads
    and links exactly as before. The gift_memberships table itself is new and made by create_all."""
    try:
        inspector = inspect(engine)
        if not inspector.has_table("kofi_payments"):
            return
        if "gift" in {col["name"] for col in inspector.get_columns("kofi_payments")}:
            return
        with engine.connect() as conn:
            conn.execute(text("ALTER TABLE kofi_payments ADD COLUMN gift BOOLEAN NOT NULL DEFAULT FALSE"))
            conn.commit()
            print("Added gift column to kofi_payments table")
    except Exception as e:
        print(f"Migration warning (Ko-fi gifts): {e}")


def add_follow_suggest_column():
    """Add the "suggest my profile" switch to follower settings. Existing rows get TRUE, the same
    as members with no row: a profile that is public and taking followers can be suggested."""
    try:
        inspector = inspect(engine)
        if not inspector.has_table("follow_settings"):
            return
        if "suggest_me" in {col["name"] for col in inspector.get_columns("follow_settings")}:
            return
        with engine.connect() as conn:
            conn.execute(text("ALTER TABLE follow_settings ADD COLUMN suggest_me BOOLEAN NOT NULL DEFAULT TRUE"))
            conn.commit()
            print("Added suggest_me column to follow_settings table")
    except Exception as e:
        print(f"Migration warning (follow suggest): {e}")


def add_notification_link_column():
    """Add a nullable link column to notifications. Existing rows keep NULL (no link)."""
    try:
        inspector = inspect(engine)
        if not inspector.has_table("notifications"):
            return
        if "link" in {col["name"] for col in inspector.get_columns("notifications")}:
            return
        with engine.connect() as conn:
            conn.execute(text("ALTER TABLE notifications ADD COLUMN link VARCHAR"))
            conn.commit()
            print("Added link column to notifications table")
    except Exception as e:
        print(f"Migration warning (notification link): {e}")


def add_supporter_wall_column():
    """Add the opt-in supporter wall flag. Existing supporters start off the wall (FALSE)."""
    try:
        inspector = inspect(engine)
        if not inspector.has_table("supporters"):
            return
        if "on_wall" in {col["name"] for col in inspector.get_columns("supporters")}:
            return
        with engine.connect() as conn:
            conn.execute(text("ALTER TABLE supporters ADD COLUMN on_wall BOOLEAN NOT NULL DEFAULT FALSE"))
            conn.commit()
            print("Added on_wall column to supporters table")
    except Exception as e:
        print(f"Migration warning (supporter wall): {e}")


def add_supporter_banner_column():
    """Add the optional profile banner. Existing supporters start with none (NULL), so profiles look the same."""
    try:
        inspector = inspect(engine)
        if not inspector.has_table("supporters"):
            return
        if "banner" in {col["name"] for col in inspector.get_columns("supporters")}:
            return
        with engine.connect() as conn:
            conn.execute(text("ALTER TABLE supporters ADD COLUMN banner VARCHAR(24)"))
            conn.commit()
            print("Added banner column to supporters table")
    except Exception as e:
        print(f"Migration warning (supporter banner): {e}")


def add_poll_round_column():
    """Add the link from a group poll to the round before it. Existing polls keep NULL (no earlier round)."""
    try:
        inspector = inspect(engine)
        if not inspector.has_table("tonight_polls"):
            return
        if "previous_id" not in {col["name"] for col in inspector.get_columns("tonight_polls")}:
            with engine.connect() as conn:
                conn.execute(text("ALTER TABLE tonight_polls ADD COLUMN previous_id INTEGER"))
                conn.commit()
                print("Added previous_id column to tonight_polls table")
        with engine.connect() as conn:
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_tonight_polls_previous_id ON tonight_polls(previous_id)"))
            conn.commit()
    except Exception as e:
        print(f"Migration warning (poll rounds): {e}")


def add_week_one_start_column():
    """Add when a new member's week showed on the start page. Existing rows keep NULL (not shown there)."""
    try:
        inspector = inspect(engine)
        if not inspector.has_table("week_one_plans"):
            return
        if "start_seen_at" in {col["name"] for col in inspector.get_columns("week_one_plans")}:
            return
        with engine.connect() as conn:
            conn.execute(text("ALTER TABLE week_one_plans ADD COLUMN start_seen_at TIMESTAMP"))
            conn.commit()
            print("Added start_seen_at column to week_one_plans table")
    except Exception as e:
        print(f"Migration warning (week one start): {e}")


def add_break_item_undo_column():
    """Add the checkpoint a break plan tick replaced. Existing rows keep NULL (an untick changes only the plan)."""
    try:
        inspector = inspect(engine)
        if not inspector.has_table("break_plan_items"):
            return
        if "undo_progress" in {col["name"] for col in inspector.get_columns("break_plan_items")}:
            return
        with engine.connect() as conn:
            conn.execute(text("ALTER TABLE break_plan_items ADD COLUMN undo_progress TEXT"))
            conn.commit()
            print("Added undo_progress column to break_plan_items table")
    except Exception as e:
        print(f"Migration warning (break plan undo): {e}")


def add_next_up_started_column():
    """Add when a queued title was started. Existing queue rows keep NULL (not started), so queues look the same."""
    try:
        inspector = inspect(engine)
        if not inspector.has_table("next_up_items"):
            return
        if "started_at" in {col["name"] for col in inspector.get_columns("next_up_items")}:
            return
        with engine.connect() as conn:
            conn.execute(text("ALTER TABLE next_up_items ADD COLUMN started_at TIMESTAMP"))
            conn.commit()
            print("Added started_at column to next_up_items table")
    except Exception as e:
        print(f"Migration warning (next up started): {e}")


def add_membership_columns():
    """Add Ko-fi membership tiers. Every new column is nullable or defaults off, so nothing changes for anyone.

    Supporters already marked monthly keep membership extras until their current perks run out
    (member_until = active_until); their next membership payment sets the real tier.
    """
    try:
        inspector = inspect(engine)
        with engine.connect() as conn:
            if inspector.has_table("kofi_payments"):
                if "tier_name" not in {col["name"] for col in inspector.get_columns("kofi_payments")}:
                    conn.execute(text("ALTER TABLE kofi_payments ADD COLUMN tier_name VARCHAR(40)"))
                    print("Added tier_name column to kofi_payments table")
            if inspector.has_table("supporters"):
                columns = {col["name"] for col in inspector.get_columns("supporters")}
                if "tier" not in columns:
                    conn.execute(text("ALTER TABLE supporters ADD COLUMN tier VARCHAR(24)"))
                if "banner_motion" not in columns:
                    conn.execute(text("ALTER TABLE supporters ADD COLUMN banner_motion BOOLEAN NOT NULL DEFAULT FALSE"))
                if "member_until" not in columns:
                    conn.execute(text("ALTER TABLE supporters ADD COLUMN member_until TIMESTAMP"))
                    conn.execute(text("UPDATE supporters SET member_until = active_until WHERE monthly = TRUE"))
                    print("Added membership columns to supporters table")
            conn.commit()
    except Exception as e:
        print(f"Migration warning (memberships): {e}")


def add_supporter_style_columns():
    """Add the app theme and avatar frame picks (Nov 2026). Both nullable, so every supporter looks the same until they pick."""
    try:
        inspector = inspect(engine)
        if not inspector.has_table("supporters"):
            return
        columns = {col["name"] for col in inspector.get_columns("supporters")}
        with engine.connect() as conn:
            if "app_theme" not in columns:
                conn.execute(text("ALTER TABLE supporters ADD COLUMN app_theme VARCHAR(24)"))
                print("Added app_theme column to supporters table")
            if "avatar_frame" not in columns:
                conn.execute(text("ALTER TABLE supporters ADD COLUMN avatar_frame VARCHAR(24)"))
                print("Added avatar_frame column to supporters table")
            conn.commit()
    except Exception as e:
        print(f"Migration warning (supporter styles): {e}")


def add_supporter_number_column():
    """Add supporter numbers (Nov 23 2026) and number any supporter who doesn't have one yet, oldest
    support first, after the highest number already given. Numbers once given are never changed."""
    try:
        inspector = inspect(engine)
        if not inspector.has_table("supporters"):
            return
        columns = {col["name"] for col in inspector.get_columns("supporters")}
        with engine.connect() as conn:
            if "number" not in columns:
                conn.execute(text("ALTER TABLE supporters ADD COLUMN number INTEGER"))
                print("Added number column to supporters table")
            rows = conn.execute(text("SELECT id FROM supporters WHERE number IS NULL ORDER BY since, id")).fetchall()
            if rows:
                top = int(conn.execute(text("SELECT COALESCE(MAX(number), 0) FROM supporters")).scalar() or 0)
                for offset, (row_id,) in enumerate(rows, start=1):
                    conn.execute(text("UPDATE supporters SET number = :number WHERE id = :id AND number IS NULL"),
                                 {"number": top + offset, "id": row_id})
                print(f"Numbered {len(rows)} supporter(s)")
            conn.commit()
    except Exception as e:
        print(f"Migration warning (supporter numbers): {e}")


def add_public_diary_column():
    """Add the opt-in public diary flag. Existing profiles start with it off (FALSE), so they look the same."""
    try:
        inspector = inspect(engine)
        if not inspector.has_table("public_profiles"):
            return
        if "show_diary" in {col["name"] for col in inspector.get_columns("public_profiles")}:
            return
        with engine.connect() as conn:
            conn.execute(text("ALTER TABLE public_profiles ADD COLUMN show_diary BOOLEAN NOT NULL DEFAULT FALSE"))
            conn.commit()
            print("Added show_diary column to public_profiles table")
    except Exception as e:
        print(f"Migration warning (public diary): {e}")


def add_taste_match_link_column():
    """Add the opt-in compare-tastes link flag. Existing profiles start with it off (FALSE), so nothing new is shared."""
    try:
        inspector = inspect(engine)
        if not inspector.has_table("public_profiles"):
            return
        if "show_taste_match" in {col["name"] for col in inspector.get_columns("public_profiles")}:
            return
        with engine.connect() as conn:
            conn.execute(text("ALTER TABLE public_profiles ADD COLUMN show_taste_match BOOLEAN NOT NULL DEFAULT FALSE"))
            conn.commit()
            print("Added show_taste_match column to public_profiles table")
    except Exception as e:
        print(f"Migration warning (taste match link): {e}")


def add_support_look_columns():
    """Add the saved "Try it on" look to support_asks (Nov 29 2026). All nullable, so existing rows read as no look saved."""
    try:
        inspector = inspect(engine)
        if not inspector.has_table("support_asks"):
            return
        columns = {col["name"] for col in inspector.get_columns("support_asks")}
        with engine.connect() as conn:
            if "look" not in columns:
                conn.execute(text("ALTER TABLE support_asks ADD COLUMN look VARCHAR(160)"))
                print("Added look column to support_asks table")
            if "look_saved_at" not in columns:
                conn.execute(text("ALTER TABLE support_asks ADD COLUMN look_saved_at TIMESTAMP"))
                print("Added look_saved_at column to support_asks table")
            if "look_used_at" not in columns:
                conn.execute(text("ALTER TABLE support_asks ADD COLUMN look_used_at TIMESTAMP"))
                print("Added look_used_at column to support_asks table")
            conn.commit()
    except Exception as e:
        print(f"Migration warning (support look): {e}")


def add_sessions_valid_from_column():
    """Add users.sessions_valid_from ("Sign out everywhere else"). Existing rows stay NULL,
    so every session that is open today keeps working."""
    try:
        inspector = inspect(engine)
        if not inspector.has_table("users"):
            return
        if "sessions_valid_from" in {col["name"] for col in inspector.get_columns("users")}:
            return
        with engine.connect() as conn:
            conn.execute(text("ALTER TABLE users ADD COLUMN sessions_valid_from TIMESTAMP"))
            conn.commit()
            print("Added sessions_valid_from column to users table")
    except Exception as e:
        print(f"Migration warning (sessions valid from): {e}")


def add_profile_now_column():
    """Add the opt-in "Right now" shelf flag. Existing profiles start with it off (FALSE), so nothing new is shared."""
    try:
        inspector = inspect(engine)
        if not inspector.has_table("public_profiles"):
            return
        if "show_now" in {col["name"] for col in inspector.get_columns("public_profiles")}:
            return
        with engine.connect() as conn:
            conn.execute(text("ALTER TABLE public_profiles ADD COLUMN show_now BOOLEAN NOT NULL DEFAULT FALSE"))
            conn.commit()
            print("Added show_now column to public_profiles table")
    except Exception as e:
        print(f"Migration warning (profile right now): {e}")


def add_showcase_note_column():
    """Add the optional note on a pinned showcase title. Existing pins keep NULL (no note), so they look the same."""
    try:
        inspector = inspect(engine)
        if not inspector.has_table("profile_showcase_items"):
            return
        if "note" in {col["name"] for col in inspector.get_columns("profile_showcase_items")}:
            return
        with engine.connect() as conn:
            conn.execute(text("ALTER TABLE profile_showcase_items ADD COLUMN note VARCHAR(140)"))
            conn.commit()
            print("Added note column to profile_showcase_items table")
    except Exception as e:
        print(f"Migration warning (showcase notes): {e}")


LIBRARY_TABLES = ("movies", "tv_shows", "anime", "video_games", "music", "books", "manga", "podcasts", "audiobooks")


def add_library_added_at_columns():
    """Add a nullable added_at column to each library table.

    Existing rows keep NULL: their real add date was never recorded, so nothing
    is backfilled. New rows get a timestamp from the model default.
    """
    try:
        inspector = inspect(engine)
        for table in LIBRARY_TABLES:
            if not inspector.has_table(table):
                continue
            columns = {col["name"] for col in inspector.get_columns(table)}
            if "added_at" in columns:
                continue
            with engine.connect() as conn:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN added_at TIMESTAMP"))
                conn.commit()
                print(f"Added added_at column to {table} table")
    except Exception as e:
        print(f"Migration warning (added_at): {e}")



def add_calendar_episodes_column():
    """Add the weekly-episodes switch to private calendars.

    Existing feeds get FALSE so the calendars people already subscribed to keep
    showing exactly what they did; new feeds get TRUE from the model default.
    """
    try:
        inspector = inspect(engine)
        if not inspector.has_table("calendar_feeds"):
            return
        if "include_episodes" in {col["name"] for col in inspector.get_columns("calendar_feeds")}:
            return
        with engine.connect() as conn:
            conn.execute(text("ALTER TABLE calendar_feeds ADD COLUMN include_episodes BOOLEAN NOT NULL DEFAULT FALSE"))
            conn.commit()
            print("Added include_episodes column to calendar_feeds table")
    except Exception as e:
        print(f"Migration warning (calendar episodes): {e}")


def add_invite_taste_test_column():
    """Add the taste test switch to friend invite links. Existing links get FALSE, so they work as before."""
    try:
        inspector = inspect(engine)
        if not inspector.has_table("friend_invites"):
            return
        if "taste_test" in {col["name"] for col in inspector.get_columns("friend_invites")}:
            return
        with engine.connect() as conn:
            conn.execute(text("ALTER TABLE friend_invites ADD COLUMN taste_test BOOLEAN NOT NULL DEFAULT FALSE"))
            conn.commit()
            print("Added taste_test column to friend_invites table")
    except Exception as e:
        print(f"Migration warning (invite taste test): {e}")


# (table, creator column) for the "More by" lists on title pages.
CREATOR_COLUMNS = (("movies", "director"), ("music", "artist"), ("books", "author"),
                   ("manga", "author"), ("podcasts", "host"), ("audiobooks", "author"))


def add_lookup_indexes():
    """Indexes for two lookups that read whole library tables (Oct 28 speed pass).

    * Public reviews: the review feed, sitemap and profiles only ever want rows with
      review_public set, a few percent of each table. A partial index covers just those.
    * "More by this director/author" matches lower(trim(creator)); an index on that
      expression turns a full table read into a lookup.
    * "Added this week" (Nov 15 speed pass): the homepage numbers, trending, the weekly
      digest and roundup and the friends feed filter every library by added_at.

    Indexes only: no table or row changes. IF NOT EXISTS makes each one run once.
    """
    try:
        inspector = inspect(engine)
        statements = []
        for table in LIBRARY_TABLES:
            if inspector.has_table(table):
                statements.append(f"CREATE INDEX IF NOT EXISTS ix_{table}_public_reviews "
                                  f"ON {table} (user_id) WHERE review_public = TRUE")
        for table, column in CREATOR_COLUMNS:
            if inspector.has_table(table):
                statements.append(f"CREATE INDEX IF NOT EXISTS ix_{table}_{column}_lookup "
                                  f"ON {table} (lower(trim({column})))")
        for table in LIBRARY_TABLES:
            if inspector.has_table(table) and "added_at" in {col["name"] for col in inspector.get_columns(table)}:
                statements.append(f"CREATE INDEX IF NOT EXISTS ix_{table}_added_at ON {table} (added_at)")
        for statement in statements:
            with engine.connect() as conn:
                conn.execute(text(statement))
                conn.commit()
    except Exception as e:
        print(f"Migration warning (lookup indexes): {e}")


KOFI_MATCHING_COLUMNS = (
    ("email_key", "VARCHAR(64)"),
    ("transaction_hash", "VARCHAR(64)"),
    ("test", "BOOLEAN NOT NULL DEFAULT FALSE"),
    ("dismissed_at", "TIMESTAMP"),
    ("claimed_by", "INTEGER REFERENCES users(id) ON DELETE SET NULL"),
    ("claimed_at", "TIMESTAMP"),
)


def add_kofi_matching_columns():
    """Add the Oct 30 Ko-fi matching columns. All nullable or FALSE, so every recorded payment stays as it was.

    Older payments have no email_key or transaction_hash; they still match by the exact
    email hash they always had.
    """
    try:
        inspector = inspect(engine)
        if not inspector.has_table("kofi_payments"):
            return
        columns = {col["name"] for col in inspector.get_columns("kofi_payments")}
        with engine.connect() as conn:
            for name, kind in KOFI_MATCHING_COLUMNS:
                if name not in columns:
                    conn.execute(text(f"ALTER TABLE kofi_payments ADD COLUMN {name} {kind}"))
                    print(f"Added {name} column to kofi_payments table")
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_kofi_payments_email_key ON kofi_payments (email_key)"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_kofi_payments_transaction_hash ON kofi_payments (transaction_hash)"))
            conn.commit()
    except Exception as e:
        print(f"Migration warning (Ko-fi matching): {e}")


# Characters that never appear in a campaign tag or a referring host, only in what
# scanners put into utm_source (script tags, event handlers, quotes).
UNREADABLE_SOURCE_CHARS = frozenset('<>"\'`&;/\\=(){}')


def unreadable_traffic_source(key: str, bad_tag: str) -> bool:
    """True for a stored source label written before utm_source was checked on the way in."""
    if key in (bad_tag, "(direct)"):
        return False
    return any(ch in UNREADABLE_SOURCE_CHARS for ch in key)


def fold_unreadable_traffic_sources():
    """Fold source labels that scanners wrote into Site stats under the one "(unreadable tag)" row.

    Since Oct 30 2026 a utm_source that isn't a plain word is counted under that label as it
    arrives (site_traffic.SAFE_TAG). Rows from before then still carry the raw text, for example
    a script tag that a scanner put in the address. The Site stats page prints every label as
    text, so they were never a risk there, but a stored probe string has no business staying in
    the database. Visit counts are kept: a label's count moves to the "(unreadable tag)" row for
    the same day.
    """
    try:
        from .site_traffic import BAD_TAG
        inspector = inspect(engine)
        if not inspector.has_table("site_traffic_daily"):
            return
        folded = 0
        with engine.connect() as conn:
            rows = conn.execute(text(
                "SELECT id, day, kind, key, count FROM site_traffic_daily WHERE kind IN ('source', 'human_source')"
            )).fetchall()
            for row in rows:
                if not unreadable_traffic_source(row.key or "", BAD_TAG):
                    continue
                existing = conn.execute(text(
                    "SELECT id FROM site_traffic_daily WHERE day = :day AND kind = :kind AND key = :key AND id != :id"
                ), {"day": row.day, "kind": row.kind, "key": BAD_TAG, "id": row.id}).first()
                if existing is None:
                    conn.execute(text("UPDATE site_traffic_daily SET key = :key WHERE id = :id"),
                                 {"key": BAD_TAG, "id": row.id})
                else:
                    conn.execute(text("UPDATE site_traffic_daily SET count = count + :count WHERE id = :target"),
                                 {"count": int(row.count or 0), "target": existing.id})
                    conn.execute(text("DELETE FROM site_traffic_daily WHERE id = :id"), {"id": row.id})
                folded += 1
            conn.commit()
        if folded:
            print(f"Folded {folded} unreadable traffic source label(s) into {BAD_TAG!r}")
    except Exception as e:
        print(f"Migration warning (traffic sources): {e}")


def fold_private_link_pages():
    """Take share-link tokens out of the Site stats page counts (Nov 4 2026 security check).

    Gift lists, shared-list invites, polls and recaps are opened by a link whose token is the
    key. Until site_traffic.mask_private_link, each opened link was counted under its own full
    address, so the tokens were stored in site_traffic_daily and listed on the Site stats page.
    This moves each such row's count onto the "/gifts/(private link)" style row for the same day
    and kind. Visit totals stay the same; only the token is dropped.
    """
    try:
        from .site_traffic import mask_private_link
        inspector = inspect(engine)
        if not inspector.has_table("site_traffic_daily"):
            return
        folded = 0
        with engine.connect() as conn:
            rows = conn.execute(text(
                "SELECT id, day, kind, key, count FROM site_traffic_daily WHERE kind IN ('page', 'human_page')"
            )).fetchall()
            for row in rows:
                masked = mask_private_link(row.key or "")
                if masked == (row.key or ""):
                    continue
                existing = conn.execute(text(
                    "SELECT id FROM site_traffic_daily WHERE day = :day AND kind = :kind AND key = :key AND id != :id"
                ), {"day": row.day, "kind": row.kind, "key": masked, "id": row.id}).first()
                if existing is None:
                    conn.execute(text("UPDATE site_traffic_daily SET key = :key WHERE id = :id"),
                                 {"key": masked, "id": row.id})
                else:
                    conn.execute(text("UPDATE site_traffic_daily SET count = count + :count WHERE id = :target"),
                                 {"count": int(row.count or 0), "target": existing.id})
                    conn.execute(text("DELETE FROM site_traffic_daily WHERE id = :id"), {"id": row.id})
                folded += 1
            conn.commit()
        if folded:
            print(f"Folded {folded} share-link page row(s) in Site stats")
    except Exception as e:
        print(f"Migration warning (share-link pages): {e}")


REGULAR_BADGE_FIX = "split-regular-badge-2026-11"


def split_shared_regular_badge():
    """Give the Podcast Regular badge its own stored row (Nov 2026 security and speed check).

    Until now the Podcast Regular track (podcasts listened to) and the Regular track
    (days visited) both saved their tier under the key "regular", so a member had one
    row for the two. Its tier was the higher of the two tracks, both badges showed it,
    and a member who reached both at once could not save any new badge at all (the
    second insert broke the unique key and rolled the whole save back).

    Podcast Regular is now "podcaster". Visit days only ever go up, so for each old row:

    - if the member's visit days still reach its tier, the row is the Regular badge and
      stays. Podcast Regular gets its own row at the tier their podcasts reach today;
    - otherwise the tier can only have come from podcasts, so the row moves to
      "podcaster" with its tier and dates, and Regular gets a row at the tier their
      visit days reach (none if they haven't reached bronze).

    No tier a track actually reached is lowered. New rows are marked seen so nobody is
    told about a badge they already had. Runs once, recorded in data_fixes.
    """
    try:
        from datetime import datetime
        from sqlalchemy.exc import IntegrityError
        from . import badges
        inspector = inspect(engine)
        if not inspector.has_table("user_badges") or not inspector.has_table("users"):
            return
        models.DataFix.__table__.create(bind=engine, checkfirst=True)
        podcasts, visits = badges.BY_KEY["podcaster"], badges.BY_KEY["regular"]
        now = datetime.utcnow()
        moved = added = 0
        try:
            with engine.begin() as conn:
                if conn.execute(text("SELECT 1 FROM data_fixes WHERE name = :name"),
                                {"name": REGULAR_BADGE_FIX}).first():
                    return
                # Claimed first, so a second worker starting at the same moment stops here.
                conn.execute(text("INSERT INTO data_fixes (name, ran_at) VALUES (:name, :now)"),
                             {"name": REGULAR_BADGE_FIX, "now": now})
                rows = conn.execute(text(
                    "SELECT b.id, b.user_id, b.tier, b.earned_at, b.seen_at, COALESCE(u.visit_days, 0) AS visit_days "
                    "FROM user_badges b JOIN users u ON u.id = b.user_id WHERE b.badge = 'regular'"
                )).fetchall()
                if not rows:
                    return
                has_podcaster = {user_id for (user_id,) in conn.execute(text(
                    "SELECT user_id FROM user_badges WHERE badge = 'podcaster'")).fetchall()}
                listened = {}
                if inspector.has_table("podcasts"):
                    listened = {user_id: int(count) for user_id, count in conn.execute(text(
                        "SELECT user_id, COUNT(id) FROM podcasts WHERE listened = :yes GROUP BY user_id"
                    ), {"yes": True}).fetchall()}
                insert = text("INSERT INTO user_badges (user_id, badge, tier, earned_at, seen_at) "
                              "VALUES (:user_id, :badge, :tier, :earned_at, :seen_at)")
                for row in rows:
                    if row.user_id in has_podcaster:
                        continue
                    visit_tier = badges.tier_for(visits, int(row.visit_days or 0))
                    podcast_tier = badges.tier_for(podcasts, listened.get(row.user_id, 0))
                    seen = row.seen_at or now
                    if visit_tier >= row.tier:
                        if podcast_tier:
                            conn.execute(insert, {"user_id": row.user_id, "badge": "podcaster", "tier": podcast_tier,
                                                  "earned_at": row.earned_at, "seen_at": seen})
                            added += 1
                        continue
                    conn.execute(text("UPDATE user_badges SET badge = 'podcaster' WHERE id = :id"), {"id": row.id})
                    moved += 1
                    if visit_tier:
                        conn.execute(insert, {"user_id": row.user_id, "badge": "regular", "tier": visit_tier,
                                              "earned_at": row.earned_at, "seen_at": seen})
                        added += 1
        except IntegrityError:
            return  # another worker ran it
        if moved or added:
            print(f"Split the shared 'regular' badge: {moved} row(s) moved to Podcast Regular, {added} added")
    except Exception as e:
        print(f"Migration warning (regular badge split): {e}")
