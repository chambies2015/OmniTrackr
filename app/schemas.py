"""
Pydantic models (schemas) for the OmniTrackr API.
These define the shape of data accepted/returned by the API.
"""
import unicodedata
from typing import Optional, List, Literal
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from . import text_limits
from .integer_bounds import SQL_INTEGER_MAX


def validate_public_url(value: Optional[str]) -> Optional[str]:
    """Allow only http(s) URLs or same-origin absolute paths for image/link fields."""
    if value is None:
        return value
    stripped = value.strip()
    if stripped == "":
        return None
    lowered = stripped.lower()
    if lowered.startswith(("http://", "https://", "/")) and not lowered.startswith("//"):
        return stripped
    raise ValueError("URL must start with http://, https://, or /")

# ============================================================================
# Authentication & User Schemas
# ============================================================================

class UserBase(BaseModel):
    """Base user schema with common fields."""
    email: str = Field(..., description="User email address")
    username: str = Field(..., min_length=3, max_length=50, description="Username")


class UserCreate(UserBase):
    """Schema for user registration."""
    password: str = Field(..., min_length=6, max_length=128, description="User password (min 6 characters)")
    invite: Optional[str] = Field(None, max_length=64, description="Friend invite token from a /join link")
    weekly_email: bool = Field(False, description="Ticked the weekly email box on the sign-up form")


class UserLogin(BaseModel):
    """Schema for user login."""
    username: str = Field(..., description="Username or email")
    password: str = Field(..., description="Password")


class User(UserBase):
    """Schema for user responses."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    is_active: bool
    is_verified: bool = False
    created_at: Optional[datetime] = None
    profile_picture_url: Optional[str] = None
    has_password: bool = True

class UserUpdate(BaseModel):
    """Schema for updating user information."""
    username: Optional[str] = Field(None, min_length=3, max_length=50)
    email: Optional[str] = None
    password: Optional[str] = Field(None, min_length=6, max_length=128)


class PasswordChange(BaseModel):
    """Schema for changing password."""
    current_password: str = Field("", description="Current password (not needed while an account made with Google has none)")
    new_password: str = Field(..., min_length=6, max_length=128, description="New password (min 6 characters)")


class PasswordReset(BaseModel):
    """One-time reset credential and replacement password, carried in the request body."""
    token: str = Field(..., min_length=1, max_length=2048)
    new_password: str = Field(..., min_length=6, max_length=128)


class EmailChange(BaseModel):
    """Schema for changing email address."""
    new_email: str = Field(..., description="New email address")
    password: str = Field("", description="Current password (not needed while an account made with Google has none)")


class UsernameChange(BaseModel):
    """Schema for changing username."""
    new_username: str = Field(..., min_length=3, max_length=50, description="New username")
    password: str = Field("", description="Current password (not needed while an account made with Google has none)")


class SignupCode(BaseModel):
    """The 6-digit code from the confirm-your-email message, typed on the sign-up card."""
    email: str = Field(..., min_length=3, max_length=320)
    code: str = Field(..., min_length=1, max_length=20)


class TwoFactorLogin(BaseModel):
    """The second sign-in step: an authenticator or recovery code."""
    code: str = Field(..., min_length=1, max_length=32)
    remember_device: bool = False


class TwoFactorPassword(BaseModel):
    """Starting two-factor setup asks for the current password (none for Google-only accounts)."""
    password: str = Field("", max_length=128)


class TwoFactorCode(BaseModel):
    """Confirming setup, or a change that needs a fresh code (plus the password when there is one)."""
    code: str = Field(..., min_length=1, max_length=32)
    password: str = Field("", max_length=128)


class PasskeyPassword(BaseModel):
    """Adding or removing a passkey asks for the current password (none for Google-only accounts)."""
    password: str = Field("", max_length=128)


class PasskeyCredential(BaseModel):
    """What navigator.credentials.create() or .get() returned, as base64url strings."""
    id: str = Field(..., min_length=1, max_length=2048)
    rawId: Optional[str] = Field(None, max_length=2048)
    type: str = Field("public-key", max_length=32)
    response: dict = Field(default_factory=dict)
    authenticatorAttachment: Optional[str] = Field(None, max_length=32)

    @field_validator("response")
    @classmethod
    def _small_enough(cls, value):
        # Responses are a few KB; anything bigger is not a browser talking.
        if sum(len(str(k)) + len(str(v)) for k, v in value.items()) > 256 * 1024:
            raise ValueError("The passkey response is too large.")
        return value


class PasskeyRegistration(BaseModel):
    name: str = Field("", max_length=60)
    credential: PasskeyCredential


class PasskeyRemove(PasskeyPassword):
    pass


class PasskeyRename(BaseModel):
    name: str = Field(..., min_length=1, max_length=60)


class SignOutOthers(BaseModel):
    """Sign out every other browser ("Sign out everywhere else")."""
    password: str = Field("", max_length=128, description="Current password (not needed while an account made with Google has none)")


class AccountDeactivate(BaseModel):
    """Schema for deactivating account."""
    password: str = Field(..., description="Current password for confirmation")


class PrivacySettings(BaseModel):
    """Schema for privacy settings."""
    model_config = ConfigDict(from_attributes=True)

    movies_private: bool = Field(False, description="Make movies private")
    tv_shows_private: bool = Field(False, description="Make TV shows private")
    anime_private: bool = Field(False, description="Make anime private")
    video_games_private: bool = Field(False, description="Make video games private")
    music_private: bool = Field(False, description="Make music private")
    books_private: bool = Field(False, description="Make books private")
    manga_private: bool = Field(False, description="Make manga private")
    podcasts_private: bool = Field(False, description="Make podcasts private")
    audiobooks_private: bool = Field(False, description="Make audiobooks private")
    statistics_private: bool = Field(False, description="Make statistics private")
    
class PrivacySettingsUpdate(BaseModel):
    """Schema for updating privacy settings."""
    movies_private: Optional[bool] = None
    tv_shows_private: Optional[bool] = None
    anime_private: Optional[bool] = None
    video_games_private: Optional[bool] = None
    music_private: Optional[bool] = None
    books_private: Optional[bool] = None
    manga_private: Optional[bool] = None
    podcasts_private: Optional[bool] = None
    audiobooks_private: Optional[bool] = None
    statistics_private: Optional[bool] = None


class TabVisibility(BaseModel):
    """Schema for tab visibility settings."""
    model_config = ConfigDict(from_attributes=True)

    movies_visible: bool = Field(True, description="Show Movies tab")
    tv_shows_visible: bool = Field(True, description="Show TV Shows tab")
    anime_visible: bool = Field(True, description="Show Anime tab")
    video_games_visible: bool = Field(True, description="Show Video Games tab")
    music_visible: bool = Field(True, description="Show Music tab")
    books_visible: bool = Field(True, description="Show Books tab")
    manga_visible: bool = Field(True, description="Show Manga tab")
    podcasts_visible: bool = Field(True, description="Show Podcasts tab")
    audiobooks_visible: bool = Field(True, description="Show Audiobooks tab")
    
class TabVisibilityUpdate(BaseModel):
    """Schema for updating tab visibility settings."""
    movies_visible: Optional[bool] = None
    tv_shows_visible: Optional[bool] = None
    anime_visible: Optional[bool] = None
    video_games_visible: Optional[bool] = None
    music_visible: Optional[bool] = None
    books_visible: Optional[bool] = None
    manga_visible: Optional[bool] = None
    podcasts_visible: Optional[bool] = None
    audiobooks_visible: Optional[bool] = None


# ============================================================================
# Friends & Notifications Schemas
# ============================================================================

class FriendRequestCreate(BaseModel):
    """Schema for creating a friend request."""
    receiver_username: str = Field(..., min_length=3, max_length=50, description="Username of the user to send friend request to")


class SocialUser(BaseModel):
    """Identity shared with other members, without account contact details."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    profile_picture_url: Optional[str] = None


class FriendRequestResponse(BaseModel):
    """Schema for friend request responses."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    sender_id: int
    receiver_id: int
    sender: Optional[SocialUser] = None
    receiver: Optional[SocialUser] = None
    status: str
    created_at: datetime
    expires_at: datetime
    
class FriendRequestAction(BaseModel):
    """Schema for friend request actions (accept/deny)."""
    action: str = Field(..., description="Action to take: 'accept' or 'deny'")


class FriendshipResponse(BaseModel):
    """Schema for friendship responses."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    friend: SocialUser
    created_at: datetime
    
class NotificationResponse(BaseModel):
    """Schema for notification responses."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    type: str
    message: str
    friend_request_id: Optional[int] = None
    link: Optional[str] = None
    created_at: datetime
    read_at: Optional[datetime] = None
    
class UserCount(BaseModel):
    """Schema for user count response."""
    count: int = Field(..., description="Total number of active users")


class NotificationCount(BaseModel):
    """Schema for notification count."""
    count: int


class AccountReactivate(BaseModel):
    """Schema for reactivating account via public endpoint."""
    username: Optional[str] = Field(None, description="Username or email")
    email: Optional[str] = Field(None, description="Email address")
    password: str = Field(..., description="Account password for verification")


class ReturnPromptContext(BaseModel):
    """Ephemeral login context for the private Welcome Back Deck."""
    eligible: bool = False
    days_away: Optional[int] = None
    engagement_token: Optional[str] = None


class Token(BaseModel):
    """JWT token response schema."""
    access_token: str
    token_type: str = "bearer"
    user: User
    return_prompt: ReturnPromptContext = Field(default_factory=ReturnPromptContext)


class TokenData(BaseModel):
    """Schema for decoded token data."""
    username: Optional[str] = None


# ============================================================================
# Movie & TV Show Schemas
# ============================================================================

class MediaWriteValidation(BaseModel):
    """Patch omission is valid; erasing a title or a required privacy flag is not."""

    @field_validator("title", "review_public", check_fields=False)
    @classmethod
    def required_media_value(cls, value):
        if value is None:
            raise ValueError("This field cannot be null")
        if isinstance(value, str) and not value.strip():
            raise ValueError("Title cannot be empty")
        return value


class LibraryTextLimits(BaseModel):
    """New library entries keep titles, names, reviews and links within text_limits.

    Only create schemas use this. Edits are checked against the stored entry instead
    (text_limits.check_update), so text saved before the limits stays editable, and
    imports shorten long text rather than refusing it.
    """

    @model_validator(mode="after")
    def text_within_limits(self):
        message = text_limits.first_problem(
            {field: getattr(self, field) for field in text_limits.LIMITS if field in type(self).model_fields})
        if message:
            raise ValueError(message)
        return self


class RequiredUpdateValues(BaseModel):
    @field_validator("name", "source_type", "allow_uploads", "fields", "field_values", check_fields=False)
    @classmethod
    def reject_null_update(cls, value):
        if value is None:
            raise ValueError("This field cannot be null")
        return value


class MovieBase(BaseModel):
    title: str = Field(..., description="Title of the movie or book")
    director: str = Field(..., description="Director or author")
    year: int = Field(..., ge=0, description="Year of release or publication")
    rating: Optional[float] = Field(
        None, ge=0, le=10, description="Rating out of 10 (0-10.0, one decimal place)"
    )
    watched: Optional[bool] = Field(False, description="Whether it has been watched/read")
    review: Optional[str] = Field(None, description="Optional review/notes for the entry")
    review_public: bool = Field(False, description="Show this review on the public reviews page")
    poster_url: Optional[str] = Field(None, description="URL of the movie poster")

    _validate_poster_url = field_validator("poster_url")(validate_public_url)


class MovieCreate(MovieBase, MediaWriteValidation, LibraryTextLimits):
    year: int = Field(..., ge=0, le=9999)


class MovieUpdate(MediaWriteValidation):
    title: Optional[str] = None
    director: Optional[str] = None
    year: Optional[int] = Field(None, ge=0, le=9999)
    rating: Optional[float] = Field(None, ge=0, le=10)
    watched: Optional[bool] = None
    review: Optional[str] = None
    review_public: Optional[bool] = None
    poster_url: Optional[str] = None

    _validate_poster_url = field_validator("poster_url")(validate_public_url)


class Movie(MovieBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    added_at: Optional[datetime] = None
    # Stored/imported catalog metadata can be incomplete. Creation stays strict.
    director: Optional[str] = None
    year: Optional[int] = Field(None, ge=0)


class TVShowBase(BaseModel):
    title: str = Field(..., description="Title of the TV show")
    year: int = Field(..., ge=0, description="Year of the TV show")
    seasons: Optional[int] = Field(None, ge=0, description="Number of seasons")
    episodes: Optional[int] = Field(None, ge=0, description="Total number of episodes")
    rating: Optional[float] = Field(None, ge=0, le=10, description="Rating out of 10 (0-10.0, one decimal place)")
    watched: Optional[bool] = Field(False, description="Whether it has been watched")
    review: Optional[str] = Field(None, description="Optional review/notes for the entry")
    review_public: bool = Field(False, description="Show this review on the public reviews page")
    poster_url: Optional[str] = Field(None, description="URL of the TV show poster")

    _validate_poster_url = field_validator("poster_url")(validate_public_url)


class TVShowCreate(TVShowBase, MediaWriteValidation, LibraryTextLimits):
    year: int = Field(..., ge=0, le=9999)
    seasons: Optional[int] = Field(None, ge=0, le=SQL_INTEGER_MAX)
    episodes: Optional[int] = Field(None, ge=0, le=SQL_INTEGER_MAX)


class TVShowUpdate(MediaWriteValidation):
    title: Optional[str] = None
    year: Optional[int] = Field(None, ge=0, le=9999)
    seasons: Optional[int] = Field(None, ge=0, le=SQL_INTEGER_MAX)
    episodes: Optional[int] = Field(None, ge=0, le=SQL_INTEGER_MAX)
    rating: Optional[float] = Field(None, ge=0, le=10)
    watched: Optional[bool] = None
    review: Optional[str] = None
    review_public: Optional[bool] = None
    poster_url: Optional[str] = None

    _validate_poster_url = field_validator("poster_url")(validate_public_url)


class TVShow(TVShowBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    added_at: Optional[datetime] = None
    year: Optional[int] = Field(None, ge=0)


class AnimeBase(BaseModel):
    title: str = Field(..., description="Title of the anime")
    year: int = Field(..., ge=0, description="Year of the anime")
    seasons: Optional[int] = Field(None, ge=0, description="Number of seasons")
    episodes: Optional[int] = Field(None, ge=0, description="Total number of episodes")
    rating: Optional[float] = Field(None, ge=0, le=10, description="Rating out of 10 (0-10.0, one decimal place)")
    watched: Optional[bool] = Field(False, description="Whether it has been watched")
    review: Optional[str] = Field(None, description="Optional review/notes for the entry")
    review_public: bool = Field(False, description="Show this review on the public reviews page")
    poster_url: Optional[str] = Field(None, description="URL of the anime poster")

    _validate_poster_url = field_validator("poster_url")(validate_public_url)


class AnimeCreate(AnimeBase, MediaWriteValidation, LibraryTextLimits):
    year: int = Field(..., ge=0, le=9999)
    seasons: Optional[int] = Field(None, ge=0, le=SQL_INTEGER_MAX)
    episodes: Optional[int] = Field(None, ge=0, le=SQL_INTEGER_MAX)


class AnimeUpdate(MediaWriteValidation):
    title: Optional[str] = None
    year: Optional[int] = Field(None, ge=0, le=9999)
    seasons: Optional[int] = Field(None, ge=0, le=SQL_INTEGER_MAX)
    episodes: Optional[int] = Field(None, ge=0, le=SQL_INTEGER_MAX)
    rating: Optional[float] = Field(None, ge=0, le=10)
    watched: Optional[bool] = None
    review: Optional[str] = None
    review_public: Optional[bool] = None
    poster_url: Optional[str] = None

    _validate_poster_url = field_validator("poster_url")(validate_public_url)


class Anime(AnimeBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    added_at: Optional[datetime] = None
    year: Optional[int] = Field(None, ge=0)


class VideoGameBase(BaseModel):
    title: str = Field(..., description="Title of the video game")
    release_date: Optional[datetime] = Field(None, description="Release date of the video game (YYYY-MM-DD)")
    genres: Optional[str] = Field(None, description="Comma-separated genre names")
    rating: Optional[float] = Field(None, ge=0, le=10, description="Rating out of 10 (0-10.0, one decimal place)")
    played: Optional[bool] = Field(False, description="Whether it has been played")
    review: Optional[str] = Field(None, description="Optional review/notes for the entry")
    review_public: bool = Field(False, description="Show this review on the public reviews page")
    cover_art_url: Optional[str] = Field(None, description="URL of the video game cover art")
    rawg_link: Optional[str] = Field(None, description="RAWG game page URL")

    _validate_cover_art_url = field_validator("cover_art_url")(validate_public_url)
    _validate_rawg_link = field_validator("rawg_link")(validate_public_url)


class VideoGameCreate(VideoGameBase, MediaWriteValidation, LibraryTextLimits):
    pass


class VideoGameUpdate(MediaWriteValidation):
    title: Optional[str] = None
    release_date: Optional[datetime] = None
    genres: Optional[str] = None
    rating: Optional[float] = Field(None, ge=0, le=10)
    played: Optional[bool] = None
    review: Optional[str] = None
    review_public: Optional[bool] = None
    cover_art_url: Optional[str] = None
    rawg_link: Optional[str] = None

    _validate_cover_art_url = field_validator("cover_art_url")(validate_public_url)
    _validate_rawg_link = field_validator("rawg_link")(validate_public_url)


class VideoGame(VideoGameBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    added_at: Optional[datetime] = None


class MusicBase(BaseModel):
    title: str = Field(..., description="Title of the album or track")
    artist: str = Field(..., description="Artist name")
    year: int = Field(..., ge=0, description="Year of release")
    genre: Optional[str] = Field(None, description="Music genre")
    rating: Optional[float] = Field(None, ge=0, le=10, description="Rating out of 10 (0-10.0, one decimal place)")
    listened: Optional[bool] = Field(False, description="Whether it has been listened to")
    review: Optional[str] = Field(None, description="Optional review/notes for the entry")
    review_public: bool = Field(False, description="Show this review on the public reviews page")
    cover_art_url: Optional[str] = Field(None, description="URL of the album cover art")

    _validate_cover_art_url = field_validator("cover_art_url")(validate_public_url)


class MusicCreate(MusicBase, MediaWriteValidation, LibraryTextLimits):
    year: int = Field(..., ge=0, le=9999)


class MusicUpdate(MediaWriteValidation):
    title: Optional[str] = None
    artist: Optional[str] = None
    year: Optional[int] = Field(None, ge=0, le=9999)
    genre: Optional[str] = None
    rating: Optional[float] = Field(None, ge=0, le=10)
    listened: Optional[bool] = None
    review: Optional[str] = None
    review_public: Optional[bool] = None
    cover_art_url: Optional[str] = None

    _validate_cover_art_url = field_validator("cover_art_url")(validate_public_url)


class Music(MusicBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    added_at: Optional[datetime] = None
    artist: Optional[str] = None
    year: Optional[int] = Field(None, ge=0)


class BookBase(BaseModel):
    title: str = Field(..., description="Title of the book")
    author: str = Field(..., description="Author name")
    year: int = Field(..., ge=0, description="Year of publication")
    genre: Optional[str] = Field(None, description="Book genre")
    rating: Optional[float] = Field(None, ge=0, le=10, description="Rating out of 10 (0-10.0, one decimal place)")
    read: Optional[bool] = Field(False, description="Whether it has been read")
    review: Optional[str] = Field(None, description="Optional review/notes for the entry")
    review_public: bool = Field(False, description="Show this review on the public reviews page")
    cover_art_url: Optional[str] = Field(None, description="URL of the book cover art")

    _validate_cover_art_url = field_validator("cover_art_url")(validate_public_url)


class BookCreate(BookBase, MediaWriteValidation, LibraryTextLimits):
    year: int = Field(..., ge=0, le=9999)


class BookUpdate(MediaWriteValidation):
    title: Optional[str] = None
    author: Optional[str] = None
    year: Optional[int] = Field(None, ge=0, le=9999)
    genre: Optional[str] = None
    rating: Optional[float] = Field(None, ge=0, le=10)
    read: Optional[bool] = None
    review: Optional[str] = None
    review_public: Optional[bool] = None
    cover_art_url: Optional[str] = None

    _validate_cover_art_url = field_validator("cover_art_url")(validate_public_url)


class Book(BookBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    added_at: Optional[datetime] = None
    author: Optional[str] = None
    year: Optional[int] = Field(None, ge=0)


class MangaBase(BaseModel):
    title: str = Field(..., description="Title of the manga, manhwa or manhua")
    author: Optional[str] = Field(None, description="Author or mangaka")
    year: Optional[int] = Field(None, ge=0, le=9999, description="Year serialization started")
    genre: Optional[str] = Field(None, description="Comma-separated genres")
    volumes: Optional[int] = Field(None, ge=0, le=SQL_INTEGER_MAX, description="Number of volumes")
    chapters: Optional[int] = Field(None, ge=0, le=SQL_INTEGER_MAX, description="Number of chapters")
    rating: Optional[float] = Field(None, ge=0, le=10, description="Rating out of 10 (0-10.0, one decimal place)")
    read: Optional[bool] = Field(False, description="Whether it has been read")
    review: Optional[str] = Field(None, description="Optional review/notes for the entry")
    review_public: bool = Field(False, description="Show this review on the public reviews page")
    cover_art_url: Optional[str] = Field(None, description="URL of the cover art")

    _validate_cover_art_url = field_validator("cover_art_url")(validate_public_url)


class MangaCreate(MangaBase, MediaWriteValidation, LibraryTextLimits):
    pass


class MangaUpdate(MediaWriteValidation):
    title: Optional[str] = None
    author: Optional[str] = None
    year: Optional[int] = Field(None, ge=0, le=9999)
    genre: Optional[str] = None
    volumes: Optional[int] = Field(None, ge=0, le=SQL_INTEGER_MAX)
    chapters: Optional[int] = Field(None, ge=0, le=SQL_INTEGER_MAX)
    rating: Optional[float] = Field(None, ge=0, le=10)
    read: Optional[bool] = None
    review: Optional[str] = None
    review_public: Optional[bool] = None
    cover_art_url: Optional[str] = None

    _validate_cover_art_url = field_validator("cover_art_url")(validate_public_url)


class Manga(MangaBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    added_at: Optional[datetime] = None


class PodcastBase(BaseModel):
    title: str = Field(..., description="Title of the podcast")
    host: Optional[str] = Field(None, description="Host, presenter or publisher")
    year: Optional[int] = Field(None, ge=0, le=9999, description="Year the podcast started")
    genre: Optional[str] = Field(None, description="Comma-separated genres")
    episodes: Optional[int] = Field(None, ge=0, le=SQL_INTEGER_MAX, description="Number of episodes")
    rating: Optional[float] = Field(None, ge=0, le=10, description="Rating out of 10 (0-10.0, one decimal place)")
    listened: Optional[bool] = Field(False, description="Whether it has been listened to (caught up or finished)")
    review: Optional[str] = Field(None, description="Optional review/notes for the entry")
    review_public: bool = Field(False, description="Show this review on the public reviews page")
    cover_art_url: Optional[str] = Field(None, description="URL of the cover art")

    _validate_cover_art_url = field_validator("cover_art_url")(validate_public_url)


class PodcastCreate(PodcastBase, MediaWriteValidation, LibraryTextLimits):
    pass


class PodcastUpdate(MediaWriteValidation):
    title: Optional[str] = None
    host: Optional[str] = None
    year: Optional[int] = Field(None, ge=0, le=9999)
    genre: Optional[str] = None
    episodes: Optional[int] = Field(None, ge=0, le=SQL_INTEGER_MAX)
    rating: Optional[float] = Field(None, ge=0, le=10)
    listened: Optional[bool] = None
    review: Optional[str] = None
    review_public: Optional[bool] = None
    cover_art_url: Optional[str] = None

    _validate_cover_art_url = field_validator("cover_art_url")(validate_public_url)


class Podcast(PodcastBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    added_at: Optional[datetime] = None


class AudiobookBase(BaseModel):
    title: str = Field(..., description="Title of the audiobook")
    author: Optional[str] = Field(None, description="Author")
    narrator: Optional[str] = Field(None, description="Narrator or narrators")
    year: Optional[int] = Field(None, ge=0, le=9999, description="Year the audiobook came out")
    genre: Optional[str] = Field(None, description="Comma-separated genres")
    length_hours: Optional[float] = Field(None, ge=0, le=1000, description="Full runtime in hours")
    rating: Optional[float] = Field(None, ge=0, le=10, description="Rating out of 10 (0-10.0, one decimal place)")
    listened: Optional[bool] = Field(False, description="Whether it has been listened to the end")
    review: Optional[str] = Field(None, description="Optional review/notes for the entry")
    review_public: bool = Field(False, description="Show this review on the public reviews page")
    cover_art_url: Optional[str] = Field(None, description="URL of the cover art")

    _validate_cover_art_url = field_validator("cover_art_url")(validate_public_url)


class AudiobookCreate(AudiobookBase, MediaWriteValidation, LibraryTextLimits):
    pass


class AudiobookUpdate(MediaWriteValidation):
    title: Optional[str] = None
    author: Optional[str] = None
    narrator: Optional[str] = None
    year: Optional[int] = Field(None, ge=0, le=9999)
    genre: Optional[str] = None
    length_hours: Optional[float] = Field(None, ge=0, le=1000)
    rating: Optional[float] = Field(None, ge=0, le=10)
    listened: Optional[bool] = None
    review: Optional[str] = None
    review_public: Optional[bool] = None
    cover_art_url: Optional[str] = None

    _validate_cover_art_url = field_validator("cover_art_url")(validate_public_url)


class Audiobook(AudiobookBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    added_at: Optional[datetime] = None


# ============================================================================
# Private Activity Journal Schemas
# ============================================================================

ACTIVITY_CATEGORIES = {"movies", "tv-shows", "anime", "video-games", "music", "books", "manga", "podcasts", "audiobooks"}
ACTIVITY_ACTIONS = {"started", "progressed", "completed", "revisited", "noted"}


class ActivityEntryCreate(BaseModel):
    category: str
    item_id: int = Field(..., ge=1, le=SQL_INTEGER_MAX)
    action: str = "noted"
    note: Optional[str] = Field(None, max_length=500)
    occurred_at: Optional[datetime] = None

    @field_validator("category")
    @classmethod
    def validate_activity_category(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in ACTIVITY_CATEGORIES:
            raise ValueError("Category must be a supported library category")
        return normalized

    @field_validator("action")
    @classmethod
    def validate_activity_action(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in ACTIVITY_ACTIONS:
            raise ValueError("Action must be started, progressed, completed, revisited, or noted")
        return normalized

    @field_validator("note")
    @classmethod
    def normalize_activity_note(cls, value: Optional[str]) -> Optional[str]:
        return value.strip() or None if value else None


class ActivityEntryUpdate(BaseModel):
    action: Optional[str] = None
    note: Optional[str] = Field(None, max_length=500)
    occurred_at: Optional[datetime] = None

    @field_validator("action")
    @classmethod
    def validate_activity_update_action(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        normalized = value.strip().lower()
        if normalized not in ACTIVITY_ACTIONS:
            raise ValueError("Action must be started, progressed, completed, revisited, or noted")
        return normalized

    @field_validator("note")
    @classmethod
    def normalize_activity_update_note(cls, value: Optional[str]) -> Optional[str]:
        return value.strip() or None if value else None


class ActivityEntry(BaseModel):
    id: int
    category: str
    category_label: str
    item_id: Optional[int] = None
    title: str
    action: str
    action_label: str
    note: Optional[str] = None
    rating: Optional[float] = None
    source: str
    occurred_at: datetime


class ActivityEntryImport(BaseModel):
    category: str
    item_id: Optional[int] = Field(None, ge=1, le=SQL_INTEGER_MAX)
    # Journal titles copy the library title, which had no limit before text_limits, so a
    # backup can hold longer ones. The import keeps them (shortening only past the restore
    # ceiling) instead of refusing the whole file.
    title: str = Field(..., min_length=1)
    action: str
    note: Optional[str] = Field(None, max_length=500)
    rating: Optional[float] = Field(None, ge=0, le=10)
    occurred_at: datetime

    _validate_category = field_validator("category")(ActivityEntryCreate.validate_activity_category.__func__)
    _validate_action = field_validator("action")(ActivityEntryCreate.validate_activity_action.__func__)
    _normalize_note = field_validator("note")(ActivityEntryCreate.normalize_activity_note.__func__)


# Export/Import schemas
class LibraryImportAddedAt(BaseModel):
    """Optional add date carried by a backup file. Missing means unknown."""
    added_at: Optional[datetime] = None


class MovieImport(MovieBase, MediaWriteValidation, LibraryImportAddedAt):
    director: Optional[str] = Field(...)
    year: Optional[int] = Field(..., ge=0, le=9999)


class TVShowImport(TVShowBase, MediaWriteValidation, LibraryImportAddedAt):
    year: Optional[int] = Field(..., ge=0, le=9999)
    seasons: Optional[int] = Field(None, ge=0, le=SQL_INTEGER_MAX)
    episodes: Optional[int] = Field(None, ge=0, le=SQL_INTEGER_MAX)


class AnimeImport(AnimeBase, MediaWriteValidation, LibraryImportAddedAt):
    year: Optional[int] = Field(..., ge=0, le=9999)
    seasons: Optional[int] = Field(None, ge=0, le=SQL_INTEGER_MAX)
    episodes: Optional[int] = Field(None, ge=0, le=SQL_INTEGER_MAX)


class MusicImport(MusicBase, MediaWriteValidation, LibraryImportAddedAt):
    artist: Optional[str] = Field(...)
    year: Optional[int] = Field(..., ge=0, le=9999)


class BookImport(BookBase, MediaWriteValidation, LibraryImportAddedAt):
    author: Optional[str] = Field(...)
    year: Optional[int] = Field(..., ge=0, le=9999)


class VideoGameImport(VideoGameBase, MediaWriteValidation, LibraryImportAddedAt):
    pass


class MangaImport(MangaBase, MediaWriteValidation, LibraryImportAddedAt):
    pass


class PodcastImport(PodcastBase, MediaWriteValidation, LibraryImportAddedAt):
    pass


class AudiobookImport(AudiobookBase, MediaWriteValidation, LibraryImportAddedAt):
    pass


class ExportData(BaseModel):
    """Schema for exporting all data from OmniTrackr"""
    model_config = ConfigDict(from_attributes=True)

    movies: List[Movie] = Field(..., description="List of all movies")
    tv_shows: List[TVShow] = Field(..., description="List of all TV shows")
    anime: List[Anime] = Field(..., description="List of all anime")
    video_games: List[VideoGame] = Field(..., description="List of all video games")
    music: List[Music] = Field(..., description="List of all music")
    books: List[Book] = Field(..., description="List of all books")
    manga: List[Manga] = Field(default=[], description="List of all manga")
    podcasts: List[Podcast] = Field(default=[], description="List of all podcasts")
    audiobooks: List[Audiobook] = Field(default=[], description="List of all audiobooks")
    custom_tabs: List[dict] = Field(default=[], description="List of all custom tabs with their items")
    activities: List[ActivityEntry] = Field(default=[], description="Private activity journal entries")
    collections: List[dict] = Field(default=[], description="Private cross-media collections and curator notes")
    progress_checkpoints: List[dict] = Field(default_factory=list, description="Private episode and reading checkpoints")
    title_origins: List[dict] = Field(default_factory=list, description="Private notes on who recommended each title and why it was added")
    library_tags: List[dict] = Field(default_factory=list, description="Private tags, one entry per tagged title")
    saved_views: List[dict] = Field(default_factory=list, description="Saved shelf views: name and filters")
    game_playtimes: List[dict] = Field(default_factory=list, description="Minutes played per game, from Steam imports")
    episode_notes: List[dict] = Field(default_factory=list, description="Private episode ratings and notes, one entry per show")
    export_metadata: dict = Field(..., description="Export metadata including timestamp and version")
    
# Far above any real library, but keeps one request from queueing millions of row writes.
MAX_IMPORT_LIST_ITEMS = 20000


class ImportData(BaseModel):
    """Schema for importing data into OmniTrackr"""
    model_config = ConfigDict(from_attributes=True)

    movies: List[MovieImport] = Field(default=[], max_length=MAX_IMPORT_LIST_ITEMS, description="Movies to import")
    tv_shows: List[TVShowImport] = Field(default=[], max_length=MAX_IMPORT_LIST_ITEMS, description="TV shows to import")
    anime: List[AnimeImport] = Field(default=[], max_length=MAX_IMPORT_LIST_ITEMS, description="Anime to import")
    video_games: List[VideoGameImport] = Field(default=[], max_length=MAX_IMPORT_LIST_ITEMS, description="Video games to import")
    music: List[MusicImport] = Field(default=[], max_length=MAX_IMPORT_LIST_ITEMS, description="Music to import")
    books: List[BookImport] = Field(default=[], max_length=MAX_IMPORT_LIST_ITEMS, description="Books to import")
    manga: List[MangaImport] = Field(default=[], max_length=MAX_IMPORT_LIST_ITEMS, description="Manga to import (optional for backward compatibility)")
    podcasts: List[PodcastImport] = Field(default=[], max_length=MAX_IMPORT_LIST_ITEMS, description="Podcasts to import (optional for backward compatibility)")
    audiobooks: List[AudiobookImport] = Field(default=[], max_length=MAX_IMPORT_LIST_ITEMS, description="Audiobooks to import (optional for backward compatibility)")
    custom_tabs: List[dict] = Field(default=[], max_length=MAX_IMPORT_LIST_ITEMS, description="Custom tabs to import (optional for backward compatibility)")
    activities: List[ActivityEntryImport] = Field(default=[], max_length=MAX_IMPORT_LIST_ITEMS, description="Activity journal entries (optional for backward compatibility)")
    collections: List[dict] = Field(default=[], max_length=MAX_IMPORT_LIST_ITEMS, description="Collections to restore privately (optional for backward compatibility)")
    progress_checkpoints: List[dict] = Field(default_factory=list, max_length=10000, description="Checkpoints to restore only where no saved progress exists")
    title_origins: List[dict] = Field(default_factory=list, max_length=MAX_IMPORT_LIST_ITEMS, description="Why-I-added-it notes, restored only on titles that have none")
    library_tags: List[dict] = Field(default_factory=list, max_length=MAX_IMPORT_LIST_ITEMS, description="Tags added to matching titles alongside the ones they have")
    saved_views: List[dict] = Field(default_factory=list, max_length=200, description="Saved shelf views, restored when the name is free")
    game_playtimes: List[dict] = Field(default_factory=list, max_length=MAX_IMPORT_LIST_ITEMS, description="Minutes played per game, restored on games that have none")
    episode_notes: List[dict] = Field(default_factory=list, max_length=MAX_IMPORT_LIST_ITEMS, description="Episode ratings and notes, added beside the ones a show already has")
    
class ImportResult(BaseModel):
    """Schema for import operation results"""
    model_config = ConfigDict(from_attributes=True)

    movies_created: int = Field(..., description="Number of movies created")
    movies_updated: int = Field(..., description="Number of movies updated")
    tv_shows_created: int = Field(..., description="Number of TV shows created")
    tv_shows_updated: int = Field(..., description="Number of TV shows updated")
    anime_created: int = Field(..., description="Number of anime created")
    anime_updated: int = Field(..., description="Number of anime updated")
    video_games_created: int = Field(..., description="Number of video games created")
    video_games_updated: int = Field(..., description="Number of video games updated")
    music_created: int = Field(..., description="Number of music created")
    music_updated: int = Field(..., description="Number of music updated")
    books_created: int = Field(..., description="Number of books created")
    books_updated: int = Field(..., description="Number of books updated")
    manga_created: int = Field(default=0, description="Number of manga created")
    manga_updated: int = Field(default=0, description="Number of manga updated")
    podcasts_created: int = Field(default=0, description="Number of podcasts created")
    podcasts_updated: int = Field(default=0, description="Number of podcasts updated")
    audiobooks_created: int = Field(default=0, description="Number of audiobooks created")
    audiobooks_updated: int = Field(default=0, description="Number of audiobooks updated")
    custom_tabs_created: int = Field(default=0, description="Number of custom tabs created")
    custom_tabs_updated: int = Field(default=0, description="Number of custom tabs updated")
    activities_created: int = Field(default=0, description="Number of journal entries created")
    activities_skipped: int = Field(default=0, description="Number of duplicate journal entries skipped")
    collections_created: int = Field(default=0, description="Number of private collections restored")
    collections_skipped: int = Field(default=0, description="Number of existing or invalid collections skipped")
    progress_created: int = Field(default=0, description="Number of private checkpoints restored")
    progress_skipped: int = Field(default=0, description="Existing, ambiguous, unavailable or invalid checkpoints skipped")
    origins_created: int = Field(default=0, description="Number of why-I-added-it notes restored")
    origins_skipped: int = Field(default=0, description="Existing, ambiguous, unavailable or invalid why-I-added-it notes skipped")
    tags_created: int = Field(default=0, description="Number of tags added to titles")
    tags_skipped: int = Field(default=0, description="Tags already on the title, over the limit, unmatched or invalid")
    views_created: int = Field(default=0, description="Number of saved views restored")
    views_skipped: int = Field(default=0, description="Saved views with a name already in use, over the limit or invalid")
    playtimes_created: int = Field(default=0, description="Games given their backed-up playtime")
    playtimes_skipped: int = Field(default=0, description="Playtime rows with no single matching game, or a game that already has playtime")
    episode_notes_created: int = Field(default=0, description="Episode ratings and notes restored")
    episode_notes_skipped: int = Field(default=0, description="Episode entries already saved, unmatched, over the limit or invalid")
    shortened: int = Field(default=0, description="Titles, names and reviews shortened (or links left out) to fit the length limits")
    errors: List[str] = Field(default=[], description="List of errors encountered during import")
    
# Statistics schemas
class WatchStatistics(BaseModel):
    """Schema for watch statistics"""
    total_movies: int = Field(..., description="Total number of movies")
    watched_movies: int = Field(..., description="Number of watched movies")
    unwatched_movies: int = Field(..., description="Number of unwatched movies")
    total_tv_shows: int = Field(..., description="Total number of TV shows")
    watched_tv_shows: int = Field(..., description="Number of watched TV shows")
    unwatched_tv_shows: int = Field(..., description="Number of unwatched TV shows")
    total_anime: int = Field(..., description="Total number of anime")
    watched_anime: int = Field(..., description="Number of watched anime")
    unwatched_anime: int = Field(..., description="Number of unwatched anime")
    total_video_games: int = Field(..., description="Total number of video games")
    played_video_games: int = Field(..., description="Number of played video games")
    unplayed_video_games: int = Field(..., description="Number of unplayed video games")
    total_music: int = Field(..., description="Total number of music")
    listened_music: int = Field(..., description="Number of listened music")
    unlistened_music: int = Field(..., description="Number of unlistened music")
    total_books: int = Field(..., description="Total number of books")
    read_books: int = Field(..., description="Number of read books")
    unread_books: int = Field(..., description="Number of unread books")
    total_manga: int = Field(default=0, description="Total number of manga")
    read_manga: int = Field(default=0, description="Number of read manga")
    unread_manga: int = Field(default=0, description="Number of unread manga")
    total_podcasts: int = Field(default=0, description="Total number of podcasts")
    listened_podcasts: int = Field(default=0, description="Number of listened podcasts")
    unlistened_podcasts: int = Field(default=0, description="Number of unlistened podcasts")
    total_audiobooks: int = Field(default=0, description="Total number of audiobooks")
    listened_audiobooks: int = Field(default=0, description="Number of finished audiobooks")
    unlistened_audiobooks: int = Field(default=0, description="Number of unfinished audiobooks")
    total_items: int = Field(..., description="Total number of items")
    watched_items: int = Field(..., description="Number of watched/played/listened/read items")
    unwatched_items: int = Field(..., description="Number of unwatched/unplayed/unlistened/unread items")
    completion_percentage: float = Field(..., description="Percentage of items watched/played/listened/read")


class RatingItem(BaseModel):
    """Schema for rated items in statistics"""
    title: str = Field(..., description="Title of the item")
    type: str = Field(..., description="Type (Movie or TV Show)")
    rating: float = Field(..., description="Rating of the item")


class RatingStatistics(BaseModel):
    """Schema for rating statistics"""
    average_rating: float = Field(..., description="Average rating across all items")
    total_rated_items: int = Field(..., description="Total number of rated items")
    rating_distribution: dict = Field(..., description="Distribution of ratings 1-10")
    highest_rated: List[RatingItem] = Field(..., description="Highest rated items")
    lowest_rated: List[RatingItem] = Field(..., description="Lowest rated items")


class YearStatistics(BaseModel):
    """Schema for year-based statistics"""
    movies_by_year: dict = Field(..., description="Movies count by year")
    tv_shows_by_year: dict = Field(..., description="TV shows count by year")
    anime_by_year: dict = Field(..., description="Anime count by year")
    video_games_by_year: dict = Field(..., description="Video games count by year")
    music_by_year: dict = Field(..., description="Music count by year")
    books_by_year: dict = Field(..., description="Books count by year")
    manga_by_year: dict = Field(default_factory=dict, description="Manga count by year")
    podcasts_by_year: dict = Field(default_factory=dict, description="Podcast count by year")
    audiobooks_by_year: dict = Field(default_factory=dict, description="Audiobook count by year")
    all_years: List[int] = Field(..., description="All years in the collection")
    decade_stats: dict = Field(..., description="Statistics by decade")
    oldest_year: Optional[int] = Field(None, description="Oldest year in collection")
    newest_year: Optional[int] = Field(None, description="Newest year in collection")


class DirectorItem(BaseModel):
    """Schema for director statistics"""
    director: str = Field(..., description="Director name")
    count: int = Field(..., description="Number of movies")
    avg_rating: Optional[float] = Field(None, description="Average rating (for rated directors)")


class DirectorStatistics(BaseModel):
    """Schema for director statistics"""
    top_directors: List[DirectorItem] = Field(..., description="Directors with most movies")
    highest_rated_directors: List[DirectorItem] = Field(..., description="Directors with highest average ratings")


class StatisticsDashboard(BaseModel):
    """Complete statistics dashboard schema"""
    watch_stats: WatchStatistics = Field(..., description="Watch statistics")
    rating_stats: RatingStatistics = Field(..., description="Rating statistics")
    year_stats: YearStatistics = Field(..., description="Year-based statistics")
    director_stats: DirectorStatistics = Field(..., description="Director statistics")
    generated_at: str = Field(..., description="Timestamp when statistics were generated")


class CategoryWatchStatistics(BaseModel):
    """Schema for category-specific watch statistics"""
    total_items: int = Field(..., description="Total number of items")
    watched_items: int = Field(..., description="Number of watched/played items")
    unwatched_items: int = Field(..., description="Number of unwatched/unplayed items")
    completion_percentage: float = Field(..., description="Percentage of items watched/played")


class CategoryRatingStatistics(BaseModel):
    """Schema for category-specific rating statistics"""
    average_rating: float = Field(..., description="Average rating")
    total_rated_items: int = Field(..., description="Total number of rated items")
    rating_distribution: dict = Field(..., description="Distribution of ratings 1-10")
    highest_rated: List[RatingItem] = Field(..., description="Highest rated items")
    lowest_rated: List[RatingItem] = Field(..., description="Lowest rated items")


class CategoryYearStatistics(BaseModel):
    """Schema for category-specific year statistics"""
    items_by_year: dict = Field(..., description="Items count by year")
    all_years: List[int] = Field(..., description="All years in the collection")
    decade_stats: dict = Field(..., description="Statistics by decade")
    oldest_year: Optional[int] = Field(None, description="Oldest year in collection")
    newest_year: Optional[int] = Field(None, description="Newest year in collection")


class SeasonsEpisodesItem(BaseModel):
    """Schema for show with seasons/episodes"""
    title: str = Field(..., description="Title of the show")
    seasons: Optional[int] = Field(None, description="Number of seasons")
    episodes: Optional[int] = Field(None, description="Number of episodes")


class SeasonsEpisodesStatistics(BaseModel):
    """Schema for seasons/episodes statistics"""
    total_seasons: int = Field(..., description="Total seasons across all shows")
    total_episodes: int = Field(..., description="Total episodes across all shows")
    average_seasons: float = Field(..., description="Average seasons per show")
    average_episodes: float = Field(..., description="Average episodes per show")
    shows_with_most_seasons: List[SeasonsEpisodesItem] = Field(..., description="Shows with most seasons")
    shows_with_most_episodes: List[SeasonsEpisodesItem] = Field(..., description="Shows with most episodes")


class GenreItem(BaseModel):
    """Schema for genre statistics"""
    genre: str = Field(..., description="Genre name")
    count: int = Field(..., description="Number of games with this genre")


class GenreStatistics(BaseModel):
    """Schema for genre statistics"""
    genre_distribution: dict = Field(..., description="Distribution of genres (genre: count)")
    top_genres: List[GenreItem] = Field(..., description="Top genres by count")
    most_played_genres: List[GenreItem] = Field(..., description="Most played genres")


class MovieStatistics(BaseModel):
    """Schema for movie-specific statistics"""
    watch_stats: CategoryWatchStatistics = Field(..., description="Watch statistics")
    rating_stats: CategoryRatingStatistics = Field(..., description="Rating statistics")
    year_stats: CategoryYearStatistics = Field(..., description="Year-based statistics")
    director_stats: DirectorStatistics = Field(..., description="Director statistics")


class TVShowStatistics(BaseModel):
    """Schema for TV show-specific statistics"""
    watch_stats: CategoryWatchStatistics = Field(..., description="Watch statistics")
    rating_stats: CategoryRatingStatistics = Field(..., description="Rating statistics")
    year_stats: CategoryYearStatistics = Field(..., description="Year-based statistics")
    seasons_episodes_stats: SeasonsEpisodesStatistics = Field(..., description="Seasons/episodes statistics")


class AnimeStatistics(BaseModel):
    """Schema for anime-specific statistics"""
    watch_stats: CategoryWatchStatistics = Field(..., description="Watch statistics")
    rating_stats: CategoryRatingStatistics = Field(..., description="Rating statistics")
    year_stats: CategoryYearStatistics = Field(..., description="Year-based statistics")
    seasons_episodes_stats: SeasonsEpisodesStatistics = Field(..., description="Seasons/episodes statistics")


class VideoGameStatistics(BaseModel):
    """Schema for video game-specific statistics"""
    watch_stats: CategoryWatchStatistics = Field(..., description="Watch statistics")
    rating_stats: CategoryRatingStatistics = Field(..., description="Rating statistics")
    year_stats: CategoryYearStatistics = Field(..., description="Year-based statistics")
    genre_stats: GenreStatistics = Field(..., description="Genre statistics")


class MusicStatistics(BaseModel):
    """Schema for music-specific statistics"""
    watch_stats: CategoryWatchStatistics = Field(..., description="Watch statistics")
    rating_stats: CategoryRatingStatistics = Field(..., description="Rating statistics")
    year_stats: CategoryYearStatistics = Field(..., description="Year-based statistics")


class BookStatistics(BaseModel):
    """Schema for book-specific statistics"""
    watch_stats: CategoryWatchStatistics = Field(..., description="Watch statistics")
    rating_stats: CategoryRatingStatistics = Field(..., description="Rating statistics")
    year_stats: CategoryYearStatistics = Field(..., description="Year-based statistics")


class MangaStatistics(BaseModel):
    """Schema for manga-specific statistics"""
    watch_stats: CategoryWatchStatistics = Field(..., description="Read statistics")
    rating_stats: CategoryRatingStatistics = Field(..., description="Rating statistics")
    year_stats: CategoryYearStatistics = Field(..., description="Year-based statistics")
    genre_stats: GenreStatistics = Field(..., description="Genre statistics")
    total_volumes: int = Field(0, description="Volumes across the library")
    total_chapters: int = Field(0, description="Chapters across the library")
    volumes_read: int = Field(0, description="Volumes across finished series")
    chapters_read: int = Field(0, description="Chapters across finished series")


class PodcastStatistics(BaseModel):
    """Schema for podcast-specific statistics"""
    watch_stats: CategoryWatchStatistics = Field(..., description="Listen statistics")
    rating_stats: CategoryRatingStatistics = Field(..., description="Rating statistics")
    year_stats: CategoryYearStatistics = Field(..., description="Year-based statistics")
    genre_stats: GenreStatistics = Field(..., description="Genre statistics")
    total_episodes: int = Field(0, description="Episodes across the library")
    episodes_listened: int = Field(0, description="Episodes across podcasts marked listened")


class AudiobookStatistics(BaseModel):
    """Schema for audiobook-specific statistics"""
    watch_stats: CategoryWatchStatistics = Field(..., description="Listen statistics")
    rating_stats: CategoryRatingStatistics = Field(..., description="Rating statistics")
    year_stats: CategoryYearStatistics = Field(..., description="Year-based statistics")
    genre_stats: GenreStatistics = Field(..., description="Genre statistics")
    total_hours: float = Field(0, description="Hours across the library")
    hours_listened: float = Field(0, description="Hours across audiobooks marked listened")


# ============================================================================
# Friend Profile Schemas
# ============================================================================

class FriendProfileSummary(BaseModel):
    """Schema for friend profile summary (counts only)."""
    username: str = Field(..., description="Friend's username")
    movies_count: Optional[int] = Field(None, description="Number of movies (if not private)")
    tv_shows_count: Optional[int] = Field(None, description="Number of TV shows (if not private)")
    anime_count: Optional[int] = Field(None, description="Number of anime (if not private)")
    video_games_count: Optional[int] = Field(None, description="Number of video games (if not private)")
    music_count: Optional[int] = Field(None, description="Number of music (if not private)")
    books_count: Optional[int] = Field(None, description="Number of books (if not private)")
    manga_count: Optional[int] = Field(None, description="Number of manga (if not private)")
    podcasts_count: Optional[int] = Field(None, description="Number of podcasts (if not private)")
    audiobooks_count: Optional[int] = Field(None, description="Number of audiobooks (if not private)")
    statistics_available: Optional[bool] = Field(None, description="Whether statistics are available (if not private)")
    movies_private: bool = Field(..., description="Whether movies are private")
    tv_shows_private: bool = Field(..., description="Whether TV shows are private")
    anime_private: bool = Field(..., description="Whether anime are private")
    video_games_private: bool = Field(..., description="Whether video games are private")
    music_private: bool = Field(..., description="Whether music are private")
    books_private: bool = Field(..., description="Whether books are private")
    manga_private: bool = Field(False, description="Whether manga are private")
    podcasts_private: bool = Field(False, description="Whether podcasts are private")
    audiobooks_private: bool = Field(False, description="Whether audiobooks are private")
    statistics_private: bool = Field(..., description="Whether statistics are private")


class FriendMoviesResponse(BaseModel):
    """Schema for friend's movies list."""
    movies: List[Movie] = Field(..., description="List of friend's movies")
    count: int = Field(..., description="Total number of movies")


class FriendTVShowsResponse(BaseModel):
    """Schema for friend's TV shows list."""
    tv_shows: List[TVShow] = Field(..., description="List of friend's TV shows")
    count: int = Field(..., description="Total number of TV shows")


class FriendAnimeResponse(BaseModel):
    """Schema for friend's anime list."""
    anime: List[Anime] = Field(..., description="List of friend's anime")
    count: int = Field(..., description="Total number of anime")


class FriendVideoGamesResponse(BaseModel):
    """Schema for friend's video games list."""
    video_games: List[VideoGame] = Field(..., description="List of friend's video games")
    count: int = Field(..., description="Total number of video games")


class FriendMusicResponse(BaseModel):
    """Schema for friend's music list."""
    music: List[Music] = Field(..., description="List of friend's music")
    count: int = Field(..., description="Total number of music")


class FriendBooksResponse(BaseModel):
    """Schema for friend's books list."""
    books: List[Book] = Field(..., description="List of friend's books")
    count: int = Field(..., description="Total number of books")


class FriendMangaResponse(BaseModel):
    """Schema for friend's manga list."""
    manga: List[Manga] = Field(..., description="List of friend's manga")
    count: int = Field(..., description="Total number of manga")


class FriendPodcastsResponse(BaseModel):
    """Schema for friend's podcast list."""
    podcasts: List[Podcast] = Field(..., description="List of friend's podcasts")
    count: int = Field(..., description="Total number of podcasts")


class FriendAudiobooksResponse(BaseModel):
    """Schema for friend's audiobook list."""
    audiobooks: List[Audiobook] = Field(..., description="List of friend's audiobooks")
    count: int = Field(..., description="Total number of audiobooks")


class FriendStatisticsResponse(BaseModel):
    """Schema for friend's statistics (compact version)."""
    watch_stats: WatchStatistics = Field(..., description="Watch statistics")
    rating_stats: RatingStatistics = Field(..., description="Rating statistics")
    generated_at: str = Field(..., description="Timestamp when statistics were generated")


class CustomTabFieldCreate(BaseModel):
    key: str = Field(..., min_length=1, max_length=50, description="Field key (e.g., 'year', 'director')")
    label: str = Field(..., min_length=1, max_length=100, description="Field label for display")
    field_type: str = Field(..., description="Field type: text, number, date, boolean, rating, review, status")
    required: bool = Field(False, description="Whether field is required")
    order: int = Field(0, ge=0, le=SQL_INTEGER_MAX, description="Display order")


class CustomTabField(CustomTabFieldCreate):
    model_config = ConfigDict(from_attributes=True)

    id: int
    tab_id: int
    order: int = Field(0, ge=0, description="Display order")


class CustomTabCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100, description="Tab name")
    source_type: str = Field("none", description="Metadata source: omdb, jikan, rawg, or none")
    allow_uploads: bool = Field(True, description="Allow poster uploads")
    fields: List[CustomTabFieldCreate] = Field(default=[], max_length=30, description="Field definitions")


class CustomTabUpdate(RequiredUpdateValues):
    name: Optional[str] = Field(None, min_length=1, max_length=100)
    source_type: Optional[str] = None
    allow_uploads: Optional[bool] = None
    fields: Optional[List[CustomTabFieldCreate]] = None


class CustomTab(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    name: str
    slug: str
    source_type: str
    allow_uploads: bool
    created_at: Optional[datetime] = None
    fields: List[CustomTabField] = Field(default=[])
    
class CustomTabItemCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=500, description="Item title")
    field_values: dict = Field(default={}, description="Field values as key-value pairs")
    poster_url: Optional[str] = Field(None, max_length=2000, description="Poster image URL")

    _validate_poster_url = field_validator("poster_url")(validate_public_url)


class CustomTabItemUpdate(RequiredUpdateValues):
    title: Optional[str] = Field(None, min_length=1, max_length=500)
    field_values: Optional[dict] = None
    poster_url: Optional[str] = Field(None, max_length=2000)

    _validate_poster_url = field_validator("poster_url")(validate_public_url)


class CustomTabItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    tab_id: int
    title: str
    field_values: Optional[dict] = None
    poster_url: Optional[str] = None
    created_at: Optional[datetime] = None
    
# ============================================================================
# Next Up Queue Schemas
# ============================================================================

NEXT_UP_CATEGORIES = {"movies", "tv-shows", "anime", "video-games", "music", "books", "manga", "podcasts", "audiobooks"}


class NextUpItemCreate(BaseModel):
    category: str = Field(..., description="Library category for the queued item")
    item_id: int = Field(..., ge=1, le=SQL_INTEGER_MAX, description="ID of the existing library item")

    @field_validator("category")
    @classmethod
    def validate_category(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in NEXT_UP_CATEGORIES:
            raise ValueError("Category must be a supported library category")
        return normalized


class NextUpItemMove(BaseModel):
    position: int = Field(..., ge=0, le=SQL_INTEGER_MAX, description="Zero-based queue position")


class NextUpItem(BaseModel):
    id: int
    category: str
    item_id: int
    title: str
    category_label: str
    position: int
    available: bool = True
    progress: Optional[dict] = None
    episode_progress: Optional[dict] = None
    finished: bool = False
    image: Optional[str] = None
    started_at: Optional[str] = None
    now_label: Optional[str] = None


class NextUpSuggestion(BaseModel):
    category: str
    item_id: int
    title: str
    category_label: str
    image: Optional[str] = None
    # A lighter copy of the cover for the small suggestion tile; `image` stays the stored cover.
    image_small: Optional[str] = None


class NextUpFinished(BaseModel):
    category: str
    item_id: int
    title: str
    was_finished: bool


class ReturnPromptEngagement(BaseModel):
    """One anonymous aggregate counter update from the Welcome Back Deck."""
    action: Literal["shown", "opened", "dismissed"]
    engagement_token: str = Field(..., min_length=32, max_length=512)


# ============================================================================
# Recommendation Postcard Schemas
# ============================================================================

RECOMMENDATION_CATEGORIES = {"movies", "tv-shows", "anime", "video-games", "music", "books", "manga", "podcasts", "audiobooks"}


class RecommendationRequestCreate(BaseModel):
    prompt: str = Field(..., min_length=10, max_length=280)
    categories: List[str] = Field(..., min_length=1, max_length=len(RECOMMENDATION_CATEGORIES))
    expires_in_days: int = Field(7, ge=1, le=30)
    max_responses: int = Field(10, ge=3, le=20)

    @field_validator("prompt")
    @classmethod
    def clean_prompt(cls, value: str) -> str:
        return " ".join(value.split())

    @field_validator("categories")
    @classmethod
    def validate_categories(cls, value: List[str]) -> List[str]:
        normalized = list(dict.fromkeys(category.strip().lower() for category in value))
        if any(category not in RECOMMENDATION_CATEGORIES for category in normalized):
            raise ValueError("Categories must use built-in media types")
        return normalized


class RecommendationSubmissionCreate(BaseModel):
    guest_name: str = Field(..., min_length=1, max_length=50)
    category: str
    title: str = Field(..., min_length=1, max_length=200)
    # A note is welcome but no longer required (Dec 2026): a title alone is still a pick.
    reason: str = Field("", max_length=500)
    website: Optional[str] = Field(None, max_length=200, description="Spam-trap field; leave blank")
    # Filled when the title came from the search on the page; checked again on the server.
    year: Optional[int] = Field(None, ge=1000, le=2200)
    creator: Optional[str] = Field(None, max_length=120)
    image: Optional[str] = Field(None, max_length=600)

    @field_validator("guest_name", "title", "reason")
    @classmethod
    def clean_text(cls, value: str) -> str:
        return " ".join(value.split())

    @field_validator("guest_name", "title")
    @classmethod
    def not_blank(cls, value: str) -> str:
        # Zero-width and other invisible format characters alone count as blank: the owner's bell
        # would otherwise read " recommended Arrival" from nobody.
        if not value or not any(unicodedata.category(char) != "Cf" for char in value):
            raise ValueError("Can't be blank")
        return value

    @field_validator("creator")
    @classmethod
    def clean_creator(cls, value: Optional[str]) -> Optional[str]:
        value = " ".join((value or "").split())
        return value or None

    @field_validator("category")
    @classmethod
    def validate_category(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in RECOMMENDATION_CATEGORIES:
            raise ValueError("Category must be a supported media type")
        return normalized


class RecommendationFriendSubmissionCreate(BaseModel):
    category: str
    title: str = Field(..., min_length=1, max_length=200)
    reason: str = Field("", max_length=500)

    _clean_title = field_validator("title")(RecommendationSubmissionCreate.clean_text.__func__)
    _clean_reason = field_validator("reason")(RecommendationSubmissionCreate.clean_text.__func__)
    _validate_category = field_validator("category")(RecommendationSubmissionCreate.validate_category.__func__)


class RecommendMeUpdate(BaseModel):
    """Changes to a member's standing "Recommend me something" link; anything left out stays as it is."""
    prompt: Optional[str] = Field(None, min_length=10, max_length=280)
    categories: Optional[List[str]] = Field(None, min_length=1, max_length=len(RECOMMENDATION_CATEGORIES))
    on_profile: Optional[bool] = None
    open: Optional[bool] = None

    @field_validator("prompt")
    @classmethod
    def clean_prompt(cls, value: Optional[str]) -> Optional[str]:
        return " ".join(value.split()) if value else value

    @field_validator("categories")
    @classmethod
    def validate_categories(cls, value):
        if value is None:
            return value
        return RecommendationRequestCreate.validate_categories.__func__(cls, value)


class RecommendationInviteCreate(BaseModel):
    friend_id: int = Field(..., ge=1, le=SQL_INTEGER_MAX)


class RecommendationTriage(BaseModel):
    action: Literal["save", "library", "next-up", "dismiss"]


# ============================================================================
# Completion Moment Schemas
# ============================================================================

class CompletionMomentCreate(NextUpItemCreate):
    """Reference an already-finished library item for a private reflection."""


class CompletionMomentUpdate(BaseModel):
    takeaway: Optional[str] = Field(None, max_length=500, description="A short private takeaway")
    favorite: Optional[bool] = Field(None, description="Whether this was a personal favorite")

    @field_validator("takeaway")
    @classmethod
    def normalize_takeaway(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return value.strip() or None


class CompletionMoment(BaseModel):
    id: int
    category: str
    category_label: str
    item_id: int
    title: str
    rating: Optional[float] = None
    takeaway: Optional[str] = None
    favorite: bool = False
    completed_at: datetime
    # Whether the library entry already has a written review (the finish modal then
    # skips its "share a review" step instead of offering to overwrite it).
    has_review: Optional[bool] = None
    # The title's discussion board, when its title page exists: {"url", "count"} (Nov 2026).
    talk: Optional[dict] = None


class CompletionReview(BaseModel):
    """A review written from the finish modal, saved onto the finished library entry."""
    review: str = Field(..., min_length=1)
    public: bool = False
    spoilers: bool = False

    @field_validator("review")
    @classmethod
    def normalize_review(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Write a few words first")
        return value

    @model_validator(mode="after")
    def review_within_limit(self):
        # Only ever a new review (an existing one is never replaced from here).
        message = text_limits.problem("review", self.review)
        if message:
            raise ValueError(message)
        return self


# ============================================================================
# Cross-media Collection Schemas
# ============================================================================

# Introductions were capped at 500 characters until Nov 29 2026. The column is Text, so a longer
# limit changes no stored list; it leaves room for an introduction search engines will keep.
COLLECTION_INTRO_MAX = 1200


class CollectionCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=80, description="Collection name")
    description: Optional[str] = Field(None, max_length=COLLECTION_INTRO_MAX, description="Optional private collection note")
    cover_url: Optional[str] = Field(None, max_length=1000, description="Optional public collection artwork URL")
    ranked: bool = Field(False, description="Show the list as a ranking (#1, #2, #3) when shared")

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Collection name cannot be blank")
        return normalized

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value: Optional[str]) -> Optional[str]:
        return value.strip() or None if value else None

    _validate_cover_url = field_validator("cover_url")(validate_public_url)


class CollectionUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=80)
    description: Optional[str] = Field(None, max_length=COLLECTION_INTRO_MAX)
    cover_url: Optional[str] = Field(None, max_length=1000)
    is_public: Optional[bool] = None
    ranked: Optional[bool] = None

    _validate_cover_url = field_validator("cover_url")(validate_public_url)


class CollectionItemCreate(NextUpItemCreate):
    """Add one existing media record to a collection."""


class CollectionItemMove(BaseModel):
    position: int = Field(..., ge=0, le=SQL_INTEGER_MAX)


class CollectionItemUpdate(BaseModel):
    curator_note: Optional[str] = Field(None, max_length=500)

    @field_validator("curator_note")
    @classmethod
    def normalize_curator_note(cls, value: Optional[str]) -> Optional[str]:
        return value.strip() or None if value else None


class CollectionModerationUpdate(BaseModel):
    status: str = Field(..., pattern="^(pending|approved|rejected)$")


class CollectionReportCreate(BaseModel):
    reason: str = Field(..., pattern="^(spam|harassment|copyright|unsafe|other)$")
    model_config = ConfigDict(extra="forbid")


class PublicReviewReportCreate(BaseModel):
    reason: str = Field(..., pattern="^(spam|harassment|personal_information|copied_content|other)$")


class CollectionItem(BaseModel):
    id: int
    category: str
    category_label: str
    item_id: int
    title: str
    position: int
    available: bool = True
    curator_note: Optional[str] = None
    artwork_url: Optional[str] = None


class CollectionReadiness(BaseModel):
    share_ready: bool = False
    link_ready: bool = False
    discover_ready: bool = False
    character_count: int = 0
    word_count: int = 0
    item_count: int = 0
    checks: dict[str, bool] = Field(default_factory=dict)
    # Nov 29 2026: search engines only get lists with this many words of the owner's writing.
    search_ready: bool = False
    written_words: int = 0
    search_min_words: int = 0


class Collection(BaseModel):
    id: int
    name: str
    description: Optional[str] = None
    cover_url: Optional[str] = None
    is_public: bool = False
    moderation_status: str = "pending"
    public_url: Optional[str] = None
    ranked: bool = False
    link_url: Optional[str] = None
    view_count: int = 0
    helpful_count: int = 0
    report_count: int = 0
    readiness: CollectionReadiness = Field(default_factory=CollectionReadiness)
    created_at: datetime
    items: List[CollectionItem] = Field(default=[])
