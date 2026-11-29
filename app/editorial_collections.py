"""Starter public collections written by the OmniTrackr editors.

The site owner publishes them once from the Site stats page. They live in a
dedicated editors account (never a member's library), are ordinary public
collections, and can be edited, unpublished or deleted like any other.
Publishing is idempotent: a collection whose name already exists is skipped,
though its wording is brought up to date when it still reads exactly as an
earlier release published it (see refresh_copy).
"""
from __future__ import annotations

import asyncio
import secrets
from datetime import date, datetime
from typing import Optional

from sqlalchemy.orm import Session

from . import auth, models

EDITOR_USERNAME = "omnitrackr_editors"
EDITOR_EMAIL = "editors@omnitrackr.xyz"

# (category, title, year, creator, note). Creator is the director, author or artist.
COLLECTIONS = [
    {
        "name": "Mind-Bending Sci-Fi Worth a Second Watch",
        "description": (
            "Science fiction films that get better the second time. On a first viewing you are busy keeping up; on "
            "the second you start to see how much was set up in the opening scenes. Some are big studio spectacles "
            "and one, Primer, was made for the price of a used car. All of them expect you to do some of the "
            "thinking.\n\n"
            "Two directors turn up twice. Christopher Nolan's films are puzzles you could map out on paper, while "
            "Denis Villeneuve and Alex Garland care more about mood and about what the puzzle does to the people "
            "inside it. Arrival is the gentlest place to start if you're unsure. Primer is the hardest, and at 77 "
            "minutes a rewatch the same night is realistic. Everything Everywhere All at Once is the odd one out: "
            "louder and sillier than the rest, with a story about a mother and her daughter under the multiverse.\n\n"
            "Start anywhere, and leave a free evening afterwards for the argument about the ending."
        ),
        "items": [
            ("movies", "Interstellar", 2014, "Christopher Nolan",
             "The docking scene alone is worth it, but the father-daughter story is what stays with you. On a second watch, notice how much of the ending is already there in Murph's bedroom in the first twenty minutes."),
            ("movies", "Arrival", 2016, "Denis Villeneuve",
             "A first-contact film about language and grief. The ending changes how you see everything before it, including the very first scene. It's adapted from Ted Chiang's short story \"Story of Your Life\", which is worth reading afterwards."),
            ("movies", "Inception", 2010, "Christopher Nolan",
             "A heist movie with dream logic. Watch the rules being explained in the first hour; they all come back. Hans Zimmer built the score from a slowed-down version of the Édith Piaf song the characters use to signal a kick."),
            ("movies", "Ex Machina", 2014, "Alex Garland",
             "Three people, one house, and a slowly growing doubt about who is testing whom. It was Alex Garland's first film as director. The second time through, watch Ava's choices knowing where they lead."),
            ("movies", "Blade Runner 2049", 2017, "Denis Villeneuve",
             "Slow, enormous and gorgeous. Works even if you haven't seen the original, though it means more if you have. It runs over two and a half hours, so give it a proper evening. Roger Deakins won his first Oscar for the cinematography, and the orange haze of the Las Vegas scenes shows why."),
            ("movies", "Primer", 2004, "Shane Carruth",
             "Made on a tiny budget and famously dense. Keep a notepad handy, and don't feel bad about pausing. Two engineers build a box in a garage and slowly lose track of how many versions of themselves are walking around. People have drawn timeline diagrams of it; look one up only after your second watch."),
            ("movies", "Annihilation", 2018, "Alex Garland",
             "Gorgeous and deeply unsettling. See the final act with the sound turned up. It's based on the first of Jeff VanderMeer's Southern Reach novels, though the film changes most of the plot and keeps the mood."),
            ("movies", "Everything Everywhere All at Once", 2022, "Daniel Kwan and Daniel Scheinert",
             "Absurd and loud, and more tender than you expect. Under all the chaos, it is a film about a family. It won seven Oscars, Best Picture among them. If the first half hour feels like too much, keep going: it settles once the rules are clear."),
        ],
    },
    {
        "name": "Anime Gateways: Where to Start",
        "description": (
            "For anyone who has meant to try anime and never knew where to begin. Every pick on this list is either "
            "complete or has a first season that ends well, and all of them are easy to find with English subtitles "
            "or a dub. Between them they cover action, comedy, slow-burn fantasy and a lot of style, plus one Studio "
            "Ghibli film you can finish in an evening.\n\n"
            "The sizes vary a lot. Spirited Away is a single two-hour film. Cowboy Bebop is 26 episodes, mostly "
            "standalone, so you can stop anywhere. Fullmetal Alchemist: Brotherhood runs 64 episodes and tells one "
            "story from start to finish. Attack on Titan is the long commitment, four seasons and close to ninety "
            "episodes, and it changes a great deal along the way. Frieren and Jujutsu Kaisen are still going, but "
            "their first seasons end at natural stopping points.\n\n"
            "Pick the one whose note sounds most like you and give it three episodes before you decide."
        ),
        "items": [
            ("anime", "Fullmetal Alchemist: Brotherhood", 2009, None,
             "The safest first pick there is: a complete story with a real ending and no filler. Two brothers try to undo a mistake with alchemy and spend the series paying for it. Start with Brotherhood rather than the 2003 series, which leaves the manga partway through and ends differently."),
            ("anime", "Cowboy Bebop", 1998, None,
             "Jazz, bounty hunters and space noir. Mostly standalone episodes, so it's easy to dip into. Yoko Kanno's soundtrack does half the storytelling. The 2021 live-action version was cancelled after one season; the 1998 original is the one to watch."),
            ("anime", "Frieren: Beyond Journey's End", 2023, None,
             "A fantasy that begins after the heroes have already won. Gentle and funny, and it gets to you when you least expect it. Frieren is an elf who outlives her friends, and the series follows her working out, decades late, what those years with them meant. The first season's 28 episodes end at a good stopping point."),
            ("anime", "Mob Psycho 100", 2016, None,
             "Wild animation wrapped around a very kind story about a boy who would like to be ordinary. It comes from ONE, who also created One-Punch Man, and his loose drawing style turns into some of the most inventive animation around. Three seasons, and the story is finished."),
            ("anime", "Jujutsu Kaisen", 2020, None,
             "Modern action at its sharpest, with fights that are choreographed like dance numbers. Watch the Jujutsu Kaisen 0 film between the first and second seasons. It's a prequel, and it introduces a character who matters later."),
            ("anime", "Attack on Titan", 2013, None,
             "Starts as survival horror and keeps changing shape. Commit to it; it gets bigger every season. The first season is about walls and giants, and by the last it's a war story about who gets called the enemy. Stay away from spoilers, because the reveals carry a lot of it."),
            ("anime", "Spirited Away", 2001, None,
             "A single feature film, so it makes an easy one-evening introduction to Studio Ghibli. Hayao Miyazaki's story of a girl working in a bathhouse for spirits won the Oscar for Best Animated Feature. Both the subtitled and the English dubbed versions are good."),
        ],
    },
    {
        "name": "Prestige TV You Can Actually Finish",
        "description": (
            "Great television is easy to start and hard to finish, so this list sticks to series with a clear shape: "
            "limited runs, short seasons, or shows that ended when they meant to. Chernobyl is five episodes. Fleabag "
            "is twelve half-hours. True Detective's first season is a complete story on its own. Most of these can be "
            "finished over a few weekends. Breaking Bad and Dark will take a month of evenings, and both are worth "
            "it.\n\n"
            "Roughly how long each takes: Chernobyl is about five and a half hours, Band of Brothers ten episodes of "
            "about an hour, Fleabag around five hours in all, and True Detective's first season eight episodes. "
            "Severance and The Bear are still being made, but each season ends somewhere you can leave it. Breaking "
            "Bad is 62 episodes and Dark is 26, and both were planned to end where they do.\n\n"
            "For a single weekend, start with Chernobyl or Fleabag. Breaking Bad is the long one, and it doesn't "
            "waste the length."
        ),
        "items": [
            ("tv-shows", "Chernobyl", 2019, None,
             "Five episodes, and among the tensest television ever made. The third episode is hard to forget. It follows the 1986 disaster from the night of the explosion to the trial. Some events and people are combined for drama, and the official companion podcast goes through which."),
            ("tv-shows", "Band of Brothers", 2001, None,
             "Ten episodes that follow one company through the Second World War, made with obvious care for the men it portrays. Each episode opens with interviews with the real veterans, who aren't named until the very end. The ninth episode, \"Why We Fight\", is the hardest to watch."),
            ("tv-shows", "Fleabag", 2016, None,
             "Two short seasons, twelve half-hours, and a fourth wall that becomes part of the story. Phoebe Waller-Bridge wrote it from her own one-woman stage show. The second season, with Andrew Scott as the priest, is the better one, but it lands harder after the first."),
            ("tv-shows", "True Detective", 2014, None,
             "The first season stands entirely on its own. Two detectives, one case, seventeen years apart. Matthew McConaughey and Woody Harrelson carry it, and the six-minute single take at the end of episode four is worth watching twice. Later seasons have new casts and new stories, so you can stop after this one."),
            ("tv-shows", "Breaking Bad", 2008, None,
             "The long one on this list, but it was plotted with rare discipline right to its final scene. A chemistry teacher starts cooking meth and becomes someone else over five seasons. Better Call Saul and the film El Camino carry on the story if you want more."),
            ("tv-shows", "Dark", 2017, None,
             "A German time-travel mystery planned from start to finish across three seasons. Keep track of the family trees. The small town of Winden has four families and several time periods, and the show trusts you to keep up. Watch it in German with subtitles if you can."),
            ("tv-shows", "Severance", 2022, None,
             "An office satire that turns into a mystery box. Short seasons, and every episode ends with a hook. Workers at Lumon have their memories split between work and home, and neither half knows the other. Ben Stiller directed most of the first season, and the sets are worth looking at closely."),
            ("tv-shows", "The Bear", 2022, None,
             "Half-hour episodes that feel like working a double shift in a restaurant kitchen. Stressful, and very good. A fine-dining chef comes home to Chicago to run his late brother's sandwich shop. The second season's \"Fishes\" is an hour-long family Christmas dinner that is hard to sit through, on purpose."),
        ],
    },
    {
        "name": "Cozy Games for Slow Evenings",
        "description": (
            "Games to reach for after a long day. The pressure is low, the music is gentle, and the loops feel good "
            "in twenty-minute sessions or three-hour ones. Nothing here punishes you for walking away. Several work "
            "well with someone watching from the other end of the sofa, and A Short Hike can be finished in a single "
            "evening. Most run happily on modest hardware and handhelds, too.\n\n"
            "Lengths vary more than you'd guess. A Short Hike and Unpacking take two to four hours each. Night in the "
            "Woods is around ten. Spiritfarer is closer to thirty, and Stardew Valley and Animal Crossing don't "
            "really end: you visit them for a season and come back later. Dorfromantik is played in runs, so a "
            "session lasts as long as your tiles do.\n\n"
            "Pick Stardew Valley if you want to play with friends, since the farm can be shared in co-op. Everything "
            "here is on PC and Nintendo Switch except Animal Crossing, which is only on Switch."
        ),
        "items": [
            ("video-games", "Stardew Valley", 2016, None,
             "The farming game that started a genre revival. Plant, fish, befriend the town, repeat happily. Eric Barone made it on his own over about four years, and it still gets free updates. The first spring is the slowest part; by summer it clicks."),
            ("video-games", "A Short Hike", 2019, None,
             "A small island, a mountain to climb, and about two hours of wandering. It fits neatly into one evening. You play a bird who needs phone signal at the summit, and the detours are most of the fun: fishing, races, and a beach game played with sticks."),
            ("video-games", "Unpacking", 2021, None,
             "You unpack boxes across a life's worth of homes, and somehow tell a whole story without a word. Where things end up says a lot about the person, and the game notices when an old diploma has no place on the wall of a new partner's flat. It takes about three hours."),
            ("video-games", "Spiritfarer", 2020, None,
             "A management game about ferrying spirits to the afterlife. Sad and warm by turns, and beautifully drawn. Each passenger has a story and a last request, and the goodbyes are the reason to play. A second player can join as Daffodil, the cat."),
            ("video-games", "Animal Crossing: New Horizons", 2020, None,
             "An island that runs on real time. It works best in short daily visits; long binges wear it out. The calendar matters too: in December northern islands get snow, and Toy Day falls on the 24th."),
            ("video-games", "Dorfromantik", 2022, None,
             "Place hexagon tiles, grow a peaceful countryside, and try to beat your last score. Very hard to get stressed playing it. Matching edges earns you more tiles, so a run keeps going as long as you plan ahead. There's a creative mode with no tile limit if you only want to build."),
            ("video-games", "Night in the Woods", 2017, None,
             "A small-town story about coming home and not fitting anymore, with great writing and music. Mae drops out of college and spends an autumn in a town that is running down. Some scenes deal with depression, and the game handles them with care and a lot of jokes."),
        ],
    },
    {
        "name": "Read It, Then Watch It",
        "description": (
            "Four books and the films or series made from them, paired so you can do both and argue about which was "
            "better. Villeneuve's Dune covers only about the first half of the novel. The Coens' No Country for Old "
            "Men follows the book remarkably closely. Normal People got twelve half-hour episodes to work with. Read "
            "first if you can, since most of these books hold surprises the adaptations give away in their opening "
            "minutes.\n\n"
            "The books are the bigger ask. Dune runs past 600 pages in most editions, while No Country for Old Men "
            "and The Martian are quick reads you could finish in a weekend. Normal People is somewhere in between. On "
            "screen, Dune takes about two and a half hours and its Part Two finishes the novel; The Martian and No "
            "Country are single films, and Normal People is a short series.\n\n"
            "If you only have time for one pair, The Martian is the easiest win. The book is funny, the film keeps "
            "the jokes, and neither needs the other to make sense."
        ),
        "items": [
            ("books", "Dune", 1965, "Frank Herbert",
             "Dense, and worth the effort. Keep a finger in the appendices and glossary. The opening chapters throw a lot of names and politics at you, and it gets much easier once Paul's family reaches Arrakis."),
            ("movies", "Dune", 2021, "Denis Villeneuve",
             "Covers roughly the first half of the novel, and the scale of the desert finally matches the book. Watch Part Two straight after, since this film stops mid-story. See it on the biggest screen you can."),
            ("books", "The Martian", 2011, "Andy Weir",
             "Science problems as page-turners, told with a very funny narrator. Andy Weir first posted it a chapter at a time on his website, and readers wrote in to check his maths. Most of it is Mark Watney's log entries."),
            ("movies", "The Martian", 2015, "Ridley Scott",
             "A faithful, crowd-pleasing adaptation that keeps the book's humor intact. The script drops a few of the later disasters to fit the running time. Matt Damon turns the log entries into video diaries, and they work."),
            ("books", "No Country for Old Men", 2005, "Cormac McCarthy",
             "Spare, fast and violent, with long passages from the sheriff that give it its heart. McCarthy uses no quotation marks, which takes a chapter to get used to. It's a short book."),
            ("movies", "No Country for Old Men", 2007, "Joel Coen and Ethan Coen",
             "Remarkably close to the book, with almost no music and nerves on edge the entire time. Javier Bardem won an Oscar for playing Anton Chigurh, and the film won Best Picture. The ending follows the book closely and still catches people out."),
            ("books", "Normal People", 2018, "Sally Rooney",
             "Two people from the same small town, told in short, precise chapters across several years. Each chapter jumps forward a few weeks or months, and Rooney leaves out quotation marks too. It's well under 300 pages."),
            ("tv-shows", "Normal People", 2020, None,
             "Twelve half-hour episodes that capture the book's intimacy better than most adaptations manage. Paul Mescal and Daisy Edgar-Jones play Connell and Marianne from school to the end of university. Sally Rooney co-wrote the early episodes."),
        ],
    },
    {
        "name": "Albums for Late-Night Focus",
        "description": (
            "Records to put on while you read, write or think late at night, which also hold up when you stop and "
            "listen properly. The list starts with ambient records by Brian Eno and Aphex Twin that have no vocals at "
            "all, and ends with Frank Ocean and Sufjan Stevens, warmer and more personal, for when the work is done. "
            "Play them front to back. Each one was made to be heard as a whole album.\n\n"
            "Most of them are under an hour, about one long stretch of work. Music for Airports is four long pieces "
            "with no beat, so it suits reading. Selected Ambient Works 85-92 and Mezzanine have rhythm under them and "
            "suit writing or coding. Promises is one piece of about 46 minutes and works best when you let it run "
            "without skipping. Kid A and In Rainbows sit in the middle of the list because they can go either way: "
            "background the first time, something to listen to properly by the third.\n\n"
            "Through speakers, keep the volume low for the first half of the list. Mezzanine's bass carries through "
            "walls."
        ),
        "items": [
            ("music", "Ambient 1: Music for Airports", 1978, "Brian Eno",
             "The record that named ambient music. Designed to be ignored or listened to closely, and it works both ways. Eno built it from tape loops of different lengths, so the parts keep drifting into new combinations."),
            ("music", "Selected Ambient Works 85-92", 1992, "Aphex Twin",
             "Warm, hazy electronic pieces that sound like a club you half remember the next morning. Richard D. James recorded most of it as a teenager in Cornwall, some of it onto cassette, and the hiss is part of the sound. Start with \"Xtal\" and \"Ageispolis\"."),
            ("music", "Promises", 2021, "Floating Points, Pharoah Sanders & The London Symphony Orchestra",
             "One piece in nine movements, built from a single repeating phrase that slowly blooms. It was Pharoah Sanders's last album; he died the following year. The orchestra comes in late, so wait for it."),
            ("music", "Mezzanine", 1998, "Massive Attack",
             "Dark, heavy and hypnotic trip-hop, best heard on good headphones. \"Teardrop\", sung by Elizabeth Fraser of the Cocteau Twins, is the one most people know. The bass lines are the point."),
            ("music", "Kid A", 2000, "Radiohead",
             "The band's sharp turn toward electronics. Cold on the surface and surprisingly emotional underneath. It came out in 2000 without a single to promote it, which was unusual at the time. \"How to Disappear Completely\" is the track to wait for."),
            ("music", "In Rainbows", 2007, "Radiohead",
             "Radiohead at their warmest. A good one for when the focus session turns into winding down. It was first released as a download where you chose your own price. \"Nude\" and \"Reckoner\" are the late-night tracks."),
            ("music", "Blonde", 2016, "Frank Ocean",
             "Sparse, drifting and personal. Play it in a silent room, in order, and never on shuffle. It came out four years after Channel Orange, and several tracks barely have drums. \"Self Control\" and \"White Ferrari\" are where it gets quietest."),
            ("music", "Carrie & Lowell", 2015, "Sufjan Stevens",
             "Hushed and heartbreaking, mostly just voice and guitar. Save it for the very end of the night. Sufjan Stevens wrote it after his mother, Carrie, died, and named it for her and his stepfather, Lowell. It's under 45 minutes."),
        ],
    },
]

# Wording that earlier releases published. Copy refreshes replace text that still matches one of these
# exactly, so a collection already live picks up rewritten copy while anything edited by hand stays as it is.
# Nov 29 2026: each introduction gained two paragraphs and each note a sentence or two, because these
# six pages had less writing of their own than anything else in search.
RETIRED_DESCRIPTIONS = {
    "Mind-Bending Sci-Fi Worth a Second Watch": [
        (
            "These are the science fiction films that reward a rewatch, because the first viewing is spent keeping up "
            "and the second is spent noticing how carefully everything was set up. Some are big studio spectacles, "
            "others were made for the price of a used car, but each one trusts you to think alongside it. Start "
            "anywhere, and leave a free evening afterwards for the conversation it will start."
        ),
        (
            "Science fiction films that get better the second time. On a first viewing you are busy keeping up; on "
            "the second you start to see how much was set up in the opening scenes. Some are big studio spectacles "
            "and one, Primer, was made for the price of a used car. All of them expect you to do some of the "
            "thinking. Start anywhere, and leave a free evening afterwards for the argument about the ending."
        ),
    ],
    "Anime Gateways: Where to Start": [
        (
            "If you have been meaning to try anime but never knew where to begin, start here. Every pick on this list "
            "is complete or has a satisfying first season, is easy to find with English subtitles or a dub, and shows "
            "a different side of what the medium does well: action, comedy, slow-burn fantasy and pure style. Pick "
            "the one whose note sounds most like you and give it three episodes before you decide."
        ),
        (
            "For anyone who has meant to try anime and never knew where to begin. Every pick on this list is either "
            "complete or has a first season that ends well, and all of them are easy to find with English subtitles "
            "or a dub. Between them they cover action, comedy, slow-burn fantasy and a lot of style, plus one Studio "
            "Ghibli film you can finish in an evening. Pick the one whose note sounds most like you and give it three "
            "episodes before you decide."
        ),
    ],
    "Prestige TV You Can Actually Finish": [
        (
            "Great television is easy to start and hard to finish, so this list sticks to series with a clear shape: "
            "limited runs, short seasons, or shows that ended exactly when they meant to. Each one respects your "
            "time, and none of them will leave you waiting years for a cliffhanger to resolve. Most can be finished "
            "over a few weekends; a couple will take a month of evenings and are worth every one of them."
        ),
        (
            "Great television is easy to start and hard to finish, so this list sticks to series with a clear shape: "
            "limited runs, short seasons, or shows that ended when they meant to. Chernobyl is five episodes. Fleabag "
            "is twelve half-hours. True Detective's first season is a complete story on its own. Most of these can be "
            "finished over a few weekends. Breaking Bad and Dark will take a month of evenings, and both are worth "
            "it."
        ),
    ],
    "Cozy Games for Slow Evenings": [
        (
            "Not every game needs to test your reflexes. These are the ones to reach for after a long day: low "
            "pressure, gentle music, and loops that feel good in twenty-minute sessions or three-hour ones. Nothing "
            "here punishes you for walking away, and several are just as good played on a sofa next to someone "
            "watching. Most run happily on modest hardware and handhelds, too."
        ),
        (
            "Games to reach for after a long day. The pressure is low, the music is gentle, and the loops feel good "
            "in twenty-minute sessions or three-hour ones. Nothing here punishes you for walking away. Several work "
            "well with someone watching from the other end of the sofa, and A Short Hike can be finished in a single "
            "evening. Most run happily on modest hardware and handhelds, too."
        ),
    ],
    "Read It, Then Watch It": [
        (
            "Books that became memorable films or series, paired so you can do both and argue about which was better. "
            "Each pair shows something different about adaptation: what a screen can add, what only a page can do, "
            "and what gets lost or found in between. Read first if you can, since most of these books hold surprises "
            "the adaptations give away in their opening minutes."
        ),
        (
            "Four books and the films or series made from them, paired so you can do both and argue about which was "
            "better. Villeneuve's Dune covers only about the first half of the novel. The Coens' No Country for Old "
            "Men follows the book remarkably closely. Normal People got twelve half-hour episodes to work with. Read "
            "first if you can, since most of these books hold surprises the adaptations give away in their opening "
            "minutes."
        ),
    ],
    "Albums for Late-Night Focus": [
        (
            "Records that work as a backdrop for reading, writing or thinking late at night, but also reward close "
            "listening when you give them your full attention. The list moves from ambient pieces with no vocals at "
            "all to warmer, more personal albums for when the work is done. Play them front to back; every one of "
            "these was made as a whole album rather than a collection of singles."
        ),
        (
            "Records to put on while you read, write or think late at night, which also hold up when you stop and "
            "listen properly. The list starts with ambient records by Brian Eno and Aphex Twin that have no vocals at "
            "all, and ends with Frank Ocean and Sufjan Stevens, warmer and more personal, for when the work is done. "
            "Play them front to back. Each one was made to be heard as a whole album."
        ),
    ],
}
# (collection name, category, title) -> earlier curator notes.
RETIRED_NOTES = {
    ("Mind-Bending Sci-Fi Worth a Second Watch", "movies", "Arrival"): [
        "A first-contact film about language and grief. The ending reframes everything that came before it.",
        "A first-contact film about language and grief. The ending changes how you see everything before it.",
    ],
    ("Mind-Bending Sci-Fi Worth a Second Watch", "movies", "Ex Machina"): [
        "Three people, one house, and a quiet question about who is testing whom.",
        "Three people, one house, and a slowly growing doubt about who is testing whom.",
    ],
    ("Mind-Bending Sci-Fi Worth a Second Watch", "movies", "Blade Runner 2049"): [
        "Slow, enormous and gorgeous. Works even if you haven't seen the original, though it's richer if you have.",
        "Slow, enormous and gorgeous. Works even if you haven't seen the original, though it means more if you have.",
    ],
    ("Mind-Bending Sci-Fi Worth a Second Watch", "movies", "Annihilation"): [
        "Beautiful and unsettling in equal measure; the final act is best seen with the sound up.",
        "Gorgeous and deeply unsettling. See the final act with the sound turned up.",
    ],
    ("Mind-Bending Sci-Fi Worth a Second Watch", "movies", "Everything Everywhere All at Once"): [
        "Absurd, loud and unexpectedly tender. It is, underneath everything, a film about a family.",
        "Absurd and loud, and more tender than you expect. Under all the chaos, it is a film about a family.",
    ],
    ("Anime Gateways: Where to Start", "anime", "Frieren: Beyond Journey's End"): [
        "A fantasy that begins after the heroes have already won. Gentle, funny and quietly moving.",
        "A fantasy that begins after the heroes have already won. Gentle and funny, and it gets to you when you least expect it.",
    ],
    ("Anime Gateways: Where to Start", "anime", "Mob Psycho 100"): [
        "Wild animation wrapped around a very kind story about a boy who would rather be ordinary.",
        "Wild animation wrapped around a very kind story about a boy who would like to be ordinary.",
    ],
    ("Anime Gateways: Where to Start", "anime", "Spirited Away"): [
        "A feature film, not a series, and a perfect one-evening introduction to Studio Ghibli.",
        "A single feature film, so it makes an easy one-evening introduction to Studio Ghibli.",
    ],
    ("Prestige TV You Can Actually Finish", "tv-shows", "Band of Brothers"): [
        "Ten episodes following one company through the Second World War, told with enormous care.",
        "Ten episodes that follow one company through the Second World War, made with obvious care for the men it portrays.",
    ],
    ("Prestige TV You Can Actually Finish", "tv-shows", "Breaking Bad"): [
        "The long one on this list, but it builds with rare discipline right to its final scene.",
        "The long one on this list, but it was plotted with rare discipline right to its final scene.",
    ],
    ("Prestige TV You Can Actually Finish", "tv-shows", "The Bear"): [
        "Half-hour episodes that feel like a double shift in a restaurant kitchen, in the best possible way.",
        "Half-hour episodes that feel like working a double shift in a restaurant kitchen. Stressful, and very good.",
    ],
    ("Cozy Games for Slow Evenings", "video-games", "A Short Hike"): [
        "A small island, a mountain to climb, and about two hours of pure charm. A perfect single-evening game.",
        "A small island, a mountain to climb, and about two hours of wandering. It fits neatly into one evening.",
    ],
    ("Cozy Games for Slow Evenings", "video-games", "Spiritfarer"): [
        "A management game about ferrying spirits to the afterlife. Warm, sad and beautifully drawn.",
        "A management game about ferrying spirits to the afterlife. Sad and warm by turns, and beautifully drawn.",
    ],
    ("Cozy Games for Slow Evenings", "video-games", "Animal Crossing: New Horizons"): [
        "An island that runs on real time. Best in short daily visits rather than long binges.",
        "An island that runs on real time. It works best in short daily visits; long binges wear it out.",
    ],
    ("Cozy Games for Slow Evenings", "video-games", "Dorfromantik"): [
        "Place hexagon tiles, grow a peaceful countryside, and try to beat your last score. Endlessly calming.",
        "Place hexagon tiles, grow a peaceful countryside, and try to beat your last score. Very hard to get stressed playing it.",
    ],
    ("Read It, Then Watch It", "books", "Dune"): [
        "Dense but rewarding. The appendices and glossary are worth keeping a finger in.",
        "Dense, and worth the effort. Keep a finger in the appendices and glossary.",
    ],
    ("Albums for Late-Night Focus", "music", "Selected Ambient Works 85-92"): [
        "Warm, hazy electronic pieces that sound like a memory of a club rather than the club itself.",
        "Warm, hazy electronic pieces that sound like a club you half remember the next morning.",
    ],
    ("Albums for Late-Night Focus", "music", "Blonde"): [
        "Sparse, drifting and personal; it rewards a quiet room more than any playlist shuffle.",
        "Sparse, drifting and personal. Play it in a silent room, in order, and never on shuffle.",
    ],
    ("Mind-Bending Sci-Fi Worth a Second Watch", "movies", "Interstellar"): [
        "The docking scene alone is worth it, but the father-daughter story is what stays with you.",
    ],
    ("Mind-Bending Sci-Fi Worth a Second Watch", "movies", "Inception"): [
        "A heist movie with dream logic. Watch the rules being explained in the first hour; they all come back.",
    ],
    ("Mind-Bending Sci-Fi Worth a Second Watch", "movies", "Primer"): [
        "Made on a tiny budget and famously dense. Keep a notepad handy, and don't feel bad about pausing.",
    ],
    ("Anime Gateways: Where to Start", "anime", "Fullmetal Alchemist: Brotherhood"): [
        "The safest first pick there is: a complete story with a real ending and no filler.",
    ],
    ("Anime Gateways: Where to Start", "anime", "Cowboy Bebop"): [
        "Jazz, bounty hunters and space noir. Mostly standalone episodes, so it's easy to dip into.",
    ],
    ("Anime Gateways: Where to Start", "anime", "Jujutsu Kaisen"): [
        "Modern action at its sharpest, with fights that are choreographed like dance numbers.",
    ],
    ("Anime Gateways: Where to Start", "anime", "Attack on Titan"): [
        "Starts as survival horror and keeps changing shape. Commit to it; it gets bigger every season.",
    ],
    ("Prestige TV You Can Actually Finish", "tv-shows", "Chernobyl"): [
        "Five episodes, and among the tensest television ever made. The third episode is hard to forget.",
    ],
    ("Prestige TV You Can Actually Finish", "tv-shows", "Fleabag"): [
        "Two short seasons, twelve half-hours, and a fourth wall that becomes part of the story.",
    ],
    ("Prestige TV You Can Actually Finish", "tv-shows", "True Detective"): [
        "The first season stands entirely on its own. Two detectives, one case, seventeen years apart.",
    ],
    ("Prestige TV You Can Actually Finish", "tv-shows", "Dark"): [
        "A German time-travel mystery planned from start to finish across three seasons. Keep track of the family trees.",
    ],
    ("Prestige TV You Can Actually Finish", "tv-shows", "Severance"): [
        "An office satire that turns into a mystery box. Short seasons, and every episode ends with a hook.",
    ],
    ("Cozy Games for Slow Evenings", "video-games", "Stardew Valley"): [
        "The farming game that started a genre revival. Plant, fish, befriend the town, repeat happily.",
    ],
    ("Cozy Games for Slow Evenings", "video-games", "Unpacking"): [
        "You unpack boxes across a life's worth of homes, and somehow tell a whole story without a word.",
    ],
    ("Cozy Games for Slow Evenings", "video-games", "Night in the Woods"): [
        "A small-town story about coming home and not fitting anymore, with great writing and music.",
    ],
    ("Read It, Then Watch It", "movies", "Dune"): [
        "Covers roughly the first half of the novel, and the scale of the desert finally matches the book.",
    ],
    ("Read It, Then Watch It", "books", "The Martian"): [
        "Science problems as page-turners, told with a very funny narrator.",
    ],
    ("Read It, Then Watch It", "movies", "The Martian"): [
        "A faithful, crowd-pleasing adaptation that keeps the book's humor intact.",
    ],
    ("Read It, Then Watch It", "books", "No Country for Old Men"): [
        "Spare, fast and violent, with long passages from the sheriff that give it its heart.",
    ],
    ("Read It, Then Watch It", "movies", "No Country for Old Men"): [
        "Remarkably close to the book, with almost no music and nerves on edge the entire time.",
    ],
    ("Read It, Then Watch It", "books", "Normal People"): [
        "Two people from the same small town, told in short, precise chapters across several years.",
    ],
    ("Read It, Then Watch It", "tv-shows", "Normal People"): [
        "Twelve half-hour episodes that capture the book's intimacy better than most adaptations manage.",
    ],
    ("Albums for Late-Night Focus", "music", "Ambient 1: Music for Airports"): [
        "The record that named ambient music. Designed to be ignored or listened to closely, and it works both ways.",
    ],
    ("Albums for Late-Night Focus", "music", "Promises"): [
        "One piece in nine movements, built from a single repeating phrase that slowly blooms.",
    ],
    ("Albums for Late-Night Focus", "music", "Mezzanine"): [
        "Dark, heavy and hypnotic trip-hop, best heard on good headphones.",
    ],
    ("Albums for Late-Night Focus", "music", "Kid A"): [
        "The band's sharp turn toward electronics. Cold on the surface and surprisingly emotional underneath.",
    ],
    ("Albums for Late-Night Focus", "music", "In Rainbows"): [
        "Radiohead at their warmest. A good one for when the focus session turns into winding down.",
    ],
    ("Albums for Late-Night Focus", "music", "Carrie & Lowell"): [
        "Hushed and heartbreaking, mostly just voice and guitar. Save it for the very end of the night.",
    ],
}

MODEL_FOR = {
    "movies": models.Movie, "tv-shows": models.TVShow, "anime": models.Anime,
    "video-games": models.VideoGame, "music": models.Music, "books": models.Book,
}
IMAGE_FIELD = {"movies": "poster_url", "tv-shows": "poster_url", "anime": "poster_url",
               "video-games": "cover_art_url", "music": "cover_art_url", "books": "cover_art_url"}


def status(db: Session) -> dict:
    editor = db.query(models.User).filter_by(username=EDITOR_USERNAME).first()
    existing = set()
    if editor:
        existing = {name for name, in db.query(models.Collection.name).filter_by(user_id=editor.id).all()}
    names = [collection["name"] for collection in COLLECTIONS]
    return {
        "available": len(names),
        "published": sum(1 for name in names if name in existing),
        "names": names,
        "published_names": [name for name in names if name in existing],
        "outdated_names": [change["name"] for change in _copy_changes(db, editor)] if editor else [],
    }


def _editor_account(db: Session) -> models.User:
    editor = db.query(models.User).filter_by(username=EDITOR_USERNAME).first()
    if editor is not None and (editor.email or "").lower() != EDITOR_EMAIL:
        raise ValueError(f"The username {EDITOR_USERNAME} belongs to someone else; rename it before publishing.")
    if editor is None:
        editor = models.User(username=EDITOR_USERNAME, email=EDITOR_EMAIL, is_verified=True, is_active=True,
                             hashed_password=auth.get_password_hash(secrets.token_urlsafe(24)),
                             movies_private=False, tv_shows_private=False, anime_private=False,
                             video_games_private=False, music_private=False, books_private=False)
        db.add(editor)
        db.flush()
    else:
        # Nobody can sign in to the editors account: the password is always a fresh random value.
        editor.hashed_password = auth.get_password_hash(secrets.token_urlsafe(24))
        editor.is_verified = True
        editor.is_active = True
    return editor


# ---------------------------------------------------------------- copy refresh

def _copy_changes(db: Session, editor: models.User) -> list[dict]:
    """Published editor text that still reads exactly as an earlier release wrote it."""
    # A member could hold the editors username; their collections are never ours to rewrite.
    if (editor.email or "").lower() != EDITOR_EMAIL:
        return []
    published = {collection.name: collection
                 for collection in db.query(models.Collection).filter_by(user_id=editor.id).all()}
    changes = []
    for spec in COLLECTIONS:
        collection = published.get(spec["name"])
        if collection is None:
            continue
        description = None
        if (collection.description or "").strip() in RETIRED_DESCRIPTIONS.get(spec["name"], ()):
            description = spec["description"]
        current_notes = {(category, title): note for category, title, _, _, note in spec["items"]}
        notes = []
        for item in collection.items:
            model = MODEL_FOR.get(item.category)
            entry = db.get(model, item.item_id) if model else None
            if entry is None or entry.user_id != editor.id:
                continue
            retired = RETIRED_NOTES.get((spec["name"], item.category, entry.title), ())
            if (item.curator_note or "").strip() in retired:
                notes.append((item, current_notes[(item.category, entry.title)]))
        if description is not None or notes:
            changes.append({"name": spec["name"], "collection": collection, "description": description, "notes": notes})
    return changes


def refresh_copy(db: Session) -> list[str]:
    """Bring published editor collections up to the current wording. Returns the names updated.

    Only the editors account is touched, and only text that still matches a retired version word for
    word, so hand edits, member collections and saved copies in members' libraries are left alone.
    """
    from .routers.collections import _apply_automated_readiness

    editor = db.query(models.User).filter_by(username=EDITOR_USERNAME).first()
    if editor is None:
        return []
    updated = []
    for change in _copy_changes(db, editor):
        collection = change["collection"]
        if change["description"] is not None:
            collection.description = change["description"]
        for item, note in change["notes"]:
            item.curator_note = note
        db.flush()
        _apply_automated_readiness(collection, db)
        updated.append(change["name"])
    if updated:
        db.commit()
    return updated


# ---------------------------------------------------------------- artwork (best effort)

async def _artwork(client, category: str, title: str, year: int, creator: Optional[str]) -> Optional[str]:
    """Look up cover art from the same public sources the dashboard uses. Never raises."""
    import os
    if client is None:
        return None
    try:
        if category in ("movies", "tv-shows") and os.getenv("OMDB_API_KEY"):
            params = {"t": title, "y": str(year), "type": "movie" if category == "movies" else "series",
                      "apikey": os.getenv("OMDB_API_KEY")}
            data = (await client.get("https://www.omdbapi.com/", params=params, timeout=8)).json()
            poster = data.get("Poster")
            return poster if isinstance(poster, str) and poster.startswith("http") else None
        if category == "anime":
            data = (await client.get("https://api.jikan.moe/v4/anime", params={"q": title, "limit": 1}, timeout=8)).json()
            results = data.get("data") or []
            return ((results[0].get("images") or {}).get("jpg") or {}).get("large_image_url") if results else None
        if category == "video-games" and os.getenv("RAWG_API_KEY"):
            data = (await client.get("https://api.rawg.io/api/games",
                                     params={"search": title, "page_size": 1, "key": os.getenv("RAWG_API_KEY")}, timeout=8)).json()
            results = data.get("results") or []
            return results[0].get("background_image") if results else None
        if category == "music":
            term = f"{creator or ''} {title}".strip()
            data = (await client.get("https://itunes.apple.com/search",
                                     params={"term": term, "entity": "album", "limit": 1}, timeout=8)).json()
            results = data.get("results") or []
            art = results[0].get("artworkUrl100") if results else None
            return art.replace("100x100bb", "600x600bb") if isinstance(art, str) else None
        if category == "books":
            data = (await client.get("https://openlibrary.org/search.json",
                                     params={"title": title, "author": creator or "", "limit": 1}, timeout=8)).json()
            docs = data.get("docs") or []
            cover = docs[0].get("cover_i") if docs else None
            return f"https://covers.openlibrary.org/b/id/{int(cover)}-L.jpg" if cover else None
    except Exception:
        return None
    return None


def _library_entry(db: Session, editor: models.User, category: str, title: str, year: int,
                   creator: Optional[str], image: Optional[str]):
    model = MODEL_FOR[category]
    existing = db.query(model).filter_by(user_id=editor.id, title=title).first()
    if existing is not None:
        if image and not getattr(existing, IMAGE_FIELD[category], None):
            setattr(existing, IMAGE_FIELD[category], image)
        return existing
    fields = {"user_id": editor.id, "title": title, IMAGE_FIELD[category]: image}
    if category == "movies":
        fields.update(director=creator or "", year=year, watched=True)
    elif category in ("tv-shows", "anime"):
        fields.update(year=year, watched=True)
    elif category == "video-games":
        fields.update(release_date=datetime(year, 1, 1), played=True)
    elif category == "music":
        fields.update(artist=creator or "", year=year, listened=True)
    elif category == "books":
        fields.update(author=creator or "", year=year, read=True)
    entry = model(**fields)
    db.add(entry)
    db.flush()
    return entry


async def publish(db: Session, client=None, lookup_artwork: bool = True) -> dict:
    """Create any editor collections that don't exist yet. Returns what happened."""
    from .routers.collections import _apply_automated_readiness, _collection_is_discoverable

    editor = _editor_account(db)
    existing = {name for name, in db.query(models.Collection.name).filter_by(user_id=editor.id).all()}
    created, skipped = [], []
    # Newest-first galleries then show the list in the order written above.
    for spec in reversed(COLLECTIONS):
        if spec["name"] in existing:
            skipped.append(spec["name"])
            continue
        artwork = [None] * len(spec["items"])
        if lookup_artwork and client is not None:
            artwork = await asyncio.gather(*(
                _artwork(client, category, title, year, creator) for category, title, year, creator, _ in spec["items"]
            ))
        collection = models.Collection(user_id=editor.id, name=spec["name"], description=spec["description"],
                                       is_public=True, published_at=datetime.utcnow())
        db.add(collection)
        db.flush()
        for position, ((category, title, year, creator, note), image) in enumerate(zip(spec["items"], artwork)):
            entry = _library_entry(db, editor, category, title, year, creator, image)
            db.add(models.CollectionItem(collection_id=collection.id, category=category, item_id=entry.id,
                                         position=position, curator_note=note))
        db.flush()
        cover = next((image for image in artwork if image), None)
        if cover:
            collection.cover_url = cover
        db.refresh(collection)
        _apply_automated_readiness(collection, db)
        created.append({"name": spec["name"], "listed": _collection_is_discoverable(collection, db),
                        "with_artwork": sum(1 for image in artwork if image), "items": len(spec["items"])})
    db.commit()
    updated = refresh_copy(db)
    return {"created": created, "skipped": skipped, "updated": updated, "status": status(db)}
