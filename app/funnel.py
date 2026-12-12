"""Anonymous sign-up funnel counters for the owner's Site stats page.

Each event adds 1 to a daily counter in ``site_traffic_daily`` (kind "funnel"),
through the same in-memory buffer as page views. Nothing identifies a person:
no user id, email, username, IP address or cookie is stored with an event.

Server-side events are recorded where they happen (registration, verification,
login). A few browser-only moments (the sign-up form opening, a guest saving a
title) come in through POST /api/funnel, which accepts only the names below.
"Homepage seen by a person" comes from the page's own visit report (see
site_traffic.record_person), once per person per day.

Each moment fires exactly one event in one place. Steps that can happen two ways
(an account made with the email form or with Google) are added up in summary(),
so the funnel never counts the same person twice for one step.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from . import app_browsers, search_journey
from .head_requests import is_head
from .site_traffic import BOT_PATTERN, RECORDER

# Ordered as the Site stats page shows them: (step, label). "signup_sent" and
# "account_confirmed" add two events together (see summary()); the rest are events.
STEPS = (
    ("landing_seen", "Homepage seen by a person"),
    ("signup_form_opened", "Started signing up"),
    ("signup_sent", "Sign-up sent"),
    ("signup_created", "Account created"),
    ("account_confirmed", "Account confirmed"),
    ("first_login", "First log-in"),
)
# The homepage's own path: search, save, then sign up with the saved titles.
HOMEPAGE = (
    ("landing_seen", "Homepage seen by a person"),
    ("title_search_used", "Searched for a title"),
    ("guest_pick_added", "Saved a title"),
    ("guest_list_signup", "Started signing up with titles saved"),
    ("guest_list_imported", "Saved titles moved into a new library"),
)
# Every homepage load the server sent, bots and scanners included (kept for comparison).
RAW = (
    ("landing_viewed", "Homepage loads, all requests"),
)
DERIVED_STEPS = {"signup_sent", "account_confirmed"}
# A first log-in only counts for accounts made recently; older members who never
# logged in since log-ins were counted would otherwise show up as new.
FIRST_LOGIN_MAX_AGE = timedelta(days=30)
REJECTIONS = (
    ("signup_rejected_email_taken", "Email already registered"),
    ("signup_rejected_email_pending", "Email already signed up but never confirmed (offered a new code)"),
    ("signup_rejected_username_taken", "Username taken"),
    ("signup_rejected_username_invalid", "Username not allowed"),
    ("signup_rejected_email_invalid", "Email address not accepted"),
    ("signup_rejected_password", "Password too weak"),
    ("signup_rejected_invalid", "Caught by form checks before sending"),
    ("signup_email_failed", "Verification email failed to send"),
    ("login_blocked_unverified", "Log-in before verifying"),
    ("verification_resent", "Verification email resent"),
    ("verification_link_expired", "Expired or invalid verification link"),
)
GUEST = (
    ("hero_signup_clicked", "Sign-up button at the top of the homepage pressed"),
    ("home_cta_clicked", "Homepage: a sign-up button between sections pressed"),
    ("home_tour_opened", "Homepage: a visitor switched screens in the Look inside tour"),
    ("home_import_clicked", "Homepage: Sign up and import pressed"),
    ("home_binge_demo_used", "Homepage: binge calculator demo changed"),
    ("home_tool_opened", "Homepage: a free tool, switching guide, Pick swap or Watch together opened"),
    ("home_picks_filtered", "Homepage: a format chip over the Start your library picks used"),
    ("home_shelf_suggestion_added", "Homepage: a title added from Members also track in the Your library panel"),
    ("home_shelf_signup", "Homepage: a sign-up button in the Your library panel pressed"),
    ("home_hero_pick", "Homepage: a cover in the row under the headline tapped"),
    ("title_signup_clicked", "Title page: sign-up button in the Free account band pressed"),
    ("guide_signup_clicked", "Guide page: Start a free library pressed in the Keep a list note beside the guide"),
    ("title_trailer_played", "Title page: trailer played"),
    ("title_search_used", "Guest searched for a title on the homepage"),
    ("guest_pick_added", "Guest saved a title"),
    ("pick_used", "Pick for me suggestion asked for"),
    ("pick_saved", "Pick for me suggestion saved to a list or library"),
    ("liked_saved", "If you liked guide: a pick saved to a list or library"),
    ("order_saved", "In order guide: entries saved to a list or library"),
    ("binge_planned", "Binge calculator: a plan changed by a visitor"),
    ("binge_saved", "Binge calculator guide: a series saved to a list or library"),
    ("seasonal_saved", "Seasonal hubs (Halloween, Holiday): a pick saved to a list or library"),
    ("gift_list_started", "Gift guide: a member started a gift list"),
    ("gift_list_link_opened", "Gift guide: a gift list link opened by a visitor without an account"),
    ("gift_claimed", "Gift guide: someone marked a gift on a list as theirs to buy"),
    ("gift_buy_clicked", "Gift guide: an Amazon link opened from the guide or a gift list"),
    ("gift_list_signup_clicked", "Gift guide: sign-up button pressed"),
    ("advent_door_opened", "Advent calendar: a member opened a door"),
    ("advent_guest_opened", "Advent calendar: a visitor without an account opened a door"),
    ("advent_saved", "Advent calendar: a door's pick added to a library"),
    ("advent_reminder_on", "Advent calendar: a member asked for the morning reminder"),
    ("advent_shared", "Advent calendar: a door shared"),
    ("advent_door_link_opened", "Advent calendar: a shared door opened by a visitor without an account"),
    ("advent_signup_clicked", "Advent calendar: sign-up button pressed"),
    ("bingo_started", "December bingo: a member started their card"),
    ("bingo_shared", "December bingo: a member made a share link for their card"),
    ("bingo_link_opened", "December bingo: a shared card opened by a visitor without an account"),
    ("bingo_invite_made", "December bingo: a member asked for an invite link"),
    ("bingo_invite_opened", "December bingo: an invite opened by a visitor without an account"),
    ("bingo_signup_clicked", "December bingo: sign-up button pressed"),
    ("essentials_ticked", "Essential 100: a visitor ticked a title they have finished"),
    ("essentials_signup_clicked", "Essential 100: Keep my count pressed by a visitor"),
    ("essentials_saved", "Essential 100: a member added a title from a list"),
    ("essentials_shared", "Essential 100: a count shared"),
    ("essentials_count_opened", "Essential 100: a shared count opened by a visitor without an account"),
    ("essentials_imported", "Essential 100: titles ticked before sign-up moved into a new library"),
    ("guest_list_signup", "Guest with saved titles opened sign-up"),
    ("guest_sheet_opened", "Keep your list sheet opened on a guide or title page"),
    ("guest_sheet_google", "Keep your list sheet: Continue with Google pressed"),
    ("guest_sheet_email", "Keep your list sheet: Sign up with email pressed"),
    ("guest_sheet_login", "Keep your list sheet: Log in pressed"),
    ("signup_sheet_opened", "Phones: Start tracking sheet opened on a guide or other public page"),
    ("signup_sheet_google", "Phones: Start tracking sheet, Continue with Google pressed"),
    ("signup_sheet_email", "Phones: Start tracking sheet, Sign up with email pressed"),
    ("signup_sheet_login", "Phones: Start tracking sheet, Log in pressed"),
    ("guest_return_clicked", "New library: Back to the page the list was saved from pressed"),
    ("guest_list_imported", "Saved titles moved into a new library"),
    ("share_clicked", "Share button used on a public page"),
    ("recap_kofi_clicked", "Ko-fi link opened from Year in Review"),
    ("recap_story_played", "Year in Review story opened"),
    ("recap_story_shared", "Year in Review story image saved or shared"),
    ("recap_opened", "Year in Review opened by a member"),
    ("recap_link_created", "Year in Review: share link created"),
    ("recap_link_opened", "Year in Review: shared link opened by a visitor without an account"),
    ("year_so_far_card_opened", "Year so far (November): opened from the dashboard card"),
    ("year_so_far_email_opened", "Year so far (November): opened from the weekly email"),
    ("year_so_far_push_opened", "Year so far (November): opened from the notification"),
    ("pledge_made", "New Year challenge: a member made a pledge"),
    ("pledge_link_created", "New Year challenge: pledge card link created"),
    ("pledge_link_opened", "New Year challenge: shared pledge opened by a visitor without an account"),
    ("pledge_signup_clicked", "New Year challenge: sign-up pressed with numbers filled in"),
    ("ballot_started", "Awards ballot: a member made their first pick for a show"),
    ("ballot_link_created", "Awards ballot: share link created"),
    ("ballot_link_opened", "Awards ballot: shared ballot opened by a visitor without an account"),
    ("ballot_signup_clicked", "Awards ballot: sign-up pressed with picks made"),
    ("ballot_title_added", "Awards ballot: a nominee or past winner added to a library"),
    ("supporters_kofi_clicked", "Ko-fi link opened from the supporters page"),
    ("calendar_subscribe_clicked", "Release calendar subscribe button used"),
    ("tier_list_started", "Tier list: a title ranked"),
    ("tier_list_exported", "Tier list: image saved or shared"),
    ("tier_list_template_started", "Tier list: a starting set opened"),
    ("tier_list_link_created", "Tier list: share link made"),
    ("tier_list_link_opened", "Tier list: a shared link opened by a visitor without an account"),
    ("tier_list_remix_started", "Tier list: someone started ranking a shared list's titles themselves"),
    ("tier_list_signup_clicked", "Tier list: sign-up pressed from the maker or a shared list"),
    ("tier_list_link_claimed", "Tier list: links made before sign-up moved into a new account"),
    ("rank_link_created", "Rankings: a member made a share link for a top ten"),
    ("rank_link_shared", "Rankings: a top ten link copied, shared or saved as an image"),
    ("rank_link_opened", "Rankings: a shared top ten opened by a visitor without an account"),
    ("rank_take_started", "Rankings: someone started ranking a shared top ten themselves"),
    ("rank_take_finished", "Rankings: someone finished ranking a shared top ten and saw how much they agree"),
    ("rank_result_shared", "Rankings: an agreement result shared"),
    ("rank_signup_clicked", "Rankings: sign-up pressed on a shared top ten"),
    ("rank_take_saved", "Rankings: a ranking made on a shared top ten moved into a library"),
    ("svc_link_created", "On your services: a member made a share link for their list"),
    ("svc_link_shared", "On your services: a list link copied, shared or saved as an image"),
    ("svc_link_opened", "On your services: a shared list opened by a visitor without an account"),
    ("svc_services_ticked", "On your services: someone ticked their own services on a shared list"),
    ("svc_title_saved", "On your services: a title saved from a shared list"),
    ("svc_signup_clicked", "On your services: sign-up pressed on a shared list"),
    ("daily_played", "Daily puzzle: a game started"),
    ("daily_solved", "Daily puzzle: solved"),
    ("daily_shared", "Daily puzzle: result shared"),
    ("taste_match_viewed", "Taste Match opened with a friend"),
    ("taste_match_saved", "Taste Match: a friend's favorite saved to the library"),
    ("compare_link_opened", "Compare tastes: a member's link opened by a visitor without an account"),
    ("compare_finished", "Compare tastes: someone rated the deck and saw their score"),
    ("compare_signup_clicked", "Compare tastes: sign-up button pressed after a result"),
    ("compare_imported", "Compare tastes: answers saved before sign-up moved into a new library"),
    ("compare_shared", "Compare tastes: a result or link shared"),
    ("invite_test_sent", "Taste test invite: a member sent one"),
    ("invite_test_opened", "Taste test invite: opened by a visitor without an account"),
    ("invite_test_finished", "Taste test invite: a visitor rated the deck and saw their score"),
    ("invite_test_signup_clicked", "Taste test invite: sign-up pressed after a result"),
    ("finish_recommend_opened", "Finish screen: Recommend it pressed"),
    ("shared_list_created", "Shared list created"),
    ("shared_list_link_opened", "Shared list link opened by a visitor without an account"),
    ("shared_list_joined", "Someone joined a shared list through its link"),
    ("club_pick_started", "Watch club: a club pick started on a shared list"),
    ("club_post", "Watch club: a post in a club pick's discussion"),
    ("discussion_started", "Discussions: a member started a discussion on a title"),
    ("discussion_started_from_opener", "Discussions: a discussion started from one of the suggested openers"),
    ("discussion_replied", "Discussions: a reply posted"),
    ("discussion_hub_viewed", "Discussions: the /discussions page opened"),
    ("discussion_review_reply_clicked", "Discussions: Reply pressed under a member review"),
    ("finish_talk_clicked", "Finish screen: Talk about it pressed"),
    ("tonight_poll_created", "Group poll: a poll made"),
    ("tonight_poll_link_opened", "Group poll: link opened by a visitor without an account"),
    ("tonight_poll_guest_voted", "Group poll: a visitor without an account voted"),
    ("tonight_poll_voted", "Group poll: a member voted"),
    ("tonight_poll_signup_clicked", "Group poll: sign-up button pressed"),
    ("tonight_poll_draft_started", "Group poll: a visitor without an account started a shortlist"),
    ("tonight_poll_draft_signup", "Group poll: a visitor pressed Get the link and went to sign up"),
    ("tonight_poll_draft_sent", "Group poll: a shortlist built before sign-up became a poll"),
    ("tonight_poll_shared", "Group poll: a share button used"),
    ("tonight_poll_next_round", "Group poll: another round started from a closed poll"),
    ("tonight_poll_winner_kept", "Group poll: a member added the winner to their library or Next Up"),
    ("tonight_poll_winner_saved", "Group poll: a visitor saved the winner to their list"),
    ("tonight_poll_where_clicked", "Group poll: a where-to-watch link opened from a result"),
    ("friend_rec_sent", "Recommend to a friend: a title sent to friends"),
    ("friend_rec_link_opened", "Recommend to a friend: link opened by a visitor without an account"),
    ("friend_rec_claimed", "Recommend to a friend: link saved into someone's inbox"),
    ("friend_rec_added", "Recommend to a friend: a recommendation added to a library"),
    ("quiz_started", "Taste quiz started"),
    ("quiz_finished", "Taste quiz finished"),
    ("quiz_imported", "Taste quiz answers saved before sign-up moved into a new library"),
    ("quiz_saved", "Taste quiz: a suggested pick saved to a list or library"),
    ("collection_link_created", "Lists: a member turned on a share link"),
    ("together_created", "Watch together: a plan started"),
    ("together_shared", "Watch together: an invite link copied or shared"),
    ("together_link_opened", "Watch together: an invite link opened by a visitor without an account"),
    ("together_signup_clicked", "Watch together: sign-up pressed on an invite or the guide"),
    ("together_joined", "Watch together: someone joined a plan"),
    ("together_moved", "Watch together: someone moved forward"),
    ("together_note", "Watch together: a note left"),
    ("together_week_done", "Watch together: someone got through a week's stretch"),
    ("together_finished", "Watch together: someone reached the end"),
    ("together_email_sent", "Watch together: weekly reminder email sent"),
    ("together_back_from_email", "Watch together: a plan opened from the reminder email"),
    ("swap_created", "Pick swap: a swap started"),
    ("swap_shared", "Pick swap: an invite link copied or shared"),
    ("swap_link_opened", "Pick swap: an invite link opened by a visitor without an account"),
    ("swap_signup_clicked", "Pick swap: sign-up pressed on an invite or the guide"),
    ("swap_joined", "Pick swap: someone joined a swap"),
    ("swap_drawn", "Pick swap: names drawn"),
    ("swap_picked", "Pick swap: a pick wrapped"),
    ("swap_revealed", "Pick swap: unwrap day reached"),
    ("swap_unwrapped", "Pick swap: someone opened the pick they got"),
    ("swap_gift_added", "Pick swap: a pick someone got saved to their library"),
    ("swap_email_sent", "Pick swap: email sent (draw, reminder or unwrap day)"),
    ("swap_back_from_email", "Pick swap: a swap opened from one of its emails"),
    ("break_created", "Break planner: a plan made"),
    ("break_day_opened", "Break planner: plan opened on a day of the break (once a day per plan)"),
    ("break_ticked", "Break planner: something on a plan ticked off"),
    ("break_finished", "Break planner: a title finished from a plan"),
    ("break_rated", "Break planner: a title scored from a plan"),
    ("break_added", "Break planner: a title put on a plan by hand"),
    ("break_swapped", "Break planner: a title swapped for something else"),
    ("break_reshuffled", "Break planner: another mix tried"),
    ("break_calendar", "Break planner: plan added to a calendar"),
    ("break_shared", "Break planner: a share link made"),
    ("break_link_opened", "Break planner: a shared plan opened by a visitor without an account"),
    ("break_signup_clicked", "Break planner: sign-up pressed on the guide or a shared plan"),
    ("break_demo_used", "Break planner: the sample plan on the guide changed"),
    ("break_home_offer_clicked", "Break planner: \"Plan it\" pressed on the home card"),
    ("break_email_sent", "Break planner: email sent (the morning it starts, the day after it ends)"),
    ("break_back_from_email", "Break planner: plan opened from one of its emails"),
    ("break_from_link_started", "Break planner: a member opened the planner from someone's shared plan"),
    ("break_from_link_created", "Break planner: a plan made from someone's shared plan"),
    ("break_link_shared", "Break planner: a share link copied or sent by its owner"),
    ("break_story_saved", "Break planner: a shared plan's story picture saved or shared"),
    ("break_title_saved", "Break planner: a title saved from someone's shared plan"),
    ("break_same_days_clicked", "Break planner: a member pressed \"Plan the same days\" on someone's shared plan"),
    ("yearbook_started", "Yearbook: a member made theirs"),
    ("yearbook_shared", "Yearbook: a link copied or shared by its owner"),
    ("yearbook_story_saved", "Yearbook: the story picture saved or shared by its owner"),
    ("yearbook_link_opened", "Yearbook: a link opened by a visitor without an account"),
    ("yearbook_signed", "Yearbook: a member signed someone's yearbook"),
    ("yearbook_signed_guest", "Yearbook: someone without an account signed a yearbook"),
    ("yearbook_let_in", "Yearbook: an owner let a waiting note in"),
    ("yearbook_signup_clicked", "Yearbook: sign-up pressed on a yearbook or the guide"),
    ("yearbook_email_sent", "Yearbook: email sent (new notes or signing closed)"),
    ("yearbook_back_from_email", "Yearbook: the yearbook page opened from one of its emails"),
    ("capsule_sealed", "Time capsule: a member sealed one"),
    ("capsule_shared", "Time capsule: a link copied or shared by its owner"),
    ("capsule_story_saved", "Time capsule: the story picture saved or shared by its owner"),
    ("capsule_link_opened", "Time capsule: a link opened by a visitor without an account"),
    ("capsule_note_tucked", "Time capsule: a member tucked a note into someone's capsule"),
    ("capsule_note_tucked_guest", "Time capsule: someone without an account tucked a note in"),
    ("capsule_signup_clicked", "Time capsule: sign-up pressed on the guide or a shared capsule"),
    ("capsule_opened", "Time capsule: an owner read theirs on or after opening day"),
    ("capsule_email_sent", "Time capsule: opening-day email sent"),
    ("capsule_back_from_email", "Time capsule: an opened capsule read from its email"),
    ("know_me_made", "Taste quiz: a member made one"),
    ("know_me_new_set", "Taste quiz: a member asked for a new set of questions"),
    ("know_me_shared", "Taste quiz: a link copied or shared by its owner"),
    ("know_me_link_opened", "Taste quiz: a link opened by a visitor without an account"),
    ("know_me_started", "Taste quiz: someone started playing a shared quiz"),
    ("know_me_played", "Taste quiz: a member put a score on someone's board"),
    ("know_me_played_guest", "Taste quiz: someone without an account put a score on a board"),
    ("know_me_sample_started", "Taste quiz: Maya's sample quiz started on the guide"),
    ("know_me_sample_finished", "Taste quiz: Maya's sample quiz finished on the guide"),
    ("know_me_signup_clicked", "Taste quiz: sign-up pressed on the guide or a shared quiz"),
    ("top_nine_started", "Top nine: a first square filled in the maker"),
    ("top_nine_made", "Top nine: pictures and a link made"),
    ("top_nine_saved", "Top nine: a picture saved or shared by its maker"),
    ("top_nine_shared", "Top nine: a link copied or shared"),
    ("top_nine_link_opened", "Top nine: a link opened by a visitor without an account"),
    ("top_nine_answered", "Top nine: someone said how many of the nine they've seen too"),
    ("top_nine_start_clicked", "Top nine: Make my top nine pressed on someone's grid"),
    ("top_nine_remixed", "Top nine: a grid made after opening someone else's"),
    ("top_nine_signup_clicked", "Top nine: sign-up pressed in the maker or on a shared grid"),
    ("top_nine_claimed", "Top nine: grids made before sign-up moved into a new account"),
    ("top_nine_kept", "Top nine: the nine put into a member's library"),
    ("our_year_started", "Our year: someone ticked questions on the board maker"),
    ("our_year_made", "Our year: a group board started"),
    ("our_year_shared", "Our year: a board link copied or shared"),
    ("our_year_link_opened", "Our year: a board opened by a visitor without an account"),
    ("our_year_answered", "Our year: a member answered a board"),
    ("our_year_answered_guest", "Our year: someone without an account answered a board"),
    ("our_year_peeked", "Our year: the board opened before answering"),
    ("our_year_saved", "Our year: the board picture saved"),
    ("our_year_signup_clicked", "Our year: Keep my picks pressed after answering"),
    ("our_year_claimed", "Our year: boards or answers moved into a new account"),
    ("our_year_kept", "Our year: a member put their picks into their library"),
    ("weekly_question_answered", "Weekly question: a member answered this week's question"),
    ("weekly_question_came_back", "Weekly question: an answer from a member who answered an earlier week too"),
    ("weekly_question_changed", "Weekly question: a member changed their answer"),
    ("weekly_question_liked", "Weekly question: a member liked someone's answer"),
    ("shelf_reset_started", "Shelf reset: a member started sorting their loose ends"),
    ("shelf_reset_finished", "Shelf reset: a member pressed Done"),
    ("shelf_reset_picked", "Shelf reset: a finished reset with at least one pick for the month"),
    ("shelf_reset_pick_finished", "Shelf reset: a pick ticked off from the summary"),
    ("predictions_started", "Call it: someone made a first call on the hub"),
    ("predictions_made", "Call it: a league started with the maker's calls"),
    ("predictions_shared", "Call it: a league link copied or shared"),
    ("predictions_link_opened", "Call it: a league opened by a visitor without an account"),
    ("predictions_joined", "Call it: a member joined a league with their calls"),
    ("predictions_joined_guest", "Call it: someone without an account joined a league"),
    ("predictions_peeked", "Call it: a league's calls opened before making any"),
    ("predictions_saved", "Call it: someone saved their calls as a picture"),
    ("predictions_signup_clicked", "Call it: Keep my calls pressed after joining"),
    ("predictions_claimed", "Call it: leagues or calls moved into a new account"),
    ("predictions_kept", "Call it: a member put their calls in their library"),
    ("bracket_started", "Bracket: a first title added in the maker"),
    ("bracket_made", "Bracket: a bracket made and its link handed out"),
    ("bracket_remixed", "Bracket: a bracket made from someone else's titles"),
    ("bracket_shared", "Bracket: a link copied or shared"),
    ("bracket_saved", "Bracket: the picture saved"),
    ("bracket_link_opened", "Bracket: a link opened by a visitor without an account"),
    ("bracket_voted", "Bracket: a member's first vote in someone's bracket"),
    ("bracket_voted_guest", "Bracket: a first vote from someone without an account"),
    ("bracket_house_voted", "Bracket: a first vote in one of the site's own brackets"),
    ("bracket_round_closed", "Bracket: a maker closed a round"),
    ("bracket_finished", "Bracket: a maker closed the final"),
    ("bracket_remix_clicked", "Bracket: Start from these pressed on a bracket"),
    ("bracket_signup_clicked", "Bracket: sign-up pressed on a bracket"),
    ("bracket_claimed", "Bracket: brackets made before sign-up moved into a new account"),
    ("hot_takes_started", "Hot takes: someone started writing a set"),
    ("hot_takes_made", "Hot takes: a set and its link made"),
    ("hot_takes_shared", "Hot takes: a link copied or shared by its maker"),
    ("hot_takes_saved", "Hot takes: the story picture saved or shared by its maker"),
    ("hot_takes_link_opened", "Hot takes: a link opened by a visitor without an account"),
    ("hot_takes_voted", "Hot takes: a member's first vote on someone's set"),
    ("hot_takes_voted_guest", "Hot takes: a first vote from someone without an account"),
    ("hot_takes_house_voted", "Hot takes: a first vote on the editors' set"),
    ("hot_takes_finished", "Hot takes: someone answered every take in a set"),
    ("hot_takes_remix_clicked", "Hot takes: Write your own pressed after voting"),
    ("hot_takes_remixed", "Hot takes: a set written after voting on someone else's"),
    ("hot_takes_signup_clicked", "Hot takes: sign-up pressed on the maker or a shared set"),
    ("hot_takes_claimed", "Hot takes: sets made before sign-up moved into a new account"),
    ("recommend_link_made", "Recommend me: a member made their recommend-me link"),
    ("recommend_link_shared", "Recommend me: a member copied or shared their link"),
    ("recommend_link_opened", "Recommend me: a link opened by a visitor without an account"),
    ("recommend_sent_guest", "Recommend me: a pick sent through someone's link"),
    ("recommend_signup_clicked", "Recommend me: sign-up pressed after sending a pick"),
    ("recommend_profile_clicked", "Recommend me: the button on a public profile pressed"),
    ("recommend_home_make", "Recommend me: Make my link pressed on the home card"),
    ("collection_link_opened", "Lists: a share link opened by a visitor without an account"),
    ("collection_title_saved", "Lists: a title added to a library from someone's list"),
    ("collection_signup_clicked", "Lists: sign-up pressed from someone's list"),
    ("profile_link_opened", "Public profile opened by a visitor without an account"),
    ("profile_signup_clicked", "Public profile: sign-up button pressed"),
)
# The start page new members land on after their first log-in (app/start_flow.py).
# Each counts a member once: the first time it happens.
START = (
    ("start_opened", "Opened the start page"),
    ("start_first_saved", "Saved a title there"),
    ("start_reached_five", "Reached five titles"),
    ("start_next_step", "Went on to a first-week step"),
)
START_PATHS = (
    ("start_quick_add", "Tapped posters on the wall"),
    ("start_search", "Used search"),
    ("start_import", "Opened the importer"),
    ("start_quiz", "Opened the taste quiz"),
    ("start_skipped", "Skipped to the library"),
)
GOOGLE = (
    ("google_signin_started", "Google button pressed (clicks in a browser)"),
    ("google_account_created", "New accounts made with Google"),
    ("google_account_linked", "Existing accounts linked to Google"),
    ("google_signin", "Log-ins with Google"),
    ("google_signin_failed", "Google sign-in that didn't finish"),
)
# The email form step by step, once per visit each. "Started signing up" mixes the email
# form with Google buttons, and in the Nov 16 2026 report none of the 15 starts sent the
# email form, with no rejections either: these show whether people chose email at all.
EMAIL_FORM = (
    ("signup_email_opened", "Email form opened"),
    ("signup_email_typed", "Typed an email address"),
    ("signup_email_password", "Typed a password"),
    ("signup_email_pressed", "Pressed Create free account"),
)
# After the email form: how new accounts confirm their address (Nov 18 2026). The email
# now carries a 6-digit code that can be typed on the card, so the tab that signed up
# (and the titles a guest saved there) opens the library; before, only the link did,
# and on phones the mail app opens links in its own browser, which then asked to log in.
EMAIL_CONFIRM = (
    ("email_confirmed_code", "Confirmed by typing the code"),
    ("email_confirmed_link", "Confirmed with the link, signed straight in"),
    ("email_link_other_browser", "Confirmed with the link in another browser, asked to log in"),
    ("signup_code_wrong", "Wrong or expired code typed"),
    ("signup_inbox_opened", "Open Gmail (or another mail service) pressed"),
)
# Where the email form turned people back before anything reached the server, by box,
# and Create presses whose request never got an answer (Nov 23 2026). "Caught by form
# checks" in REJECTIONS is the total; these say which box, so a confusing rule shows.
EMAIL_SNAGS = (
    ("signup_check_email", "Email box: the address didn't look right"),
    ("signup_check_password", "Password box: fewer than 8 characters"),
    ("signup_check_username", "Username box: the name wasn't allowed"),
    ("signup_request_failed", "Create pressed, but no answer came back (connection or server error)"),
)
# The code email itself: how long the mail server took. Create waits at most 8 seconds
# (routers/auth.py SIGNUP_EMAIL_WAIT_SECONDS) and then shows the code step while it finishes.
EMAIL_DELIVERY = (
    ("signup_email_quick", "Sent in under 3 seconds"),
    ("signup_email_wait", "Sent in 3 to 8 seconds"),
    ("signup_email_slow", "Took longer than 8 seconds (the code step showed while it finished)"),
    ("signup_email_failed", "Failed to send"),
)
# Coming back to a sign-up that waits for its code (Nov 23 2026). Leaving the code step
# to read the email, a phone often reloads the tab, and the homepage then looked as if
# nothing had happened. Now the card opens on the code box again.
EMAIL_RETURN = (
    ("signup_waiting_resumed", "Came back before confirming: the code box opened again"),
    ("signup_waiting_confirmed", "Came back after confirming in another browser: asked to log in"),
    ("signup_restart_clicked", "Wrong address? Start again pressed"),
)
# Browsers inside other apps (Nov 26 2026). Google refuses to sign anyone in inside Instagram,
# Facebook, TikTok and the like, so Continue with Google there now opens /continue, which
# explains and hands the sign-up (and any saved titles) to Safari or Chrome. See app/app_browsers.py.
APP_BROWSER = (
    ("inapp_google_caught", "Continue with Google pressed inside an app's browser (shown how to finish in Safari or Chrome)"),
    ("inapp_chrome_opened", "Open in Chrome pressed (Android)"),
    ("inapp_link_copied", "Copy link pressed"),
    ("inapp_email_chosen", "Sign up with email pressed inside the app instead"),
    ("inapp_google_anyway", "Tried Google inside the app anyway"),
    ("carry_arrived", "Opened the sign-up link in Safari or Chrome"),
    ("carry_titles_moved", "Saved titles came along to Safari or Chrome"),
    ("continue_google", "Continue with Google pressed after switching browsers"),
    ("continue_email", "Sign up with email pressed after switching browsers"),
)
# The main steps again, counted only for phones (Nov 26 2026). Every event is also counted
# under kind "funnel_phone" when it comes from a phone, so any step can be split later.
PHONE_STEPS = (
    ("landing_seen", "Homepage seen by a person"),
    ("guest_pick_added", "Saved a title before signing up"),
    ("signup_form_opened", "Started signing up"),
    ("google_signin_started", "Pressed Continue with Google"),
    ("signup_sent", "Sign-up sent"),
    ("signup_created", "Account created"),
    ("first_login", "First log-in"),
)
PHONE_KIND = "funnel_phone"
SERVER_EVENTS = {name for name, _ in STEPS + HOMEPAGE + RAW + REJECTIONS + GUEST + GOOGLE + START + START_PATHS + EMAIL_FORM + EMAIL_CONFIRM
                 + EMAIL_SNAGS + EMAIL_DELIVERY + EMAIL_RETURN + APP_BROWSER} - DERIVED_STEPS | {"signup_submitted", "email_verified"}
# Events a browser may report; everything else is recorded on the server only.
CLIENT_EVENTS = {name for name, _ in EMAIL_FORM + EMAIL_SNAGS + EMAIL_RETURN + APP_BROWSER} - {"inapp_google_caught", "inapp_google_anyway"} | {"signup_inbox_opened", "signup_form_opened", "hero_signup_clicked", "signup_rejected_invalid", "guest_pick_added", "guest_list_signup", "share_clicked",
                 "recap_kofi_clicked", "supporters_kofi_clicked", "title_search_used", "pick_used", "pick_saved", "liked_saved",
                 "order_saved", "binge_planned", "binge_saved", "seasonal_saved", "gift_buy_clicked", "gift_list_signup_clicked",
                 "calendar_subscribe_clicked", "tier_list_started", "tier_list_exported",
                 "tier_list_template_started", "tier_list_remix_started", "tier_list_signup_clicked",
                 "daily_shared", "recap_story_played", "recap_story_shared", "quiz_started", "quiz_saved",
                 "profile_signup_clicked", "tonight_poll_signup_clicked", "compare_signup_clicked", "compare_shared",
                 "invite_test_signup_clicked", "finish_recommend_opened", "finish_talk_clicked",
                 "discussion_review_reply_clicked",
                 "tonight_poll_draft_started", "tonight_poll_draft_signup", "tonight_poll_draft_sent", "tonight_poll_shared",
                 "tonight_poll_winner_saved", "tonight_poll_where_clicked",
                 "collection_signup_clicked", "pledge_signup_clicked", "ballot_signup_clicked",
                 "advent_guest_opened", "advent_shared", "advent_signup_clicked",
                 "home_cta_clicked", "home_tour_opened", "home_import_clicked", "home_binge_demo_used", "home_tool_opened",
                 "home_picks_filtered", "home_shelf_suggestion_added", "home_shelf_signup", "home_hero_pick",
                 "title_signup_clicked", "title_trailer_played", "guide_signup_clicked",
                 "guest_sheet_opened", "guest_sheet_google", "guest_sheet_email", "guest_sheet_login", "guest_return_clicked",
                 "signup_sheet_opened", "signup_sheet_google", "signup_sheet_email", "signup_sheet_login",
                 "essentials_ticked", "essentials_signup_clicked", "essentials_shared",
                 "rank_link_shared", "rank_take_started", "rank_take_finished", "rank_result_shared", "rank_signup_clicked",
                 "svc_link_shared", "svc_services_ticked", "svc_title_saved", "svc_signup_clicked",
                 "together_shared", "together_signup_clicked", "swap_shared", "swap_signup_clicked",
                 "break_signup_clicked", "break_home_offer_clicked", "break_link_shared", "break_story_saved",
                 "break_title_saved", "break_same_days_clicked", "yearbook_shared", "yearbook_story_saved", "yearbook_signup_clicked",
                 "capsule_shared", "capsule_story_saved", "capsule_signup_clicked",
                 "top_nine_started", "top_nine_saved", "top_nine_shared", "top_nine_start_clicked",
                 "top_nine_signup_clicked", "bingo_signup_clicked", "know_me_shared", "know_me_started",
                 "know_me_sample_started", "know_me_sample_finished", "know_me_signup_clicked",
                 "our_year_started", "our_year_shared", "our_year_peeked", "our_year_saved", "our_year_signup_clicked",
                 "predictions_started", "predictions_shared", "predictions_peeked", "predictions_saved",
                 "predictions_signup_clicked", "bracket_started", "bracket_shared", "bracket_saved",
                 "bracket_remix_clicked", "bracket_signup_clicked",
                 "recommend_link_shared", "recommend_signup_clicked", "recommend_profile_clicked",
                 "recommend_home_make", "hot_takes_started", "hot_takes_shared", "hot_takes_saved",
                 "hot_takes_finished", "hot_takes_remix_clicked", "hot_takes_signup_clicked"}


def record(event: str, request=None) -> bool:
    """Count one funnel event; never raises (analytics must not break sign-up)."""
    try:
        if event not in SERVER_EVENTS or not RECORDER.enabled:
            return False
        if request is not None and BOT_PATTERN.search(request.headers.get("user-agent", "") or "x"):
            return False
        if request is not None and is_head(request):
            return False  # A HEAD for a page is a link check, not a visit.
        day = datetime.now(timezone.utc).date()
        journey = search_journey.step_key(event, request)
        phone = request is not None and app_browsers.is_phone(request.headers.get("user-agent", ""))
        with RECORDER._lock:
            RECORDER._pending[(day, "funnel", event)] += 1
            if phone:
                RECORDER._pending[(day, PHONE_KIND, event)] += 1
            if journey:
                RECORDER._pending[(day, search_journey.KIND, journey)] += 1
            RECORDER._events += 1
        if RECORDER.flush_due():
            try:
                loop = asyncio.get_running_loop()
                loop.create_task(asyncio.to_thread(RECORDER.flush))
            except RuntimeError:
                pass  # No event loop (sync code path); the next page view flushes.
        return True
    except Exception:
        return False


def record_first_login(user, request=None) -> bool:
    """Count a member's first log-in, if their account is new (see FIRST_LOGIN_MAX_AGE)."""
    if user.login_count:
        return False
    created = getattr(user, "created_at", None)
    if created is not None:
        if created.tzinfo is not None:
            created = created.astimezone(timezone.utc).replace(tzinfo=None)
        if datetime.now(timezone.utc).replace(tzinfo=None) - created > FIRST_LOGIN_MAX_AGE:
            return False
    return record("first_login", request)


def _plural(count: int, one: str, many: str) -> str:
    return f"{count:,} {one if count == 1 else many}"


def phone_summary(counts: dict[str, int], phone_counts: dict[str, int]) -> list[dict]:
    """The main sign-up steps for every device and for phones alone, for the Site stats table."""
    def value(source: dict, name: str) -> int:
        if name == "signup_sent":
            return int(source.get("signup_submitted", 0)) + int(source.get("google_account_created", 0))
        return int(source.get(name, 0))

    return [{"event": name, "label": label, "count": value(counts, name), "phones": value(phone_counts, name)}
            for name, label in PHONE_STEPS]


def summary(counts: dict[str, int], phone_counts: dict[str, int] | None = None) -> dict:
    """Shape raw {event: count} (and the same for phones only) for the Site stats page."""
    count = lambda name: int(counts.get(name, 0))  # noqa: E731
    google = count("google_account_created")
    email_created = max(count("signup_created") - google, 0)
    values = {name: count(name) for name, _ in STEPS if name not in DERIVED_STEPS}
    values["signup_sent"] = count("signup_submitted") + google
    values["account_confirmed"] = count("email_verified") + google
    details = {
        "landing_seen": f"{count('landing_viewed'):,} homepage loads in all requests, bots included",
        "signup_form_opened": "Email form opened or Google button pressed, once per visit",
        "signup_sent": f"{_plural(count('signup_submitted'), 'email form', 'email forms')}, {google:,} with Google",
        "signup_created": f"{email_created:,} by email, {google:,} with Google",
        "account_confirmed": f"{_plural(count('email_verified'), 'email link', 'email links')} opened, {google:,} confirmed by Google",
        "first_login": "Accounts made in the last 30 days",
    }
    return {
        "steps": [{"event": name, "label": label, "count": values[name], "detail": details.get(name, "")}
                  for name, label in STEPS],
        "homepage": [{"event": name, "label": label, "count": count(name)} for name, label in HOMEPAGE],
        "raw": [{"event": name, "label": label, "count": count(name)} for name, label in RAW],
        "issues": [{"event": name, "label": label, "count": int(counts.get(name, 0))} for name, label in REJECTIONS],
        "guest": [{"event": name, "label": label, "count": int(counts.get(name, 0))} for name, label in GUEST],
        "google": [{"event": name, "label": label, "count": int(counts.get(name, 0))} for name, label in GOOGLE],
        "email_form": [{"event": name, "label": label, "count": count(name)} for name, label in EMAIL_FORM]
                      + [{"event": "signup_submitted", "label": "Reached our server", "count": count("signup_submitted")}],
        "email_confirm": [{"event": "signup_created_email", "label": "Accounts made with the email form", "count": email_created}]
                         + [{"event": name, "label": label, "count": count(name)} for name, label in EMAIL_CONFIRM],
        "email_snags": [{"event": name, "label": label, "count": count(name)} for name, label in EMAIL_SNAGS],
        "email_delivery": [{"event": name, "label": label, "count": count(name)} for name, label in EMAIL_DELIVERY],
        "email_return": [{"event": name, "label": label, "count": count(name)} for name, label in EMAIL_RETURN],
        "start": [{"event": name, "label": label, "count": count(name)} for name, label in START],
        "start_paths": [{"event": name, "label": label, "count": count(name)} for name, label in START_PATHS],
        "app_browser": [{"event": name, "label": label, "count": count(name)} for name, label in APP_BROWSER],
        "phones": phone_summary(counts, phone_counts or {}),
    }
