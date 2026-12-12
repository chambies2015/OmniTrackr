/**
 * Authentication Module for OmniTrackr
 * Handles JWT token management, login, registration, and authenticated API calls
 */

// Constants
const TOKEN_KEY = 'omnitrackr_token';
const USER_KEY = 'omnitrackr_user';
const RETURN_PROMPT_KEY = 'omnitrackr_return_prompt';
const DISCOVER_AUTH_RETURN_KEY = 'omnitrackr_discover_auth_return';
const DISCOVER_AUTH_RETURN_TTL = 24 * 60 * 60 * 1000;
let discoverAuthReturnContext = null;
const DEMO_START_KEY = 'omnitrackr_demo_start';
let demoStartContext = null;
// Where a newcomer was headed before signing up: the demo, or importing an existing library.
const START_INTENTS = ['demo', 'import'];
// Authentication is also used by the standalone public landing page, which
// intentionally does not load the much larger private dashboard bundle.
const AUTH_IS_LOCAL = (location.protocol === 'file:' || location.origin === 'null' || location.origin === '');
const AUTH_API_BASE = AUTH_IS_LOCAL ? 'http://127.0.0.1:8000' : '';

// Keep a visitor's chosen Discover, review, title, or collection page through
// same-tab registration and email verification. Returning only opens a preview;
// saving always requires the visitor's explicit confirmation on that page.
// A link or text shared from another app (see /share) waits for sign-in too.
const SHARE_RETURN = /^\/\?share=1(?:&q=[A-Za-z0-9%._~-]{1,400})?(?:&kind=(?:movies|tv-shows|anime|video-games|music|books|manga|podcasts|audiobooks|screen))?(?:&year=(?:19|20)\d{2})?(?:&via=[a-z]{2,20})?$/;

function validateDiscoverAuthReturn(value) {
    if (typeof value === 'string' && value.length <= 520) {
        const shared = value.match(SHARE_RETURN);
        if (shared && shared[0] === value) return value;
    }
    if (typeof value !== 'string' || value.length > 180) return null;
    const match = value.match(/^\/discover\/(?:monthly\/)?[a-z0-9-]+(?:#save-picks)?$/);
    // Compare the entire match as JavaScript's $ can precede a final newline.
    if (match && match[0] === value) return value;
    const review = value.match(/^\/reviews\/([1-9]\d{0,9})\/save\?category=(movie|tv_show|anime|video_game|music|book)$/);
    if (review && review[0] === value && Number(review[1]) <= 2147483647) return value;
    const radar = value.match(/^\/release-radar(?:\/(?:movies|tv|anime|games)(?:\/(?:\d{4}-\d{2}|(?:winter|spring|summer|fall)-\d{4}))?)?$/);
    if (radar && radar[0] === value) return value;
    const title = value.match(/^\/titles\/(?:movie|tv|anime|game|album|book)\/[a-z0-9-]{1,130}(?:\?take=[A-Za-z0-9_-]{16,64})?#write-review$/);
    if (title && title[0] === value) return value;
    const invite = value.match(/^\/join\/[A-Za-z0-9_-]{16,32}$/);
    if (invite && invite[0] === value) return value;
    // Shared lists: the list's join link, the member's lists and one list.
    const sharedList = value.match(/^\/lists(?:\/join\/[A-Za-z0-9_-]{16,32}|\/[1-9]\d{0,9})?$/);
    if (sharedList && sharedList[0] === value) return value;
    // Group polls: the poll page and the page that makes them.
    const poll = value.match(/^\/tonight(?:\/[A-Za-z0-9_-]{16,32})?$/);
    if (poll && poll[0] === value) return value;
    // Daily, Pick for me, the start page, tier lists, the gift guide, "If you liked" and "In order" guides and the dashboard cards they link to.
    const tool = value.match(/^(?:\/daily(?:\/[1-9]\d{0,4})?|\/pick|\/start|\/tier-list|\/top-nine|\/hot-takes|\/holidays\/(?:gifts|black-friday)|\/holidays\/advent-calendar|\/if-you-liked\/[a-z0-9-]{1,80}|\/in-order\/[a-z0-9-]{1,80}|\/#challenge|\/#release-calendar)$/);
    if (tool && tool[0] === value) return value;
    // The New Year challenge guide, back at the pledge form.
    const pledge = value.match(/^\/new-year-challenge\/20\d{2}#pledge$/);
    if (pledge && pledge[0] === value) return value;
    // An awards show's page, back at the ballot.
    const ballot = value.match(/^\/awards\/[a-z0-9-]{1,60}#ballot$/);
    if (ballot && ballot[0] === value) return value;
    // The Essential 100 hub or one list, back at the count, where ticks from before signing up move in.
    const essential = value.match(/^\/essentials(?:\/(?:movies|tv|anime|games|books|music|manga|podcasts|audiobooks)(?:#your-count)?)?$/);
    if (essential && essential[0] === value) return value;
    // A list someone shared: its public page or its share link, so signing in from a
    // "+ Add to my library" button comes back to the list.
    const sharedCollection = value.match(/^\/collections\/(?:public\/([1-9]\d{0,9})|link\/[A-Za-z0-9_-]{16,32})$/);
    if (sharedCollection && sharedCollection[0] === value
        && (sharedCollection[1] === undefined || Number(sharedCollection[1]) <= 2147483647)) return value;
    // A top ten someone shared from Rankings, back where a ranking made before signing up is kept.
    const ranked = value.match(/^\/ranked\/[A-Za-z0-9_-]{16,32}$/);
    if (ranked && ranked[0] === value) return value;
    // Watch together: the guide, an invite link (where joining happens) and one plan.
    const together = value.match(/^\/together(?:\/join\/[A-Za-z0-9_-]{16,40}|\/([1-9]\d{0,9}))?$/);
    if (together && together[0] === value && (together[1] === undefined || Number(together[1]) <= 2147483647)) return value;
    // Pick swap: the guide, an invite link (where joining happens) and one swap.
    const swap = value.match(/^\/swap(?:\/join\/[A-Za-z0-9_-]{16,40}|\/([1-9]\d{0,9}))?$/);
    if (swap && swap[0] === value && (swap[1] === undefined || Number(swap[1]) <= 2147483647)) return value;
    // December bingo: the card, or a friend's invite to play.
    if (/^\/holidays\/bingo(?:\/with\/[A-Za-z0-9_-]{16,32})?$/.test(value)) return value;
    // Yearbook: the member page, a yearbook link (where signing happens) and the class page.
    if (/^\/yearbook(?:\/[A-Za-z0-9_-]{16,40}|\/class\/20\d\d)?$/.test(value)) return value;
    // Time capsule: the guide (where a draft written before signing up waits), one of the member's capsules,
    // or someone's capsule link (where notes get tucked in).
    const capsule = value.match(/^\/time-capsule(?:\/([1-9]\d{0,9})|\/s\/[A-Za-z0-9_-]{16,40})?$/);
    if (capsule && capsule[0] === value && (capsule[1] === undefined || Number(capsule[1]) <= 2147483647)) return value;
    // Taste quiz: the guide (where a member makes theirs) or someone's quiz link (where people play).
    if (/^\/know-me(?:\/q\/[A-Za-z0-9_-]{16,40})?$/.test(value)) return value;
    // Our year: the board maker, or a group's board (where answers made before signing up are kept).
    if (/^\/our-year(?:\/[A-Za-z0-9_-]{16,32})?$/.test(value)) return value;
    // Call it: the hub, or a league (where calls made before signing up are kept).
    if (/^\/predictions(?:\/[A-Za-z0-9_-]{16,32})?$/.test(value)) return value;
    // Brackets: the maker, someone's bracket link, or one of the site's own brackets (where you voted before signing up).
    if (/^\/bracket(?:\/b\/[A-Za-z0-9_-]{16,32}|\/[a-z0-9-]{1,60})?$/.test(value)) return value;
    // A supporter gift someone sent (opened once signed in), or the page for buying one.
    const gift = value.match(/^\/(?:gift\/[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}|supporters\/gift)$/);
    if (gift && gift[0] === value) return value;
    // The break planner guide, or a plan someone shared.
    const breakPlan = value.match(/^\/break(?:\/s\/[A-Za-z0-9_-]{16,40})?$/);
    if (breakPlan && breakPlan[0] === value) return value;
    // The weekly question, this week's or a past week's answers.
    if (/^\/weekly-question(?:\/20\d\d-\d\d-\d\d)?$/.test(value)) return value;
    // Recommend me: someone's link (where a pick was just sent), or the member's own link in the app.
    if (/^\/(?:recommend\/[A-Za-z0-9_-]{16,64}|#recommend-me)$/.test(value)) return value;
    // Shelf reset, the member's own loose ends.
    if (value === '/shelf-reset') return value;
    // The roadmap vote, where "Log in to back it" starts.
    if (/^\/roadmap(?:#vote)?$/.test(value)) return value;
    const collection = value.match(/^\/collections\/public\/([1-9]\d{0,9})\/save$/);
    return collection && collection[0] === value && Number(collection[1]) <= 2147483647 ? value : null;
}

function clearDiscoverAuthReturn() {
    discoverAuthReturnContext = null;
    try {
        sessionStorage.removeItem(DISCOVER_AUTH_RETURN_KEY);
    } catch (error) {
        // Navigation and authentication still work without browser storage.
    }
}

function getDiscoverAuthReturn() {
    try {
        const context = discoverAuthReturnContext
            || JSON.parse(sessionStorage.getItem(DISCOVER_AUTH_RETURN_KEY));
        const now = Date.now();
        if (
            context
            && validateDiscoverAuthReturn(context.path)
            && Number.isFinite(context.created_at)
            && context.created_at <= now
            && now - context.created_at < DISCOVER_AUTH_RETURN_TTL
        ) {
            return context.path;
        }
    } catch (error) {
        // Ignore malformed state or unavailable browser storage.
    }
    clearDiscoverAuthReturn();
    return null;
}

function captureDiscoverAuthReturn() {
    // An expired cookie may select the full dashboard shell before authentication
    // fails. Capture the same strictly allowlisted root-page intent in either shell.
    if (window.location.pathname !== '/') return;
    const params = new URLSearchParams(window.location.search);
    if (!params.has('next')) return;
    const values = params.getAll('next');
    const path = values.length === 1 ? validateDiscoverAuthReturn(values[0]) : null;
    clearDiscoverAuthReturn();
    if (!path) return;
    discoverAuthReturnContext = { path, created_at: Date.now() };
    try {
        sessionStorage.setItem(DISCOVER_AUTH_RETURN_KEY, JSON.stringify(discoverAuthReturnContext));
    } catch (error) {
        // The current page can still return correctly when storage is blocked.
    }
}

// A group poll shortlist built before signing up waits in this browser (tonight.js). The
// email confirmation link opens a new tab, where the ?next= return is gone, so a draft the
// visitor asked the link for still brings them back to finish it.
function pendingPollDraft() {
    try {
        const draft = JSON.parse(localStorage.getItem('omnitrackr_poll_draft'));
        const now = Date.now();
        return Boolean(draft && draft.waiting === true && Array.isArray(draft.options) && draft.options.length >= 2
            && Number.isFinite(draft.at) && draft.at <= now && now - draft.at < DISCOVER_AUTH_RETURN_TTL);
    } catch (error) {
        return false;
    }
}

function consumeDiscoverAuthReturn() {
    const path = getDiscoverAuthReturn();
    const start = getStartIntent();
    clearDiscoverAuthReturn();
    clearDemoStartIntent();
    if (path) return path;
    if (start) return `/?start=${start}`;
    return pendingPollDraft() ? '/tonight' : '/';
}

function clearDemoStartIntent() {
    demoStartContext = null;
    try {
        sessionStorage.removeItem(DEMO_START_KEY);
    } catch (error) {
        // Optional onboarding must also work when browser storage is blocked.
    }
}

function getDemoStartIntent() {
    return getStartIntent() !== null;
}

function getStartIntent() {
    try {
        const context = demoStartContext || JSON.parse(sessionStorage.getItem(DEMO_START_KEY));
        const now = Date.now();
        if (START_INTENTS.includes(context?.source) && Number.isFinite(context.created_at)
            && context.created_at <= now && now - context.created_at < DISCOVER_AUTH_RETURN_TTL) {
            return context.source;
        }
    } catch (error) {
        // Ignore expired, malformed, or unavailable session state.
    }
    clearDemoStartIntent();
    return null;
}

// A friend's /join link sends visitors to /?invite=<token>#signup; signing up from
// this tab sends the token along so the two become friends once the email is verified.
const FRIEND_INVITE_KEY = 'omnitrackr_friend_invite';

function validFriendInvite(value) {
    return typeof value === 'string' && /^[A-Za-z0-9_-]{16,32}$/.test(value) ? value : null;
}

function captureFriendInvite() {
    if (window.location.pathname !== '/') return;
    const values = new URLSearchParams(window.location.search).getAll('invite');
    const token = values.length === 1 ? validFriendInvite(values[0]) : null;
    if (!token) return;
    try {
        sessionStorage.setItem(FRIEND_INVITE_KEY, token);
    } catch (error) {
        // The invite still applies while this page stays open.
    }
    window.omnitrackrFriendInvite = token;
}

function getFriendInvite() {
    try {
        return validFriendInvite(window.omnitrackrFriendInvite) || validFriendInvite(sessionStorage.getItem(FRIEND_INVITE_KEY));
    } catch (error) {
        return validFriendInvite(window.omnitrackrFriendInvite);
    }
}

function clearFriendInvite() {
    window.omnitrackrFriendInvite = null;
    try {
        sessionStorage.removeItem(FRIEND_INVITE_KEY);
    } catch (error) {
        // Nothing stored.
    }
}

function captureDemoStartIntent() {
    if (document.documentElement.dataset.publicShell !== 'true' || window.location.pathname !== '/') return;
    const params = new URLSearchParams(window.location.search);
    // An explicitly chosen Discover, review, or collection destination takes priority.
    if (params.has('next')) {
        clearDemoStartIntent();
        return;
    }
    if (!params.has('start')) return;
    clearDemoStartIntent();
    const values = params.getAll('start');
    if (values.length !== 1 || !START_INTENTS.includes(values[0]) || getDiscoverAuthReturn()
        || ['token', 'reset_token', 'email_verified', 'password_reset', 'email_change_token', 'email_change']
            .some(key => params.has(key))) return;
    // This is navigation-only state: no demo titles, notes, or credentials cross over.
    demoStartContext = { source: values[0], created_at: Date.now() };
    try {
        sessionStorage.setItem(DEMO_START_KEY, JSON.stringify(demoStartContext));
    } catch (error) {
        // The current page still provides the same fixed return destination.
    }
}

// ============================================================================
// Token Management
// ============================================================================

// Remembers that this browser has signed in before (kept after logging out), so the
// homepage can offer "Log in" first to members and "Create account" first to newcomers.
const KNOWN_MEMBER_KEY = 'omnitrackr_known_member';

function saveAuthData(token, user) {
    // The cookie is authoritative. Keep this tab usable if browser storage is denied,
    // and never reuse a legacy token that could not be removed during a new login.
    getUser.current = user;
    recoverCookieSession.generation = (recoverCookieSession.generation || 0) + 1;
    let needsFallback = Boolean(getUser.storageBlocked);
    try { localStorage.removeItem(TOKEN_KEY); } catch (_) { needsFallback = true; }
    try { localStorage.setItem(USER_KEY, JSON.stringify(user)); } catch (_) { needsFallback = true; }
    try { localStorage.setItem(KNOWN_MEMBER_KEY, '1'); } catch (_) { /* optional */ }
    clearSignupWaiting();
    if (!needsFallback) delete getUser.current;
    try {
        if (needsFallback) sessionStorage.setItem('omnitrackr_session_user', JSON.stringify(user));
        else sessionStorage.removeItem('omnitrackr_session_user');
    } catch (_) { /* The in-memory user and HttpOnly cookie still work. */ }
}

function knownMember() {
    if (getUser()) return true;
    try {
        return Boolean(localStorage.getItem(KNOWN_MEMBER_KEY) || localStorage.getItem(TOKEN_KEY));
    } catch (_) { return false; }
}

function getToken() {
    if (Object.hasOwn(getUser, 'current') || getSessionAuthUser()) return null;
    try { return localStorage.getItem(TOKEN_KEY); }
    catch (_) { getUser.storageBlocked = true; return null; }
}

function getSessionAuthUser() {
    try {
        const user = JSON.parse(sessionStorage.getItem('omnitrackr_session_user') || 'null');
        return user && typeof user === 'object' && !Array.isArray(user) ? user : null;
    } catch (_) { return null; }
}

function getUser() {
    if (Object.hasOwn(getUser, 'current')) return getUser.current;
    const fallback = getSessionAuthUser();
    if (fallback) return fallback;
    try {
        const value = JSON.parse(localStorage.getItem(USER_KEY) || 'null');
        return value && typeof value === 'object' && !Array.isArray(value) ? value : null;
    } catch (_) { getUser.storageBlocked = true; return null; }
}

function clearAuth({ preserveReturn = false } = {}) {
    // Clear the authoritative in-memory state even if persisted values cannot be removed.
    if (typeof getUser === 'function') getUser.current = null;
    if (typeof recoverCookieSession === 'function') {
        recoverCookieSession.generation = (recoverCookieSession.generation || 0) + 1;
    }
    try { sessionStorage.removeItem('omnitrackr_session_user'); } catch (_) {}
    try { localStorage.removeItem(TOKEN_KEY); } catch (_) {}
    try { localStorage.removeItem(USER_KEY); } catch (_) {}
    // Storage events do not fire in this tab, including when a background request expires.
    window.OmniProgress?.reset();
    window.OmniImportStudio?.reset();
    window.resetDailyDashboard?.();
    window.resetLibraryBrowsing?.();
    window.resetFriendsPanel?.();
    window.resetSiteStatsLink?.();
    window.resetForYou?.();
    window.resetYearGoals?.();
    window.resetFriendRecs?.();
    window.resetFriendFeed?.();
    window.resetInstallCard?.();
    window.resetMonthlyChallenge?.();
    window.resetSeasonCard?.();
    window.resetOnThisDay?.();
    window.resetYearSoFar?.();
    window.resetNewYearPledge?.();
    window.resetAwardsBallot?.();
    window.resetAdventCard?.();
    window.resetSupportAsk?.();
    window.resetBadges?.();
    if (!preserveReturn) clearDiscoverAuthReturn();
    clearDemoStartIntent();
    try {
        sessionStorage.removeItem(RETURN_PROMPT_KEY);
    } catch (error) {
        // Authentication still works when session storage is unavailable.
    }
}

function isAuthenticated() {
    return !!getUser() || !!getToken();
}

function canRecoverCookieSession() {
    // The server only sends the private shell for a signed-in cookie, so recover the member when
    // browser storage is denied or was emptied while the cookie lived on (Safari clears it after a week).
    return !Object.hasOwn(getUser, 'current') && (getUser.storageBlocked || !getUser())
        && document.documentElement?.dataset?.publicShell !== 'true'
        && Boolean(document.getElementById('mainContainer'));
}

function recoverCookieSession() {
    if (!canRecoverCookieSession()) return Promise.resolve(false);
    if (recoverCookieSession.pending) return recoverCookieSession.pending;
    const generation = recoverCookieSession.generation || 0;
    const controller = new AbortController();
    let timeout;
    const pending = (async () => {
        try {
            const user = await Promise.race([
                (async () => {
                    const response = await fetch(`${AUTH_API_BASE}/account/me`, {
                        credentials: 'same-origin', cache: 'no-store', signal: controller.signal,
                    });
                    if (!response.ok) return null;
                    return response.json();
                })(),
                new Promise((_, reject) => {
                    timeout = setTimeout(() => { controller.abort(); reject(new Error('Session recovery timed out')); }, 10000);
                }),
            ]);
            if (generation !== (recoverCookieSession.generation || 0)) return false;
            if (!user || !Number.isSafeInteger(user.id) || user.id < 1 || typeof user.username !== 'string') return false;
            saveAuthData(null, user);
            return true;
        } catch (_) { return false; }
        finally { clearTimeout(timeout); }
    })();
    recoverCookieSession.pending = pending;
    pending.finally(() => {
        if (recoverCookieSession.pending === pending) recoverCookieSession.pending = null;
    });
    return pending;
}

//  ============================================================================
// Authenticated Fetch Wrapper
// ============================================================================

async function authenticatedFetch(url, options = {}) {
    let token = getToken();
    if (!isAuthenticated() && canRecoverCookieSession()) {
        await recoverCookieSession();
        token = getToken();
    }

    if (!isAuthenticated()) {
        showAuthModal();
        throw new Error('Not authenticated');
    }

    // Include the HttpOnly session cookie. Keep Authorization only for legacy sessions.
    options.headers = {
        ...options.headers
    };
    if (token) {
        options.headers.Authorization = `Bearer ${token}`;
    }
    options.credentials = options.credentials || 'same-origin';

    try {
        const response = await fetch(url, options);

        // Handle 401 Unauthorized - token expired or invalid
        if (response.status === 401) {
            // Keep a chosen save preview while recovering an expired session.
            // Explicit logout still clears navigation intent along with credentials.
            clearAuth({ preserveReturn: true });
            showSessionEnded();
            throw new Error('Session expired. Please login again.');
        }

        return response;
    } catch (error) {
        // Network error or other fetch error
        if (error.message === 'Session expired. Please login again.') {
            throw error;
        }
        throw error;
    }
}

// ============================================================================
// Authentication API Calls
// ============================================================================

// Turn any API error body into one sentence a person can act on.
function authErrorMessage(body, fallback) {
    // Rate limits answer {"error": "Rate limit exceeded: ..."} with no detail.
    if (body && typeof body.error === 'string' && /rate limit/i.test(body.error)) {
        return 'Too many attempts. Please wait a minute and try again.';
    }
    const detail = body && body.detail;
    if (typeof detail === 'string' && detail.trim()) return detail;
    if (Array.isArray(detail) && detail.length) {
        const first = detail[0] || {};
        const field = Array.isArray(first.loc) ? String(first.loc[first.loc.length - 1] || '') : '';
        const labels = { email: 'Email', username: 'Username', password: 'Password' };
        const label = labels[field] || 'This field';
        if (first.type === 'string_too_short' || /at least/i.test(first.msg || '')) {
            const min = first.ctx && first.ctx.min_length;
            return `${label} is too short${min ? ` (at least ${min} characters)` : ''}.`;
        }
        if (first.type === 'string_too_long' || /at most/i.test(first.msg || '')) {
            const max = first.ctx && first.ctx.max_length;
            return `${label} is too long${max ? ` (at most ${max} characters)` : ''}.`;
        }
        if (first.type === 'missing') return `${label} is required.`;
        return `${label}: ${String(first.msg || 'please check this field').replace(/^Value error, /, '')}`;
    }
    return fallback;
}

// Anonymous sign-up funnel counters (see /site-stats). Never blocks anything.
// Funnel steps count once per visit (this tab's session), not once per page, so a
// guest who opens sign-up on three pages is still one person starting to sign up.
const reportedFunnelEvents = new Set();
const FUNNEL_ONCE_PER_VISIT = new Set(['signup_form_opened', 'hero_signup_clicked', 'title_search_used', 'guest_pick_added', 'guest_list_signup',
    'signup_email_opened', 'signup_email_typed', 'signup_email_password', 'signup_email_pressed', 'signup_inbox_opened',
    'signup_check_email', 'signup_check_password', 'signup_check_username', 'signup_request_failed',
    'signup_waiting_resumed', 'signup_waiting_confirmed', 'signup_restart_clicked']);
const FUNNEL_SESSION_KEY = 'omnitrackr_funnel_sent';
function funnelSentThisVisit(event) {
    if (!FUNNEL_ONCE_PER_VISIT.has(event)) return false;
    try {
        const sent = JSON.parse(sessionStorage.getItem(FUNNEL_SESSION_KEY) || '[]');
        if (Array.isArray(sent) && sent.includes(event)) return true;
        sessionStorage.setItem(FUNNEL_SESSION_KEY, JSON.stringify([...(Array.isArray(sent) ? sent : []), event].slice(-20)));
    } catch (error) { /* storage blocked: once per page instead */ }
    return false;
}
function reportFunnelEvent(event) {
    if (reportedFunnelEvents.has(event)) return;
    reportedFunnelEvents.add(event);
    if (funnelSentThisVisit(event)) return;
    try {
        // A beacon never delays the page or navigation.
        if (typeof navigator !== 'undefined' && typeof navigator.sendBeacon === 'function' && typeof Blob === 'function') {
            navigator.sendBeacon('/api/funnel', new Blob([JSON.stringify({ event })], { type: 'application/json' }));
        }
    } catch (error) { /* analytics only */ }
}
window.reportFunnelEvent = reportFunnelEvent;

const USERNAME_PATTERN = /^[A-Za-z0-9][A-Za-z0-9_.-]{2,29}$/;

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

// Mirrors app/signup_rules.py so most mistakes are caught before the round trip.
// Returns the field to point at and what to say, or null.
function signupFieldProblem(email, username, password, confirmPassword) {
    if (!email || !EMAIL_PATTERN.test(email)) return { field: 'registerEmail', message: 'Enter the email address you want to use, like name@example.com.' };
    const trimmed = (username || '').trim();
    if (trimmed.length < 3 || trimmed.length > 30) return { field: 'registerUsername', message: 'Usernames need 3–30 characters.' };
    if (!USERNAME_PATTERN.test(trimmed)) return { field: 'registerUsername', message: 'Usernames can use letters, numbers, dots, dashes or underscores, and must start with a letter or number.' };
    if ((password || '').length < 8) return { field: 'registerPassword', message: 'Use at least 8 characters for your password.' };
    if (password !== confirmPassword) return { field: 'registerConfirmPassword', message: "The two passwords don't match." };
    return null;
}

function signupProblem(email, username, password, confirmPassword) {
    const problem = signupFieldProblem(email, username, password, confirmPassword);
    return problem ? problem.message : null;
}

// Which sign-up box a server answer is about, so the message can sit under it.
// The box named first wins: "Email already registered. Log in, or reset your password"
// is about the email, and used to sit under the password box (Nov 30 2026 sweep).
function signupFieldFor(message) {
    const text = String(message || '').toLowerCase();
    const found = [[/password/, 'registerPassword'], [/username/, 'registerUsername'], [/e-?mail/, 'registerEmail']]
        .map(([pattern, field]) => [text.search(pattern), field])
        .filter(([at]) => at >= 0)
        .sort((a, b) => a[0] - b[0]);
    return found.length ? found[0][1] : null;
}

// ----------------------------------------------------------------------------
// Form helpers shared by the sign-in forms and account settings
// ----------------------------------------------------------------------------

// Show a message under one box. The box points at it with aria-describedby, so a
// screen reader reads it when focus lands there. Returns false when the page has
// no spot for it, so the caller can fall back to the message at the top.
function showFieldError(fieldId, message, { focus = true } = {}) {
    const field = document.getElementById(fieldId);
    const slot = document.getElementById(`${fieldId}Error`);
    if (!field || !slot) return false;
    if (fieldId === 'registerUsername') openUsernameField();
    slot.textContent = message;
    slot.hidden = false;
    if (typeof field.setAttribute === 'function') field.setAttribute('aria-invalid', 'true');
    if (focus && typeof field.focus === 'function') field.focus();
    return true;
}

function clearFieldError(fieldId) {
    const field = document.getElementById(fieldId);
    const slot = document.getElementById(`${fieldId}Error`);
    if (slot) { slot.textContent = ''; slot.hidden = true; }
    if (field && typeof field.removeAttribute === 'function') field.removeAttribute('aria-invalid');
}

function clearFormErrors(form) {
    if (!form || typeof form.querySelectorAll !== 'function') return;
    form.querySelectorAll('[aria-invalid="true"]').forEach(field => clearFieldError(field.id));
}

// A rough guide while typing. The server's check (signup_rules.password_problem)
// decides; this only warns early about the obvious cases it turns down.
const GUESSABLE_PASSWORD = /^(password|passw0rd|p@ssw0rd|qwerty|qwertyuiop|letmein|welcome|iloveyou|admin|abc|omnitrackr|changeme|test)[0-9!.]*$/;

function passwordStrength(password, { username = '', email = '' } = {}) {
    const value = String(password || '');
    if (!value) return { level: 0, text: '' };
    if (value.length < 8) {
        const left = 8 - value.length;
        return { level: 1, text: `${left} more character${left === 1 ? '' : 's'} to go` };
    }
    const lowered = value.toLowerCase();
    const name = String(username || '').trim().toLowerCase();
    const mailbox = String(email || '').split('@')[0].trim().toLowerCase();
    const sequence = '0123456789abcdefghijklmnopqrstuvwxyz';
    if (GUESSABLE_PASSWORD.test(lowered) || new Set(lowered).size <= 2 || sequence.includes(lowered)
        || (name.length >= 3 && lowered.includes(name) && lowered.length - name.length < 4)
        || (mailbox.length >= 3 && lowered === mailbox)) {
        return { level: 1, text: 'Easy to guess. Try a short phrase instead.' };
    }
    const kinds = [/[a-z]/, /[A-Z]/, /[0-9]/, /[^A-Za-z0-9]/].filter(kind => kind.test(value)).length;
    if (value.length >= 16 || (value.length >= 12 && kinds >= 2)) return { level: 4, text: 'Strong' };
    if (value.length >= 12 || kinds >= 3) return { level: 3, text: 'Good' };
    return { level: 2, text: 'Okay. Longer is harder to guess.' };
}

function updatePasswordStrength(field) {
    const meter = document.getElementById(field.dataset.passwordStrength);
    if (!meter) return;
    const username = document.getElementById('registerUsername');
    const email = document.getElementById('registerEmail');
    const result = passwordStrength(field.value, {
        username: field.id === 'registerPassword' && username ? username.value : '',
        email: field.id === 'registerPassword' && email ? email.value : '',
    });
    meter.hidden = result.level === 0;
    meter.dataset.level = String(result.level);
    const text = meter.querySelector('.auth-strength__text');
    if (text) text.textContent = result.level ? `Strength: ${result.text}` : '';
}

let passwordHelpersReady = false;
function setupPasswordHelpers() {
    if (passwordHelpersReady || typeof document.addEventListener !== 'function') return;
    passwordHelpersReady = true;
    document.addEventListener('click', event => {
        const toggle = event.target && event.target.closest ? event.target.closest('[data-password-toggle]') : null;
        if (!toggle) return;
        const field = document.getElementById(toggle.dataset.passwordToggle);
        if (!field) return;
        const show = field.type === 'password';
        field.type = show ? 'text' : 'password';
        toggle.textContent = show ? 'Hide' : 'Show';
        toggle.setAttribute('aria-pressed', String(show));
    });
    document.addEventListener('input', event => {
        const field = event.target;
        if (!field || !field.id) return;
        if (field.getAttribute && field.getAttribute('aria-invalid') === 'true') clearFieldError(field.id);
        if (field.dataset && field.dataset.passwordStrength) updatePasswordStrength(field);
        if (field.id === 'registerPassword' && field.value) reportFunnelEvent('signup_email_password');
    });
}

// A username taken from the start of the email address ("sam.lee@…" → "sam.lee"),
// or '' when nothing usable is left. The server still checks it is free.
function suggestUsername(email) {
    let base = String(email || '').split('@')[0].split('+')[0].replace(/[^A-Za-z0-9_.-]/g, '').replace(/^[^A-Za-z0-9]+/, '').slice(0, 30);
    if (base.length && base.length < 3) base = `${base}${'123'.slice(0, 3 - base.length)}`;
    return USERNAME_PATTERN.test(base) ? base : '';
}

// Fill the username from the email until the visitor types their own.
function setupUsernameSuggestion() {
    const email = document.getElementById('registerEmail');
    const username = document.getElementById('registerUsername');
    if (!email || !username) return;
    username.addEventListener('input', () => {
        username.dataset.edited = username.value ? 'true' : '';
        username.dataset.suggested = '';
    });
    email.addEventListener('input', () => {
        hideEmailFix();
        if (EMAIL_PATTERN.test(email.value.trim())) reportFunnelEvent('signup_email_typed');
        if (username.dataset.edited === 'true') return;
        username.value = suggestUsername(email.value);
        username.dataset.suggested = username.value ? 'true' : '';
        updateUsernameLine();
    });
    email.addEventListener('blur', () => offerEmailFix());
    const fix = document.getElementById('registerEmailFix');
    if (fix && typeof fix.addEventListener === 'function') {
        fix.addEventListener('click', () => {
            if (!fix.dataset.email) return;
            email.value = fix.dataset.email;
            hideEmailFix();
            clearFieldError('registerEmail');
            if (username.dataset.edited !== 'true') {
                username.value = suggestUsername(email.value);
                username.dataset.suggested = username.value ? 'true' : '';
                updateUsernameLine();
            }
        });
    }
    const change = document.getElementById('registerHandleChange');
    if (change && typeof change.addEventListener === 'function') {
        change.addEventListener('click', () => {
            openUsernameField();
            if (typeof username.focus === 'function') username.focus();
            if (typeof username.select === 'function') username.select();
        });
    }
    foldUsernameField();
}

// The sign-up form asks for an email and a password. The username box stays folded
// behind one line ("Your username will be sam. Change") until someone wants to pick
// their own or the suggested one has a problem. Without this script the box just shows.
function foldUsernameField() {
    const line = document.getElementById('registerHandle');
    const box = document.getElementById('registerUsernameField');
    const username = document.getElementById('registerUsername');
    if (!line || !box || !username) return;
    if (username.dataset.edited === 'true' || (typeof username.getAttribute === 'function' && username.getAttribute('aria-invalid') === 'true')) return;
    box.hidden = true;
    line.hidden = false;
    updateUsernameLine();
}

function openUsernameField() {
    const line = document.getElementById('registerHandle');
    const box = document.getElementById('registerUsernameField');
    if (box) box.hidden = false;
    if (line) line.hidden = true;
}

function updateUsernameLine() {
    const username = document.getElementById('registerUsername');
    const name = document.getElementById('registerHandleName');
    const empty = document.getElementById('registerHandleEmpty');
    const filled = document.getElementById('registerHandleFilled');
    if (!username || !name || !empty || !filled) return;
    name.textContent = username.value;
    empty.hidden = Boolean(username.value);
    filled.hidden = !username.value;
}

// "sam is taken": when the name was our suggestion, put the next free-looking one in
// the box so the visitor can press the button again instead of inventing a name.
function offerAnotherUsername(message) {
    const username = document.getElementById('registerUsername');
    if (!username || !username.dataset || username.dataset.suggested !== 'true' || !/taken|reserved/i.test(message)) return message;
    const taken = username.value;
    const next = `${taken.slice(0, 28)}${10 + Math.floor(Math.random() * 90)}`;
    username.value = next;
    updateUsernameLine();
    return `${taken} is taken, so we changed it to ${next}. Keep it or type your own, then create your account.`;
}

// Slips of the finger in the best-known mail domains. Only exact matches, so a real
// address such as name@yahoo.co.uk is never questioned.
const EMAIL_DOMAIN_FIXES = {
    'gmail.com': ['gmial.com', 'gmai.com', 'gmal.com', 'gamil.com', 'gnail.com', 'gmail.co', 'gmail.con', 'gmail.cm', 'gmaill.com', 'gmail.comm', 'gmail.cmo', 'gmail.vom'],
    'hotmail.com': ['hotmial.com', 'hotmai.com', 'hotmal.com', 'hotmail.co', 'hotmail.con', 'hotmail.cm', 'hotmail.comm', 'hotmil.com'],
    'outlook.com': ['outlok.com', 'outloo.com', 'outlook.co', 'outlook.con', 'outlook.cm', 'outlook.comm', 'outllook.com'],
    'yahoo.com': ['yaho.com', 'yahooo.com', 'yahoo.co', 'yahoo.con', 'yahoo.cm', 'yahoo.comm', 'yhoo.com'],
    'icloud.com': ['iclod.com', 'icoud.com', 'icloud.co', 'icloud.con', 'icloud.cm', 'icloud.comm', 'iclould.com'],
};

// The corrected address when the part after "@" is a known slip, otherwise ''.
function emailTypoFix(email) {
    const text = String(email || '').trim();
    const at = text.lastIndexOf('@');
    if (at < 1) return '';
    const domain = text.slice(at + 1).toLowerCase();
    for (const [right, wrong] of Object.entries(EMAIL_DOMAIN_FIXES)) {
        if (wrong.includes(domain)) return `${text.slice(0, at + 1)}${right}`;
    }
    return '';
}

function offerEmailFix() {
    const email = document.getElementById('registerEmail');
    const slot = document.getElementById('registerEmailSuggest');
    const fix = document.getElementById('registerEmailFix');
    if (!email || !slot || !fix) return;
    const better = emailTypoFix(email.value);
    fix.textContent = better;
    if (fix.dataset) fix.dataset.email = better;
    slot.hidden = !better;
}

function hideEmailFix() {
    const slot = document.getElementById('registerEmailSuggest');
    if (slot) slot.hidden = true;
}

async function register(email, username, password) {
    const invite = getFriendInvite();
    const weeklyBox = document.getElementById('registerWeekly');
    const payload = { email, username, password };
    if (invite) payload.invite = invite;
    if (weeklyBox && weeklyBox.checked) payload.weekly_email = true;
    let response;
    try {
        response = await fetch(`${AUTH_API_BASE}/auth/register`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });
    } catch (_) {
        // Nothing reached us, so the server can't count it: the browser says so instead.
        reportFunnelEvent('signup_request_failed');
        throw new Error("We couldn't reach OmniTrackr. Check your connection, then press Create free account again.");
    }

    if (!response.ok) {
        if (response.status >= 500) reportFunnelEvent('signup_request_failed');
        const error = await response.json().catch(() => ({}));
        // Signed up before and never confirmed: offer a code for that account, not a dead end.
        if (error && error.unverified === true && typeof error.email === 'string' && showInboxPanel('pending', error.email)) return;
        throw new Error(authErrorMessage(error, 'Something went wrong creating your account. Please try again.'));
    }

    await response.json();
    clearFriendInvite();
    document.getElementById('registerFormElement').reset();
    const headers = response.headers;
    const delivery = headers && typeof headers.get === 'function' ? headers.get('X-Verification-Email') : null;
    showVerificationSent(email, { emailFailed: delivery === 'failed', emailSlow: delivery === 'sending' });
}

// Mail services we can open for the visitor, matched on the part after "@". The
// Gmail and Yahoo links search for our email, spam folder included.
const INBOX_LINKS = [
    [/^(gmail|googlemail)\.com$/, 'Gmail', 'https://mail.google.com/mail/u/0/#search/omnitrackr+in%3Aanywhere+newer_than%3A2d'],
    [/^(outlook|hotmail|live|msn)\.[a-z.]{2,6}$/, 'Outlook', 'https://outlook.live.com/mail/0/'],
    [/^(yahoo|ymail|rocketmail)\.[a-z.]{2,6}$/, 'Yahoo Mail', 'https://mail.yahoo.com/d/search/keyword=omnitrackr'],
    [/^(icloud|me|mac)\.com$/, 'iCloud Mail', 'https://www.icloud.com/mail'],
    [/^(proton\.me|protonmail\.com|pm\.me)$/, 'Proton Mail', 'https://mail.proton.me/u/0/inbox'],
    [/^aol\.com$/, 'AOL Mail', 'https://mail.aol.com/'],
];

function inboxLinkFor(email) {
    const domain = String(email || '').split('@').pop().toLowerCase();
    const match = INBOX_LINKS.find(([pattern]) => pattern.test(domain));
    return match ? { name: match[1], url: match[2] } : null;
}

// The views that are not one of the four classic forms: the "check your inbox"
// step, the short "confirming" wait, and the two-factor code.
function hideAuthPanels() {
    hideTwoFactorForm();
    ['verifySentPanel', 'authStatusPanel'].forEach(id => {
        const panel = document.getElementById(id);
        if (panel) panel.style.display = 'none';
    });
}

function hideAuthForms() {
    ['loginForm', 'registerForm', 'forgotPasswordForm', 'resetPasswordForm', 'resendVerificationContainer'].forEach(id => {
        const element = document.getElementById(id);
        if (element) element.style.display = 'none';
    });
}

// A short wait with a spinner ("Confirming your email").
function showAuthStatus(title, text) {
    const panel = document.getElementById('authStatusPanel');
    if (!panel) return false;
    hideAuthForms();
    hideAuthPanels();
    document.getElementById('authTitle').textContent = title;
    setAuthContext('');
    const line = document.getElementById('authStatusText');
    if (line) line.textContent = text;
    document.getElementById('authError').textContent = '';
    document.getElementById('authSuccess').style.display = 'none';
    panel.style.display = 'block';
    return true;
}

// "Check your inbox": after sign-up ('verify') or after asking for a reset link ('reset').
// 'pending' is an account that signed up earlier and still waits for its email to be
// confirmed (a log-in, or signing up again with the same address).
let inboxPanelState = null;
const INBOX_PANEL_TEXT = {
    verify: { title: 'Check your inbox', context: 'One more step and your library opens.',
        lead: ['We sent a 6-digit code to ', '. Type it here to open your library.'] },
    pending: { title: 'Confirm your email', context: 'Your account is waiting for this one step.',
        lead: ['Type the code we emailed to ', ". Can't find it? Send a new one below."] },
    reset: { title: 'Check your inbox', context: 'Your reset link is on its way.',
        lead: ['If ', ' has an account, we sent it a link to choose a new password.'] },
};
function showInboxPanel(mode, email, { emailFailed = false, emailSlow = false } = {}) {
    const panel = document.getElementById('verifySentPanel');
    const lead = document.getElementById('verifySentLead');
    if (!panel || !lead) return false;
    hideAuthForms();
    hideAuthPanels();
    inboxPanelState = { mode, email };
    const confirming = mode === 'verify' || mode === 'pending';
    // Kept for a reload or a new tab, and for a sign-up button pressed again in this one.
    if (confirming) {
        signupWaiting = { mode, email };
        markSignupWaiting();
    }
    const text = INBOX_PANEL_TEXT[mode] || INBOX_PANEL_TEXT.reset;
    document.getElementById('authTitle').textContent = text.title;
    setAuthContext(text.context);
    document.getElementById('authError').textContent = '';
    document.getElementById('authSuccess').style.display = 'none';
    const parts = text.lead;
    const before = document.getElementById('verifySentBefore');
    const address = document.getElementById('verifySentEmail');
    const after = document.getElementById('verifySentAfter');
    if (before && address && after) {
        before.textContent = parts[0];
        address.textContent = email;
        after.textContent = parts[1];
    } else {
        lead.textContent = `${parts[0]}${email}${parts[1]}`;
    }
    // The code box is the main way on: it keeps this tab (and a guest's saved titles).
    const codeForm = document.getElementById('verifyCodeForm');
    if (codeForm) codeForm.hidden = !confirming;
    const codeField = document.getElementById('verifyCode');
    if (codeField) codeField.value = '';
    clearFieldError('verifyCode');
    const inbox = document.getElementById('verifySentInbox');
    const service = inboxLinkFor(email);
    if (inbox) {
        inbox.hidden = !service;
        // For a reset the mail app is the only way on; for a code it sits under the box.
        inbox.className = confirming ? 'auth-ghost auth-inbox' : 'auth-submit auth-inbox';
        if (typeof inbox.setAttribute === 'function') inbox.setAttribute('target', '_blank');
        if (service) { inbox.textContent = `Open ${service.name}`; inbox.href = service.url; }
    }
    const note = document.getElementById('verifySentNote');
    if (note) {
        const saved = confirming ? savedGuestTitles() : 0;
        const keep = saved ? ` Your ${saved} saved title${saved === 1 ? '' : 's'} will be in your library when you log in.` : '';
        note.textContent = confirming
            ? `Or open the link in that email on this device. The code and link work for 48 hours. Nothing after a few minutes? Look in spam.${keep}`
            : 'The link works for one hour. Nothing after a few minutes? Look in spam.';
    }
    const quiz = document.getElementById('verifySentQuiz');
    if (quiz) quiz.hidden = mode !== 'verify';
    const resend = document.getElementById('verifySentResend');
    if (resend) {
        resend.hidden = !confirming;
        resend.disabled = false;
        resend.textContent = mode === 'pending' ? 'Send me a new code' : 'Send the email again';
    }
    const status = document.getElementById('verifySentStatus');
    if (status) {
        status.textContent = emailFailed ? "We couldn't send the email just now. Press Send the email again in a minute."
            : emailSlow ? 'Our mail server is slow right now, so the email may take a minute or two.' : '';
    }
    const login = document.getElementById('verifySentLogin');
    if (login) login.textContent = confirming ? 'Already confirmed? Log in' : 'Back to log in';
    const restart = document.getElementById('verifySentRestart');
    if (restart) restart.textContent = mode === 'verify' ? 'Wrong address? Start again' : 'Try a different email';
    panel.style.display = 'block';
    // The button that led here is gone. With a mouse, the cursor goes in the code box,
    // ready for a paste (the box reads the line above it to a screen reader). On a touch
    // screen the heading takes it, so the keyboard doesn't cover the Open Gmail button.
    const focusCode = confirming && codeField && finePointer();
    const target = focusCode ? codeField : document.getElementById('authTitle');
    if (target && typeof target.focus === 'function') target.focus();
    return true;
}

function finePointer() {
    try {
        return typeof window.matchMedia === 'function' && window.matchMedia('(hover: hover) and (pointer: fine)').matches;
    } catch (_) {
        return false;
    }
}

// A sign-up that waits for its code (Nov 23 2026). People leave the code step to read the
// email; coming back, a phone often reloads the tab, or they open the site in a new one,
// and the homepage used to look as if they had never signed up. localStorage keeps only
// the time (never the address): the server says which address, from the HttpOnly
// pending-signup cookie that only the browser that signed up has.
let signupWaiting = null;
const SIGNUP_WAITING_KEY = 'omnitrackr_signup_waiting';
const SIGNUP_WAITING_MAX_MS = 48 * 3600 * 1000;  // Same as the code, the link and the cookie.
const SIGNUP_WAITING_CLOSED_KEY = 'omnitrackr_signup_waiting_closed';

function markSignupWaiting() {
    try { localStorage.setItem(SIGNUP_WAITING_KEY, String(Date.now())); } catch (_) { /* optional */ }
}

function clearSignupWaiting() {
    signupWaiting = null;
    try { localStorage.removeItem(SIGNUP_WAITING_KEY); } catch (_) { /* optional */ }
}

function signupWaitingMarked() {
    try {
        const at = Number(localStorage.getItem(SIGNUP_WAITING_KEY));
        if (!at) return false;
        const age = Date.now() - at;
        if (age >= 0 && age < SIGNUP_WAITING_MAX_MS) return true;
        localStorage.removeItem(SIGNUP_WAITING_KEY);
    } catch (_) { /* storage blocked */ }
    return false;
}

// Closing the pop-up on the code step means "not now": later pages in this tab keep the
// step ready under the sign-up buttons instead of opening it on their own.
function signupWaitingClosedThisVisit() {
    try { return sessionStorage.getItem(SIGNUP_WAITING_CLOSED_KEY) === '1'; } catch (_) { return false; }
}

function watchAuthDialogClose() {
    const dialog = document.getElementById('authDialog');
    if (!dialog || typeof dialog.addEventListener !== 'function') return;
    dialog.addEventListener('close', () => {
        if (!signupWaiting || !inboxPanelState || inboxPanelState.mode === 'reset') return;
        try { sessionStorage.setItem(SIGNUP_WAITING_CLOSED_KEY, '1'); } catch (_) { /* optional */ }
    });
}

// Back on the homepage with a sign-up waiting: open the code step again, or, when the
// email was confirmed meanwhile in another browser, the log-in form with the address in.
// Resolves false when there is nothing to pick up, so the page opens as usual.
async function resumeWaitingSignup() {
    let data = null;
    try {
        const response = await fetch(`${AUTH_API_BASE}/auth/pending-signup`, { credentials: 'same-origin', cache: 'no-store' });
        if (!response.ok) return false;  // Rate limited or offline: keep the mark and try next time.
        data = await response.json().catch(() => null);
    } catch (_) {
        return false;
    }
    if (data && data.waiting === true && typeof data.email === 'string' && data.email) {
        if (!showInboxPanel('pending', data.email)) return false;
        reportFunnelEvent('signup_waiting_resumed');
        if (!signupWaitingClosedThisVisit()) revealAuthCard();
        return true;
    }
    clearSignupWaiting();
    if (!data || data.confirmed !== true) return false;
    reportFunnelEvent('signup_waiting_confirmed');
    showLoginForm();
    displayAuthSuccess('Your email is confirmed. Log in to open your library.');
    const loginField = document.getElementById('loginUsername');
    if (loginField && typeof data.login_hint === 'string') loginField.value = data.login_hint;
    const passwordField = document.getElementById('loginPassword');
    if (passwordField && typeof passwordField.focus === 'function') passwordField.focus();
    return true;
}

function setupInboxPanel() {
    const resend = document.getElementById('verifySentResend');
    if (resend && typeof resend.addEventListener === 'function') {
        resend.addEventListener('click', async () => {
            if (!inboxPanelState || (inboxPanelState.mode !== 'verify' && inboxPanelState.mode !== 'pending')) return;
            const label = resend.textContent;
            const status = document.getElementById('verifySentStatus');
            resend.disabled = true;
            resend.textContent = 'Sending…';
            let message = "We couldn't send it. Check your connection and try again.";
            let sent = false;
            try {
                const response = await fetch(`${AUTH_API_BASE}/auth/resend-verification?email=${encodeURIComponent(inboxPanelState.email)}`, { method: 'POST' });
                sent = response.ok;
                if (sent) message = 'Sent. It has a new code and replaces the first email, so use the newest one.';
                else if (response.status === 429) message = "That's a few tries in a row. Give it some minutes, and look in your spam folder.";
            } catch (_) { /* The message above covers it. */ }
            if (status) status.textContent = message;
            resend.textContent = label;
            // One click a minute is plenty; the server allows three an hour.
            if (sent && typeof setTimeout === 'function') setTimeout(() => { resend.disabled = false; }, 60000);
            else resend.disabled = false;
        });
    }
    const login = document.getElementById('verifySentLogin');
    if (login && typeof login.addEventListener === 'function') {
        login.addEventListener('click', event => {
            event.preventDefault();
            const email = inboxPanelState ? inboxPanelState.email : '';
            showLoginForm();
            const field = document.getElementById('loginUsername');
            if (field && email) field.value = email;
        });
    }
    const restart = document.getElementById('verifySentRestart');
    if (restart && typeof restart.addEventListener === 'function') {
        restart.addEventListener('click', event => {
            event.preventDefault();
            if (inboxPanelState && inboxPanelState.mode === 'reset') {
                showForgotPasswordForm();
                return;
            }
            reportFunnelEvent('signup_restart_clicked');
            clearSignupWaiting();
            showRegisterForm(true, { report: false });
        });
    }
    const inbox = document.getElementById('verifySentInbox');
    if (inbox && typeof inbox.addEventListener === 'function') {
        inbox.addEventListener('click', () => {
            if (inboxPanelState && inboxPanelState.mode !== 'reset') reportFunnelEvent('signup_inbox_opened');
        });
    }
    setupCodeForm();
}

// Digits only, however the code arrives: typed, pasted as "123 456", or filled in by
// the phone from the email ("one-time-code").
function signupCodeDigits(value) {
    return String(value || '').replace(/\D/g, '').slice(0, 6);
}

let codeCheckRunning = false;
async function submitSignupCode() {
    const field = document.getElementById('verifyCode');
    if (!field || !inboxPanelState || inboxPanelState.mode === 'reset' || codeCheckRunning) return;
    const code = signupCodeDigits(field.value);
    clearFieldError('verifyCode');
    if (code.length !== 6) {
        showFieldError('verifyCode', 'Enter the 6 digits from the email.');
        return;
    }
    const button = document.getElementById('verifyCodeSubmit');
    codeCheckRunning = true;
    if (button) { button.disabled = true; button.textContent = 'Checking…'; }
    let data = {};
    let ok = false;
    try {
        const response = await fetch(`${AUTH_API_BASE}/auth/verify-code`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            credentials: 'same-origin',
            body: JSON.stringify({ email: inboxPanelState.email, code }),
        });
        ok = response.ok;
        data = await response.json().catch(() => ({}));
        if (!ok) {
            const message = response.status === 429 && !/code/i.test(String(data.detail || ''))
                ? 'Too many tries in a row. Wait a minute, then try again.'
                : authErrorMessage(data, "That code didn't work. Check the newest email from us.");
            showFieldError('verifyCode', message);
            if (typeof field.select === 'function') field.select();
        }
    } catch (_) {
        showFieldError('verifyCode', "We couldn't check the code. Check your connection and try again.");
    } finally {
        codeCheckRunning = false;
        if (button) { button.disabled = false; button.textContent = 'Confirm'; }
    }
    if (!ok) return;
    const email = inboxPanelState.email;
    inboxPanelState = null;
    clearSignupWaiting();
    if (data.signed_in && data.user) {
        // Same as the link opened in this browser: the server set the session cookie.
        saveAuthData(null, data.user);
        if (!showAuthStatus('Your email is confirmed', 'Opening your library…')) displayAuthSuccess('Email confirmed. Opening your library…');
        window.location.assign(consumeDiscoverAuthReturn());
        return;
    }
    showLoginForm();
    displayAuthSuccess('Your email is confirmed. Log in to open your library.');
    const loginField = document.getElementById('loginUsername');
    if (loginField) loginField.value = data.login_hint || email;
}

function setupCodeForm() {
    const form = document.getElementById('verifyCodeForm');
    const field = document.getElementById('verifyCode');
    if (form && typeof form.addEventListener === 'function') {
        form.addEventListener('submit', event => {
            event.preventDefault();
            submitSignupCode();
        });
    }
    if (field && typeof field.addEventListener === 'function') {
        // Six digits in the box is the whole answer, so check it without a button press.
        field.addEventListener('input', () => {
            const digits = signupCodeDigits(field.value);
            if (digits.length === 6) {
                field.value = digits;
                submitSignupCode();
            }
        });
    }
}

// The confirmation link was opened in another tab of this browser, which signed the
// member in. Say so here instead of still asking them to check their inbox.
function inboxPanelConfirmed() {
    const panel = document.getElementById('verifySentPanel');
    if (!panel || !inboxPanelState || inboxPanelState.mode === 'reset' || panel.style.display !== 'block') return;
    inboxPanelState = null;
    signupWaiting = null;
    document.getElementById('authTitle').textContent = 'Your email is confirmed';
    setAuthContext('Your library is open in the other tab.');
    const lead = document.getElementById('verifySentLead');
    if (lead) lead.textContent = 'You can close this tab, or carry on here.';
    const inbox = document.getElementById('verifySentInbox');
    if (inbox) {
        inbox.hidden = false;
        inbox.className = 'auth-submit auth-inbox';
        inbox.textContent = 'Open my library';
        inbox.href = '/';
        if (typeof inbox.removeAttribute === 'function') inbox.removeAttribute('target');
    }
    ['verifyCodeForm', 'verifySentNote', 'verifySentQuiz', 'verifySentResend', 'verifySentLogin', 'verifySentRestart'].forEach(id => {
        const element = document.getElementById(id);
        if (element) element.hidden = true;
    });
    const status = document.getElementById('verifySentStatus');
    if (status) status.textContent = '';
}

// After sign-up: the "check your inbox" step. The log-in form keeps the email, so
// "Already confirmed? Log in" only needs the password.
function showVerificationSent(email, { emailFailed = false, emailSlow = false } = {}) {
    const loginField = document.getElementById('loginUsername');
    if (loginField) loginField.value = email;
    if (showInboxPanel('verify', email, { emailFailed, emailSlow })) return;
    // Pages without the inbox step: the log-in form with the message and resend button.
    showLoginForm(false);
    document.getElementById('authTitle').textContent = 'Check your inbox';
    setAuthContext('One more step and your library opens.');
    if (loginField) loginField.value = email;
    displayAuthSuccess(`We sent a link to ${email}. Open it to confirm your account (it works for 48 hours), then log in here. Nothing after a few minutes? Look in spam, or send it again below.`);
    const resend = document.getElementById('resendVerificationContainer');
    if (resend) resend.style.display = 'block';
}

async function login(username, password) {
    const formData = new URLSearchParams();
    formData.append('username', username);
    formData.append('password', password);

    const response = await fetch(`${AUTH_API_BASE}/auth/login`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
        credentials: 'same-origin',
        body: formData
    });

    if (!response.ok) {
        const error = await response.json().catch(() => ({}));
        if (response.status === 429) throw new Error(authErrorMessage(error, 'Too many attempts. Please wait a minute and try again.'));
        // Check if it's an email verification error (403)
        if (response.status === 403) {
            // Right password, email not confirmed yet: take the emailed code right here.
            if (error && error.unverified === true && typeof error.email === 'string' && showInboxPanel('pending', error.email)) return;
            const errorMsg = error.detail || 'Please verify your email address before logging in.';
            // Check if it's a deactivated account error
            if (errorMsg.toLowerCase().includes('deactivated') || errorMsg.toLowerCase().includes('reactivate')) {
                // The password was right: offer the button, and say where it is. The caller
                // shows the thrown message, so the hint goes in it (it used to be shown here
                // and then replaced by the server's bare text).
                showReactivateOption(username);
                throw new Error(/reactivate account/i.test(errorMsg) ? errorMsg : `${errorMsg} Press "Reactivate account" below to bring it back.`);
            }
            throw new Error(errorMsg);
        }
        throw new Error(error.detail || 'Invalid credentials');
    }

    const data = await response.json();
    if (data && data.two_factor_required) {
        showTwoFactorForm();
        return;
    }
    finishLogin(data);
}

// A finished log-in (password, or password plus code): keep the member, then open the library.
function finishLogin(data) {
    saveAuthData(data.access_token, data.user);
    try {
        if (
            data.return_prompt?.eligible
            && Number(data.return_prompt.days_away) >= 3
            && typeof data.return_prompt.engagement_token === 'string'
            && data.return_prompt.engagement_token.length >= 32
        ) {
            sessionStorage.setItem(RETURN_PROMPT_KEY, JSON.stringify({
                days_away: Math.min(Number(data.return_prompt.days_away), 90),
                engagement_token: data.return_prompt.engagement_token,
                created_at: Date.now(),
                shown: false,
            }));
        } else {
            sessionStorage.removeItem(RETURN_PROMPT_KEY);
        }
    } catch (error) {
        // The return deck is optional and never blocks login.
    }
    // The anonymous page deliberately does not include private dashboard markup.
    // Reload after the session cookie is set so the server can return the full app.
    window.location.assign(consumeDiscoverAuthReturn());
}

// The session ended while this page was open: it ran out, the password changed on another
// device, or someone used "Sign out everywhere else". Say so above the log-in form.
function showSessionEnded() {
    const landing = document.getElementById('landingPage');
    const alreadyShowing = Boolean(landing) && landing.style.display === 'block';
    showAuthModal();
    if (alreadyShowing || !document.getElementById('mainContainer')) return;
    setAuthContext('You were signed out on this browser. Log in to get back to your library.');
}

// logout({ ask: false }) skips the question, for callers that already ended the session
// on the server (deactivating the account).
async function logout(options) {
    if ((options && options.ask === false) || confirm('Are you sure you want to logout?')) {
        // Stop this member's phone/desktop notifications on this device first.
        if (window.omniPush && typeof window.omniPush.forgetDevice === 'function') {
            await window.omniPush.forgetDevice();
        }
        try {
            await fetch(`${AUTH_API_BASE}/auth/logout`, {
                method: 'POST',
                credentials: 'same-origin'
            });
        } catch (error) {
            console.error('Logout request failed:', error);
        }
        clearAuth();
        location.reload();
    }
}

// Make logout globally accessible
window.logout = logout;

// ============================================================================
// UI Functions
// ============================================================================

function showAuthModal() {
    // Show landing page instead of modal
    const landing = document.getElementById('landingPage');
    // The library's notification count asks the server every 30 seconds and lands here
    // while signed out. Starting the card over each time hid the two-factor code box,
    // a half-typed sign-up and any error under the form (Nov 28 2026 sweep), so only the
    // first call picks the log-in form.
    const alreadyShowing = landing.style.display === 'block';
    landing.style.display = 'block';
    // Initialize landing page enhancements
    if (window.initLandingPageEnhancements) {
      window.initLandingPageEnhancements();
    }
    const mainContainer = document.getElementById('mainContainer');
    if (mainContainer) {
        mainContainer.style.display = 'none';
    }
    if (!alreadyShowing) document.getElementById('authError').textContent = '';
    
    // Hide user display and logout button when showing landing page
    const userDisplay = document.getElementById('userDisplay');
    const logoutBtn = document.getElementById('logoutBtn');
    if (userDisplay) userDisplay.style.display = 'none';
    if (logoutBtn) logoutBtn.style.display = 'none';
    
    // Hide notification bell
    const notificationBell = document.getElementById('notificationBell');
    if (notificationBell) {
        notificationBell.style.display = 'none';
    }
    
    window.resetFriendsPanel?.();
    window.resetSiteStatsLink?.();
    window.resetForYou?.();
    window.resetYearGoals?.();
    window.resetFriendRecs?.();
    window.resetFriendFeed?.();
    window.resetInstallCard?.();
    window.resetMonthlyChallenge?.();
    window.resetSeasonCard?.();
    window.resetOnThisDay?.();
    window.resetYearSoFar?.();
    window.resetNewYearPledge?.();
    window.resetAwardsBallot?.();
    window.resetAdventCard?.();
    window.resetSupportAsk?.();
    window.resetBadges?.();
    
    // Hide footer for logged-in view when showing landing page
    const mainFooter = document.getElementById('mainFooter');
    if (mainFooter) {
        mainFooter.style.display = 'none';
    }

    if (alreadyShowing) return;

    // Hide both forms initially
    document.getElementById('loginForm').style.display = 'none';
    document.getElementById('registerForm').style.display = 'none';

    // Show login form by default (no scroll on initial load)
    showLoginForm(false);
}

function hideAuthModal() {
    // Hide landing page
    document.getElementById('landingPage').style.display = 'none';
}

function showMainUI() {
    // Public responses intentionally omit private controls. A successful login sets
    // the HttpOnly cookie and then reloads into the complete dashboard response.
    if (!document.getElementById('mainContainer')) {
        window.location.assign('/');
        return;
    }
    document.getElementById('mainContainer').style.display = 'block';
    document.getElementById('landingPage').style.display = 'none';
    // Show footer for logged-in view
    const mainFooter = document.getElementById('mainFooter');
    if (mainFooter) {
        mainFooter.style.display = 'block';
    }
    // Show notification bell
    const notificationBell = document.getElementById('notificationBell');
    if (notificationBell) {
        notificationBell.style.display = 'flex';
    }
    if (typeof restoreSidebarState === 'function') restoreSidebarState();
    
    // Load friends list and notification count
    if (typeof loadFriendsList === 'function') {
        loadFriendsList();
    }
    window.refreshSiteStatsLink?.();
    // home.js waits for these home cards before showing the library, so it doesn't jump,
    // and reuses them for its first refresh instead of asking a second time.
    const homeCards = [window.refreshForYou?.(), window.refreshYearGoals?.()];
    window.refreshFriendRecs?.();
    window.refreshFriendFeed?.();
    window.refreshReviewInbox?.();
    homeCards.push(window.refreshMonthlyChallenge?.(), window.refreshSeasonCard?.(), window.refreshBadges?.(),
        window.refreshOnThisDay?.());
    window.dashboardHomeCards = homeCards;
    window.refreshYearSoFar?.();
    window.refreshNewYearPledge?.();
    window.refreshAwardsBallot?.();
    window.refreshAdventCard?.();
    window.refreshSupportAsk?.();
    window.refreshInstallCard?.();
    if (typeof updateNotificationCount === 'function') {
        updateNotificationCount();
        // Set up interval to refresh notification count every 30 seconds
        if (typeof notificationCountInterval !== 'undefined' && notificationCountInterval) {
            clearInterval(notificationCountInterval);
        }
        if (typeof setInterval !== 'undefined') {
            notificationCountInterval = setInterval(updateNotificationCount, 30000);
        }
    }
}

function showLoginForm(scroll = true) {
    hideAuthPanels();
    document.getElementById('loginForm').style.display = 'block';
    document.getElementById('registerForm').style.display = 'none';
    document.getElementById('forgotPasswordForm').style.display = 'none';
    document.getElementById('resetPasswordForm').style.display = 'none';
    document.getElementById('resendVerificationContainer').style.display = 'none';
    document.getElementById('authTitle').textContent = 'Log in to OmniTrackr';
    setAuthContext('Welcome back. Pick up where you left off.');
    document.getElementById('authError').textContent = '';
    document.getElementById('authSuccess').style.display = 'none';
    clearAuthFormErrors();
    const reactivateContainer = document.getElementById('reactivateContainer');
    if (reactivateContainer) {
        reactivateContainer.style.display = 'none';
    }
    if (scroll) revealAuthCard();
}

// Switching forms starts each one without old messages under its boxes.
function clearAuthFormErrors() {
    ['loginFormElement', 'registerFormElement', 'forgotPasswordFormElement', 'resetPasswordFormElement']
        .forEach(id => clearFormErrors(document.getElementById(id)));
}

// The line under the form title, when the page has one.
function setAuthContext(text) {
    const context = document.querySelector('.auth-container .auth-context');
    if (context) context.textContent = text;
}

// Bring the form card into view: in a pop-up on the homepage (public-landing.js),
// otherwise by scrolling to the sign-up section.
function revealAuthCard() {
    if (!landingVisible()) return;
    if (window.OmniAuthDialog && window.OmniAuthDialog.open()) return;
    setTimeout(() => {
        document.querySelector('.landing-auth')?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }, 100);
}

function landingVisible() {
    const landing = document.getElementById('landingPage');
    if (!landing) return false;
    if (typeof getComputedStyle !== 'function') return landing.style.display === 'block';
    return getComputedStyle(landing).display !== 'none';
}

function savedGuestTitles() {
    try {
        const list = JSON.parse(localStorage.getItem('omnitrackr_guest_list') || '[]');
        return Array.isArray(list) ? list.length : 0;
    } catch (error) {
        return 0;
    }
}

// "Started signing up": the email form opening or a Google sign-up button, once per visit.
function reportSignupStart() {
    reportFunnelEvent('signup_form_opened');
    if (savedGuestTitles()) reportFunnelEvent('guest_list_signup');
}

// The email form's own steps (Site stats, "Email sign-up form"), so a report can show
// where people who chose email stopped: opened, typed an address, a password, pressed Create.
function reportEmailFormOpened() {
    reportSignupStart();
    reportFunnelEvent('signup_email_opened');
}

function showRegisterForm(scroll = true, { report = true } = {}) {
    // A sign-up already waits for its code here (the pop-up was closed, or this is a
    // "Start tracking" button pressed again): the code step, not an empty form. "Try a
    // different email" clears the waiting sign-up first, so it still gets the form.
    if (signupWaiting && showInboxPanel(signupWaiting.mode, signupWaiting.email)) {
        if (scroll) revealAuthCard();
        return;
    }
    hideAuthPanels();
    if (report) reportEmailFormOpened();
    document.getElementById('loginForm').style.display = 'none';
    document.getElementById('registerForm').style.display = 'block';
    document.getElementById('forgotPasswordForm').style.display = 'none';
    document.getElementById('resetPasswordForm').style.display = 'none';
    document.getElementById('authTitle').textContent = 'Create your free account';
    const saved = savedGuestTitles();
    setAuthContext(pendingPollDraft()
        ? 'Your shortlist is saved. Make a free account and the poll link is yours.'
        : saved
        ? `Free and private by default. The ${saved === 1 ? 'title' : `${saved} titles`} you saved move${saved === 1 ? 's' : ''} into your library when you log in.`
        : 'Free, private by default, ready in a minute.');
    document.getElementById('authError').textContent = '';
    document.getElementById('authSuccess').style.display = 'none';
    clearAuthFormErrors();
    foldUsernameField();
    if (scroll) revealAuthCard();
}

function showForgotPasswordForm(scroll = true) {
    hideAuthPanels();
    document.getElementById('loginForm').style.display = 'none';
    document.getElementById('registerForm').style.display = 'none';
    document.getElementById('forgotPasswordForm').style.display = 'block';
    document.getElementById('resetPasswordForm').style.display = 'none';
    document.getElementById('authTitle').textContent = 'Reset your password';
    setAuthContext("Enter the email on your account and we'll send a link to choose a new one.");
    document.getElementById('authError').textContent = '';
    document.getElementById('authSuccess').style.display = 'none';
    clearAuthFormErrors();
    if (scroll) revealAuthCard();
}

function showResetPasswordForm(resetToken = null, scroll = true) {
    hideAuthPanels();
    document.getElementById('loginForm').style.display = 'none';
    document.getElementById('registerForm').style.display = 'none';
    document.getElementById('forgotPasswordForm').style.display = 'none';
    document.getElementById('resetPasswordForm').style.display = 'block';
    document.getElementById('authTitle').textContent = 'Choose a new password';
    setAuthContext('You\'ll use it the next time you log in.');
    document.getElementById('authError').textContent = '';
    document.getElementById('authSuccess').style.display = 'none';
    clearAuthFormErrors();
    if (resetToken) {
        document.getElementById('resetPasswordFormElement').dataset.resetToken = resetToken;
    }
    if (scroll) revealAuthCard();
}

function updateUserDisplay() {
    const user = getUser();
    if (user) {
        const userDisplay = document.getElementById('userDisplay');
        const userDisplayText = document.getElementById('userDisplayText');
        const userProfilePicture = document.getElementById('userProfilePicture');
        
        if (userDisplayText) {
            userDisplayText.textContent = user.username;
        }
        
        if (userProfilePicture) {
            if (user.profile_picture_url) {
                userProfilePicture.src = user.profile_picture_url;
            } else {
                userProfilePicture.src = '/static/default-avatar.svg';
            }
        }
        
        userDisplay.style.display = 'inline-flex';
        userDisplay.onclick = openAccountModal;
        document.getElementById('logoutBtn').style.display = 'inline-block';
    } else {
        document.getElementById('userDisplay').style.display = 'none';
        document.getElementById('logoutBtn').style.display = 'none';
    }
}

function displayAuthError(message) {
    document.getElementById('authError').textContent = message;
    document.getElementById('authSuccess').style.display = 'none';
}

function showReactivateOption(usernameOrEmail) {
    // Create or show reactivate button
    let reactivateContainer = document.getElementById('reactivateContainer');
    if (!reactivateContainer) {
        reactivateContainer = document.createElement('div');
        reactivateContainer.id = 'reactivateContainer';
        reactivateContainer.className = 'reactivate-container';
        document.getElementById('loginForm').appendChild(reactivateContainer);
    }
    
    reactivateContainer.innerHTML = `
        <button type="button" id="reactivateBtn" class="auth-ghost">Reactivate account</button>
    `;
    
    document.getElementById('reactivateBtn').onclick = () => {
        const password = document.getElementById('loginPassword').value;
        if (!password) {
            displayAuthError('Please enter your password to reactivate your account.');
            return;
        }
        reactivateAccount(usernameOrEmail, password);
    };
    
    reactivateContainer.style.display = 'block';
}

async function reactivateAccount(usernameOrEmail, password) {
    const reactivateBtn = document.getElementById('reactivateBtn');
    const originalText = reactivateBtn.textContent;
    reactivateBtn.disabled = true;
    reactivateBtn.textContent = 'Reactivating…';
    
    try {
        const response = await fetch(`${AUTH_API_BASE}/auth/reactivate`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                username: usernameOrEmail,
                password: password
            })
        });
        
        if (response.ok) {
            await response.json().catch(() => null);
            displayAuthSuccess('Your account is active again. Opening your library…');
            document.getElementById('reactivateContainer').style.display = 'none';
            // The password was just checked, so log straight in instead of asking for it
            // again (a two-factor account gets its code box from login()).
            try {
                await login(usernameOrEmail, password);
            } catch (loginError) {
                displayAuthError(loginError.message || 'Your account is active again. Log in to open your library.');
            }
        } else {
            const error = await response.json();
            displayAuthError(error.detail || 'Failed to reactivate account. Please try again.');
        }
    } catch (error) {
        displayAuthError('Failed to reactivate account. Please try again.');
    } finally {
        reactivateBtn.disabled = false;
        reactivateBtn.textContent = originalText;
    }
}

function displayAuthSuccess(message) {
    const successEl = document.getElementById('authSuccess');
    successEl.textContent = message;
    successEl.style.display = 'block';
    document.getElementById('authError').textContent = '';
}

// ============================================================================
// Event Handlers
// ============================================================================

function setupAuthHandlers() {
    // Login form submission
    document.getElementById('loginFormElement').addEventListener('submit', async (e) => {
        e.preventDefault();
        const username = document.getElementById('loginUsername').value.trim();
        const password = document.getElementById('loginPassword').value;
        clearFormErrors(e.target);
        if (!username) {
            if (!showFieldError('loginUsername', 'Enter your username or the email you signed up with.')) displayAuthError('Enter your username or email.');
            return;
        }
        if (!password) {
            if (!showFieldError('loginPassword', 'Enter your password.')) displayAuthError('Enter your password.');
            return;
        }

        const button = e.target.querySelector('button[type="submit"]');
        const label = button ? button.textContent : '';
        if (button) { button.disabled = true; button.textContent = 'Logging in…'; }
        try {
            await login(username, password);
            // Hide resend button on successful login
            document.getElementById('resendVerificationContainer').style.display = 'none';
        } catch (error) {
            displayAuthError(error.message);
            // Show resend button if it's a verification error
            if (error.message.toLowerCase().includes('verify')) {
                document.getElementById('resendVerificationContainer').style.display = 'block';
            } else {
                document.getElementById('resendVerificationContainer').style.display = 'none';
            }
        } finally {
            if (button) { button.disabled = false; button.textContent = label; }
        }
    });

    // Resend verification email button. A username can't receive mail, so ask for
    // the email in a box right above the button instead of a browser prompt.
    document.getElementById('resendVerificationBtn').addEventListener('click', async () => {
        const usernameOrEmail = document.getElementById('loginUsername').value.trim();
        const emailField = document.getElementById('resendVerificationEmail');
        const emailBox = document.getElementById('resendVerificationEmailField');
        let email = EMAIL_PATTERN.test(usernameOrEmail) ? usernameOrEmail : (emailField ? emailField.value.trim() : '');
        if (!EMAIL_PATTERN.test(email)) {
            if (emailBox && emailBox.hidden) {
                emailBox.hidden = false;
                if (emailField) emailField.focus();
                return;
            }
            displayAuthError('Enter the email address you signed up with, and we\'ll resend the link.');
            if (emailField) emailField.focus();
            return;
        }

        // Disable button while sending
        const btn = document.getElementById('resendVerificationBtn');
        btn.disabled = true;
        btn.textContent = 'Sending…';

        try {
            const response = await fetch(`${AUTH_API_BASE}/auth/resend-verification?email=${encodeURIComponent(email)}`, {
                method: 'POST',
            });

            if (response.ok) {
                displayAuthSuccess('Sent. Open the newest email from us, and look in spam if it is not in your inbox.');
                document.getElementById('resendVerificationContainer').style.display = 'none';
            } else {
                const error = await response.json();
                displayAuthError(error.detail || 'Failed to resend verification email.');
            }
        } catch (error) {
            displayAuthError('Failed to resend verification email. Please try again.');
        } finally {
            // Re-enable button
            btn.disabled = false;
            btn.textContent = 'Send a new link';
        }
    });

    document.getElementById('registerFormElement').addEventListener('focusin', () => reportEmailFormOpened());
    setupUsernameSuggestion();

    // Register form submission
    document.getElementById('registerFormElement').addEventListener('submit', async (e) => {
        e.preventDefault();
        reportFunnelEvent('signup_email_pressed');
        const email = document.getElementById('registerEmail').value.trim();
        const usernameField = document.getElementById('registerUsername');
        // Autofill can set the email without the events that fill the folded username box.
        if (!usernameField.value.trim() && usernameField.dataset && usernameField.dataset.edited !== 'true') {
            usernameField.value = suggestUsername(email);
            if (usernameField.value) usernameField.dataset.suggested = 'true';
            updateUsernameLine();
        }
        const username = usernameField.value.trim();
        const password = document.getElementById('registerPassword').value;
        // The homepage form has a show-password button instead of a second password box.
        const confirmField = document.getElementById('registerConfirmPassword');
        const confirmPassword = confirmField ? confirmField.value : password;

        clearFormErrors(e.target);
        const problem = signupFieldProblem(email, username, password, confirmPassword);
        if (problem) {
            reportFunnelEvent('signup_rejected_invalid');
            const box = { registerEmail: 'email', registerUsername: 'username' }[problem.field] || 'password';
            reportFunnelEvent(`signup_check_${box}`);
            if (!showFieldError(problem.field, problem.message)) displayAuthError(problem.message);
            return;
        }

        const button = e.target.querySelector('button[type="submit"]');
        const label = button ? button.textContent : '';
        if (button) { button.disabled = true; button.textContent = 'Creating your account…'; }
        try {
            await register(email, username, password);
        } catch (error) {
            // "That username is taken" belongs under the username box, and so on.
            const field = signupFieldFor(error.message);
            const message = field === 'registerUsername' ? offerAnotherUsername(error.message) : error.message;
            if (!field || !showFieldError(field, message)) displayAuthError(message);
        } finally {
            if (button) { button.disabled = false; button.textContent = label; }
        }
    });

    // Switch to register
    document.getElementById('showRegister').addEventListener('click', (e) => {
        e.preventDefault();
        showRegisterForm();
    });

    // Switch to login
    document.getElementById('showLogin').addEventListener('click', (e) => {
        e.preventDefault();
        showLoginForm();
    });

    // Show forgot password
    document.getElementById('showForgotPassword').addEventListener('click', (e) => {
        e.preventDefault();
        showForgotPasswordForm();
    });

    // Back to login from forgot password
    document.getElementById('backToLogin').addEventListener('click', (e) => {
        e.preventDefault();
        showLoginForm();
    });

    // Forgot password form submission
    document.getElementById('forgotPasswordFormElement').addEventListener('submit', async (e) => {
        e.preventDefault();
        const email = document.getElementById('forgotPasswordEmail').value.trim();
        clearFormErrors(e.target);
        if (!EMAIL_PATTERN.test(email)) {
            if (!showFieldError('forgotPasswordEmail', 'Enter the email address on your account.')) displayAuthError('Enter the email address on your account.');
            return;
        }

        const button = e.target.querySelector('button[type="submit"]');
        const label = button ? button.textContent : '';
        if (button) { button.disabled = true; button.textContent = 'Sending…'; }
        try {
            const response = await fetch(`${AUTH_API_BASE}/auth/request-password-reset?email=${encodeURIComponent(email)}`, {
                method: 'POST',
            });

            if (response.ok) {
                document.getElementById('forgotPasswordFormElement').reset();
                if (!showInboxPanel('reset', email)) {
                    displayAuthSuccess(`If ${email} has an account, a reset link is on its way. It can take a few minutes, so check spam too.`);
                }
            } else {
                const error = await response.json().catch(() => ({}));
                displayAuthError(authErrorMessage(error, "We couldn't send the reset link. Please try again."));
            }
        } catch (error) {
            displayAuthError("We couldn't send the reset link. Check your connection and try again.");
        } finally {
            if (button) { button.disabled = false; button.textContent = label; }
        }
    });

    // Reset password form submission
    document.getElementById('resetPasswordFormElement').addEventListener('submit', async (e) => {
        e.preventDefault();
        const newPassword = document.getElementById('newPassword').value;
        // The form has a Show button instead of a second box; older pages still have both.
        const confirmField = document.getElementById('confirmNewPassword');
        const confirmPassword = confirmField ? confirmField.value : newPassword;

        clearFormErrors(e.target);
        if (newPassword.length < 8) {
            if (!showFieldError('newPassword', 'Use at least 8 characters for your password.')) displayAuthError('Use at least 8 characters for your password.');
            return;
        }

        if (newPassword !== confirmPassword) {
            if (!showFieldError('confirmNewPassword', "The two passwords don't match.")) displayAuthError("The two passwords don't match.");
            return;
        }

        // Get token from URL or dataset
        const urlParams = new URLSearchParams(window.location.search);
        const token = urlParams.get('reset_token') || 
                     e.target.dataset.resetToken || 
                     urlParams.get('token');

        if (!token) {
            displayAuthError('This reset link is missing its code. Open the newest link from your email, or ask for a new one.');
            return;
        }

        const button = e.target.querySelector('button[type="submit"]');
        const label = button ? button.textContent : '';
        if (button) { button.disabled = true; button.textContent = 'Saving…'; }
        try {
            const response = await fetch(`${AUTH_API_BASE}/auth/reset-password`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ token, new_password: newPassword }),
            });

            if (response.ok) {
                await response.json().catch(() => ({}));
                e.target.reset();
                window.history.replaceState({}, document.title, window.location.pathname);
                showLoginForm();
                displayAuthSuccess('Your new password is saved. Log in with it below.');
            } else {
                const error = await response.json().catch(() => ({}));
                const message = authErrorMessage(error, "We couldn't save that password. The link may have expired, so ask for a new one if this keeps happening.");
                if (/expired|invalid/i.test(message)) displayAuthError('This reset link has expired or was already used. Ask for a new one from "Forgot password?" on the log-in form.');
                else if (!/password/i.test(message) || !showFieldError('newPassword', message)) displayAuthError(message);
            }
        } catch (error) {
            displayAuthError("We couldn't save that password. Check your connection and try again.");
        } finally {
            if (button) { button.disabled = false; button.textContent = label; }
        }
    });

    // Logout button
    const logoutBtn = document.getElementById('logoutBtn');
    if (logoutBtn) {
        logoutBtn.addEventListener('click', logout);
    }
}

// ============================================================================
// Initialization
// ============================================================================

// ============================================================================
// Two-factor code step
// ============================================================================

// After a correct password (or Google), accounts with two-factor sign-in on are
// asked for a code. The server keeps the half-finished sign-in in an HttpOnly
// cookie for 10 minutes, so this form only sends the code.
let twoFactorRecoveryMode = false;
// Google already used the friend invite on the server, as finishGoogleSignIn assumes.
let twoFactorFromGoogle = false;

function hideTwoFactorForm() {
    const form = document.getElementById('twoFactorForm');
    if (form) form.style.display = 'none';
}

function setTwoFactorMode(recovery) {
    twoFactorRecoveryMode = Boolean(recovery);
    const prompt = document.getElementById('twoFactorPrompt');
    const label = document.getElementById('twoFactorCodeLabel');
    const input = document.getElementById('twoFactorCode');
    const toggle = document.getElementById('twoFactorUseRecovery');
    if (prompt) {
        prompt.textContent = twoFactorRecoveryMode
            ? 'Type one of the recovery codes you saved when you turned on two-factor sign-in. Each one works once. Lost those too? Email omnitrackr@gmail.com from the address on your account.'
            : 'Open your authenticator app and type the six-digit code it shows for OmniTrackr.';
    }
    if (label) label.textContent = twoFactorRecoveryMode ? 'Recovery code' : 'Six-digit code';
    if (input) {
        input.value = '';
        if (typeof input.setAttribute === 'function') {
            input.setAttribute('inputmode', twoFactorRecoveryMode ? 'text' : 'numeric');
            input.setAttribute('autocomplete', twoFactorRecoveryMode ? 'off' : 'one-time-code');
            input.setAttribute('placeholder', twoFactorRecoveryMode ? 'xxxxx-xxxxx' : '123456');
        }
    }
    if (toggle) toggle.textContent = twoFactorRecoveryMode ? 'Use a code from the app instead' : 'Lost your phone? Use a recovery code';
    clearFieldError('twoFactorCode');
}

function showTwoFactorForm(scroll = true) {
    hideAuthForms();
    hideAuthPanels();
    const form = document.getElementById('twoFactorForm');
    if (!form) return;
    form.style.display = 'block';
    document.getElementById('authTitle').textContent = 'Enter your code';
    setAuthContext('Two-factor sign-in is on for this account.');
    document.getElementById('authError').textContent = '';
    document.getElementById('authSuccess').style.display = 'none';
    setTwoFactorMode(false);
    if (scroll) revealAuthCard();
    const input = document.getElementById('twoFactorCode');
    if (input && typeof input.focus === 'function') setTimeout(() => input.focus(), 0);
}

function twoFactorCodeProblem(code) {
    if (!code) return twoFactorRecoveryMode ? 'Type one of your recovery codes.' : 'Type the six-digit code from your app.';
    if (!twoFactorRecoveryMode && !/^\d{6}$/.test(code.replace(/\s+/g, ''))) {
        return 'The code from your app is six digits. Lost your phone? Use a recovery code instead.';
    }
    return '';
}

async function submitTwoFactorCode(code, rememberDevice) {
    const response = await fetch(`${AUTH_API_BASE}/auth/login/two-factor`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'same-origin',
        body: JSON.stringify({ code, remember_device: Boolean(rememberDevice) }),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
        const error = new Error(authErrorMessage(data, response.status === 429
            ? 'Too many attempts. Please wait a minute and try again.'
            : "That code didn't work. Try the newest one."));
        error.status = response.status;
        throw error;
    }
    if (Number.isInteger(data.recovery_codes_left)) {
        const left = data.recovery_codes_left;
        const message = left === 0
            ? 'You used your last recovery code. Open Settings, then Sign-in, and get a new set now.'
            : `You used a recovery code. ${left} left. You can get a new set in Settings, under Sign-in.`;
        try { sessionStorage.setItem('omnitrackr_pending_notice', JSON.stringify({ message, tone: left <= 2 ? 'error' : 'info' })); } catch (_) { /* optional */ }
    }
    if (twoFactorFromGoogle) clearFriendInvite();
    finishLogin(data);
}

function setupTwoFactorHandlers() {
    const formElement = document.getElementById('twoFactorFormElement');
    if (!formElement || typeof formElement.addEventListener !== 'function') return;
    formElement.addEventListener('submit', async (e) => {
        e.preventDefault();
        clearFormErrors(e.target);
        const input = document.getElementById('twoFactorCode');
        const code = (input ? input.value : '').trim();
        const problem = twoFactorCodeProblem(code);
        if (problem) {
            if (!showFieldError('twoFactorCode', problem)) displayAuthError(problem);
            return;
        }
        const remember = document.getElementById('twoFactorRemember');
        const button = e.target.querySelector('button[type="submit"]');
        const label = button ? button.textContent : '';
        if (button) { button.disabled = true; button.textContent = 'Checking…'; }
        try {
            await submitTwoFactorCode(code, remember && remember.checked);
        } catch (error) {
            if (error.status === 401 && /timed out/i.test(error.message)) {
                showLoginForm();
                displayAuthError(error.message);
            } else if (error.status === 401) {
                if (!showFieldError('twoFactorCode', error.message)) displayAuthError(error.message);
                if (input) input.value = '';
            } else {
                displayAuthError(error.message);
            }
        } finally {
            if (button) { button.disabled = false; button.textContent = label; }
        }
    });
    const toggle = document.getElementById('twoFactorUseRecovery');
    if (toggle && typeof toggle.addEventListener === 'function') {
        toggle.addEventListener('click', (e) => {
            e.preventDefault();
            setTwoFactorMode(!twoFactorRecoveryMode);
            const input = document.getElementById('twoFactorCode');
            if (input && typeof input.focus === 'function') input.focus();
        });
    }
    const back = document.getElementById('twoFactorBack');
    if (back && typeof back.addEventListener === 'function') {
        back.addEventListener('click', (e) => {
            e.preventDefault();
            showLoginForm();
        });
    }
}

// ============================================================================
// Sign in with Google
// ============================================================================

// /auth/google/callback sends people back with ?google_error=<code>. Each code has
// its own sentence here, so no text from the address bar is ever shown.
const GOOGLE_ERRORS = {
    cancelled: 'Google sign-in was cancelled. Try again, or use your email below.',
    expired: 'That Google sign-in took too long or was opened in another tab. Please try again.',
    failed: "Google sign-in didn't work this time. Please try again, or use your email below.",
    unverified: "Google couldn't confirm current ownership of this address. Use the email form below to sign up or log in.",
    deactivated: 'This account is deactivated. Log in with your password to reactivate it, or reset your password first.',
    unavailable: "Google sign-in isn't available right now. Use your email below.",
};

function googleErrorMessage(code) {
    return Object.hasOwn(GOOGLE_ERRORS, code) ? GOOGLE_ERRORS[code] : GOOGLE_ERRORS.failed;
}

function setupGoogleSignIn() {
    // A friend's invite link travels with the visitor to Google and back.
    if (typeof document.querySelectorAll !== 'function') return;
    document.querySelectorAll('[data-google-signin]').forEach(link => {
        link.addEventListener('click', () => {
            if (link.hasAttribute('data-google-signup')) reportSignupStart();
            const invite = getFriendInvite();
            link.href = invite ? `/auth/google/start?invite=${encodeURIComponent(invite)}` : '/auth/google/start';
        });
    });
}

// The callback already set the session cookie; learn who signed in, then open the
// library (or the page the visitor was on before signing up) like a password login.
async function finishGoogleSignIn() {
    try {
        const response = await fetch(`${AUTH_API_BASE}/account/me`, { credentials: 'same-origin', cache: 'no-store' });
        const user = response.ok ? await response.json() : null;
        if (!user || !Number.isSafeInteger(user.id) || user.id < 1 || typeof user.username !== 'string') {
            throw new Error('No session');
        }
        saveAuthData(null, user);
        clearFriendInvite();
        try { sessionStorage.removeItem(RETURN_PROMPT_KEY); } catch (_) { /* optional */ }
        window.location.replace(consumeDiscoverAuthReturn());
    } catch (_) {
        window.history.replaceState({}, document.title, window.location.pathname);
        showAuthModal();
        displayAuthError(GOOGLE_ERRORS.failed);
    }
}

function initAuth() {
    captureDiscoverAuthReturn();
    captureFriendInvite();
    captureDemoStartIntent();
    setupAuthHandlers();
    setupPasswordHelpers();
    setupGoogleSignIn();
    setupTwoFactorHandlers();
    setupInboxPanel();
    watchAuthDialogClose();

    // Check URL parameters for email verification or password reset
    const urlParams = new URLSearchParams(window.location.search);

    if (urlParams.get('signed_in') === 'google' && document.documentElement.dataset.publicShell !== 'true') {
        return finishGoogleSignIn();
    }
    const verifyToken = urlParams.get('token');
    const resetToken = urlParams.get('reset_token');
    const emailVerified = urlParams.get('email_verified');
    const passwordReset = urlParams.get('password_reset');
    const emailChangeToken = urlParams.get('email_change_token');
    const emailChange = urlParams.get('email_change');
    
    // Handle email change verification
    if (emailChangeToken && emailChange === 'true') {
        handleEmailChangeVerification(emailChangeToken);
        return;
    }
    
    // Handle email verification
    if (verifyToken && emailVerified === 'true') {
        handleEmailVerification(verifyToken);
        return;
    }
    
    // Handle password reset
    if (resetToken) {
        showAuthModal();
        revealAuthCard();
        showResetPasswordForm(resetToken);
        return;
    }
    
    // Handle successful verification redirect
    if (emailVerified === 'true' && !verifyToken) {
        showAuthModal();
        revealAuthCard();
        showLoginForm();
        displayAuthSuccess('Your email is confirmed. Log in to open your library.');
        // Clean URL
        window.history.replaceState({}, document.title, window.location.pathname);
        return;
    }
    
    // Handle successful password reset redirect
    if (passwordReset === 'true') {
        showAuthModal();
        revealAuthCard();
        showLoginForm();
        displayAuthSuccess('Your new password is saved. Log in with it below.');
        // Clean URL
        window.history.replaceState({}, document.title, window.location.pathname);
        return;
    }

    // Verification and password-reset links must work before login. Once those
    // links have been handled, only the server-selected dashboard may show the
    // private UI; stale localStorage must not reveal it on the public shell.
    if (document.documentElement.dataset.publicShell === 'true') {
        showAuthModal();
        const leftover = checkLeftoverSession();
        // Google sign-in for an account with two-factor on comes back here for the code.
        if (urlParams.get('two_factor') === '1') {
            window.history.replaceState({}, document.title, window.location.pathname + '#landing-auth');
            twoFactorFromGoogle = true;
            showTwoFactorForm();
            return;
        }
        if (urlParams.has('google_error')) {
            if (knownMember()) showLoginForm(false);
            else showRegisterForm(false, { report: false });
            displayAuthError(googleErrorMessage(urlParams.get('google_error')));
            window.history.replaceState({}, document.title, window.location.pathname + '#landing-auth');
            revealAuthCard();
            return;
        }
        // "I have an account" buttons: open the log-in form even on a browser that hasn't signed in before.
        if (window.location.hash === '#login') {
            showLoginForm();
            return;
        }
        if (signupWaitingMarked()) {
            resumeWaitingSignup().then(resumed => { if (!resumed) openPublicAuthCard(urlParams); });
            return;
        }
        if (leftover) {
            leftover.then(ended => (ended ? openSignedOutLogin(urlParams) : openPublicAuthCard(urlParams)));
            return;
        }
        openPublicAuthCard(urlParams);
        return;
    }
    return openSignedInPage();
}

// The server only sends the guest homepage to a browser without a session cookie, but the
// browser can still hold the signed-in hint from a session that ran out. site-nav.js leaves
// the header alone here, and this asks the server once. A live session (this page came back
// from the browser's cache) gets "My library" back. An ended one is forgotten, so the header
// keeps "Log in" and "My library" stops pointing at this same page.
// Resolves true when the session has ended, false otherwise; null when there is no hint.
function checkLeftoverSession() {
    let hint = false;
    try { hint = Boolean(localStorage.getItem(USER_KEY) || localStorage.getItem(TOKEN_KEY)); } catch (_) { return null; }
    if (!hint || typeof fetch !== 'function') return null;
    return fetch(`${AUTH_API_BASE}/account/me`, { credentials: 'same-origin', cache: 'no-store' })
        .then(response => {
            if (response.ok) {
                window.OmniMemberHeader?.();
                return false;
            }
            if (response.status !== 401) return false;
            forgetLeftoverSession();
            return true;
        })
        .catch(() => false);
}

function forgetLeftoverSession() {
    try { localStorage.removeItem(USER_KEY); } catch (_) {}
    try { localStorage.removeItem(TOKEN_KEY); } catch (_) {}
    try { sessionStorage.removeItem('omnitrackr_session_user'); } catch (_) {}
    // Still a member: the homepage offers "Log in" before "Create account".
    try { localStorage.setItem(KNOWN_MEMBER_KEY, '1'); } catch (_) { /* optional */ }
}

// A member whose session ended lands here from "My library" or a bookmark: open the
// log-in card and say why, unless the link asked for the sign-up form.
function openSignedOutLogin(urlParams) {
    if (window.location.hash === '#signup' || urlParams.has('start')) {
        openPublicAuthCard(urlParams);
        return;
    }
    showLoginForm();
    setAuthContext('You were signed out on this browser. Log in to get back to your library.');
}

// The homepage's sign-in card when nothing else (a link from an email, Google, a waiting
// sign-up) decides what it shows.
function openPublicAuthCard(urlParams) {
    if (window.location.hash === '#signup') {
        showRegisterForm();
        return;
    }
    if (urlParams.getAll('start').length === 1 && START_INTENTS.includes(urlParams.get('start'))
        && getDemoStartIntent() && !getDiscoverAuthReturn()) {
        showRegisterForm();
        return;
    }
    // Newcomers who scroll to the bottom find the sign-up form, not a log-in box.
    // Counted as "opened" only once they start filling it in.
    // "Log in" links from other pages arrive as /#landing-auth (without a return path).
    if (window.location.hash === '#landing-auth' && !urlParams.has('next')) return;
    if (!knownMember()) showRegisterForm(false, { report: false });
}

function openSignedInPage() {
    if (!isAuthenticated()) {
        if (canRecoverCookieSession()) {
            return recoverCookieSession().then(recovered => {
                if (!recovered) { if (!isAuthenticated()) showAuthModal(); return; }
                showMainUI();
                updateUserDisplay();
                // Main-library requests await the same recovery in authenticatedFetch.
                // These optional startup readers initially skipped a missing stored user.
                for (const name of ['loadCustomTabs', 'openDashboardTargetFromLocation', 'bootstrapReturnDeck']) {
                    try { Promise.resolve(window[name]?.()).catch(() => {}); } catch (_) { /* optional */ }
                }
            });
        }
        showAuthModal();
    } else {
        showMainUI();
        updateUserDisplay();
    }
}

// The dashboard's corner notices when they are loaded, a plain alert otherwise.
function authNotice(message, tone) {
    if (typeof showNotice === 'function') showNotice(message, tone);
    else alert(message);
}

async function handleEmailChangeVerification(token) {
    // If user is logged in, show success message and reload account info
    if (isAuthenticated()) {
        try {
            const response = await authenticatedFetch(`${AUTH_API_BASE}/auth/verify-email?token=${encodeURIComponent(token)}`);
            const data = await response.json();
            
            if (response.ok) {
                authNotice(data.message || 'Your email address is updated.', 'success');
                // Reload account info if modal is open
                if (typeof loadAccountInfo === 'function') {
                    await loadAccountInfo();
                }
                // Update user display
                updateUserDisplay();
            } else {
                authNotice(typeof data.detail === 'string' ? data.detail : 'That email change link did not work. Request a new one from Account settings.');
            }
        } catch (error) {
            authNotice('Could not confirm your new email address. Please try again.');
        }
        
        // Clean URL
        window.history.replaceState({}, document.title, window.location.pathname);
    } else {
        // Not logged in here: the link still has to be confirmed with the server.
        showAuthModal();
        revealAuthCard();
        showLoginForm();
        try {
            const response = await fetch(`${AUTH_API_BASE}/auth/verify-email?token=${encodeURIComponent(token)}`, { credentials: 'same-origin' });
            const data = await response.json().catch(() => ({}));
            if (response.ok) {
                displayAuthSuccess('Your email address is changed. Log in with the new one.');
            } else {
                displayAuthError(typeof data.detail === 'string' ? data.detail : 'Email change verification failed');
            }
        } catch (error) {
            displayAuthError('Failed to verify email change. Please try again.');
        }
        window.history.replaceState({}, document.title, window.location.pathname);
    }
}

async function handleEmailVerification(token) {
    showAuthModal();
    revealAuthCard();
    if (!showAuthStatus('Confirming your email', 'This takes a second.')) {
        document.getElementById('authTitle').textContent = 'Confirming your email';
        hideAuthForms();
    }
    
    try {
        const response = await fetch(`${AUTH_API_BASE}/auth/verify-email?token=${encodeURIComponent(token)}`, { credentials: 'same-origin' });
        const data = await response.json();
        
        if (response.ok) {
            window.history.replaceState({}, document.title, window.location.pathname);
            clearSignupWaiting();
            if (data.signed_in && data.user) {
                // Same browser that signed up: the server already set the session cookie.
                saveAuthData(null, data.user);
                if (!showAuthStatus('Your email is confirmed', 'Opening your library…')) displayAuthSuccess('Email verified. Opening your library…');
                window.location.assign(consumeDiscoverAuthReturn());
                return;
            }
            if (isAuthenticated() && document.getElementById('mainContainer')) {
                // Already signed in here (e.g. the link was opened again): stay in the library.
                hideAuthModal();
                showMainUI();
                updateUserDisplay();
                return;
            }
            showLoginForm();
            displayAuthSuccess('Email verified! Log in to open your library.');
            const loginField = document.getElementById('loginUsername');
            if (loginField && data.login_hint) loginField.value = data.login_hint;
            const passwordField = document.getElementById('loginPassword');
            if (passwordField) passwordField.focus();
        } else {
            const message = typeof data.detail === 'string' ? data.detail : "That link didn't work. Ask for a new one below.";
            window.history.replaceState({}, document.title, window.location.pathname);
            // Straight to the way out: the reason, and a button for a fresh link.
            showLoginForm();
            displayAuthError(message);
            const resend = document.getElementById('resendVerificationContainer');
            if (resend) resend.style.display = 'block';
            // The log-in form is empty here, so ask for the address straight away.
            const emailBox = document.getElementById('resendVerificationEmailField');
            if (emailBox) emailBox.hidden = false;
        }
    } catch (error) {
        window.history.replaceState({}, document.title, window.location.pathname);
        showLoginForm();
        displayAuthError("We couldn't confirm your email just now. Check your connection, then open the link again.");
    }
}

// Initialize authentication when DOM is ready
if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initAuth);
} else {
    initAuth();
}

// "Start tracking" links elsewhere point at /#signup (and log-in buttons at /#login); follow them on the homepage too.
if (typeof window.addEventListener === 'function') window.addEventListener('hashchange', () => {
    if (document.documentElement.dataset.publicShell !== 'true' || !document.getElementById('registerForm')) return;
    if (window.location.hash === '#signup') showRegisterForm();
    else if (window.location.hash === '#login') showLoginForm();
});

// Other tabs can replace or clear a session. Re-read their stored identity instead
// of retaining this tab's fallback user after a cross-tab sign-in or logout.
if (typeof window.addEventListener === 'function') window.addEventListener('storage', event => {
    if (event.key !== null && event.key !== USER_KEY && event.key !== TOKEN_KEY) return;
    if (event.key === USER_KEY && event.newValue) inboxPanelConfirmed();
    delete getUser.current;
    getUser.storageBlocked = false;
    recoverCookieSession.generation = (recoverCookieSession.generation || 0) + 1;
    try { sessionStorage.removeItem('omnitrackr_session_user'); } catch (_) {}
    if (sessionChangedInAnotherTab(event)) location.reload();
});

// Logging out in one tab left every other open library tab showing the library (and
// taking edits that then failed) until something in it asked the server, and logging
// in as someone else left them showing the first account's library over the second
// account's session (Nov 28 2026). Only an open library page reloads: the server then
// sends the homepage, or the library of whoever is signed in now.
function sessionChangedInAnotherTab(event) {
    if (document.documentElement?.dataset?.publicShell === 'true') return false;
    const main = document.getElementById('mainContainer');
    if (!main || main.style.display === 'none') return false;
    if (event.key === null) return true;
    if (event.key !== USER_KEY || !event.oldValue) return false;
    if (event.newValue === null) return true;
    const id = value => { try { return JSON.parse(value)?.id ?? null; } catch (_) { return null; } };
    return id(event.oldValue) !== id(event.newValue);
}
