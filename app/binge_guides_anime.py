"""Anime for the "how long does it take" guides (/binge-calculator/<slug>).

Episode counts are for the original Japanese broadcast, checked against TVmaze.
``minutes`` is a typical episode with its opening and ending. ``skip`` is how
many of a part's episodes fan filler lists mark as anime-only, for the guide's
"skip filler" switch.
"""

REVIEWED = "2026-11-10"
UPDATED = "2026-11-20"  # guides that gained a third section
DEEPENED = "2026-11-23"  # guides that gained a fourth section
FILLED = "2026-11-25"  # guides that gained a section on November 25
WIDENED = "2026-11-27"  # Naruto gained a fourth section
ROUNDED = "2026-11-29"  # guides that gained a section or an answer on November 29
# Episode 1180 aired on 2026-09-27 and closed the first part of Elbaf; the next episodes are due
# in 2027 with no date yet, so the count holds until then.
ONE_PIECE_EPISODES = 1180

GUIDES = {
    "fullmetal-alchemist-brotherhood": {
        "name": "Fullmetal Alchemist: Brotherhood", "kind": "anime", "reviewed": ROUNDED, "in_order": "fullmetal-alchemist",
        "summary": "Fullmetal Alchemist: Brotherhood is 64 episodes, about 26 hours. How long each part takes and how it differs from the 2003 series.",
        "titles": [{"kind": "anime", "title": "Fullmetal Alchemist: Brotherhood", "year": 2009,
                    "aka": ["Fullmetal Alchemist Brotherhood"]}],
        "see_also": ["hunter-x-hunter-2011", "death-note", "attack-on-titan"],
        "lead": [
            "Fullmetal Alchemist: Brotherhood is 64 episodes of about 24 minutes, which comes to a little under 26 "
            "hours. It ran as one continuous series from April 2009 to July 2010, with no seasons and no long breaks.",
            "It adapts the whole manga from the first chapter to the last, so there is nothing to read afterwards and "
            "almost nothing to skip. Home releases split it into five parts of twelve or thirteen episodes, which is "
            "the breakdown used below.",
        ],
        "parts": [
            {"name": "Part 1", "episodes": 13, "minutes": 24, "note": "Episodes 1 to 13"},
            {"name": "Part 2", "episodes": 13, "minutes": 24, "note": "Episodes 14 to 26"},
            {"name": "Part 3", "episodes": 13, "minutes": 24, "note": "Episodes 27 to 39"},
            {"name": "Part 4", "episodes": 13, "minutes": 24, "note": "Episodes 40 to 52"},
            {"name": "Part 5", "episodes": 12, "minutes": 24, "note": "Episodes 53 to 64"},
        ],
        "sections": [
            ("pace", "A pace that works", [
                "Four episodes a night is about an hour and a half and finishes the series in 16 nights. Each "
                "thirteen-episode part is then three or four evenings, which suits the story: the parts end at "
                "natural turning points.",
                "The first dozen episodes move very fast. They cover ground the 2003 series had already animated, and "
                "the studio assumed many viewers knew it. If the opening feels rushed, that is why, and it settles down "
                "once the story reaches new material around episode 14.",
            ]),
            ("versions", "Brotherhood and the 2003 series", [
                "There are two Fullmetal Alchemist anime. The 2003 series is 51 episodes and invents its own second "
                "half and ending, because the manga was unfinished at the time. Brotherhood is the later, complete "
                "adaptation. You do not need the first to watch the second.",
                "Not counted here: four short bonus episodes released on disc, and the 2011 film The Sacred Star of "
                "Milos, a stand-alone side story of about 110 minutes.",
            ]),
            ("first-episode", "The first episode is not in the manga", [
                "Episode 1 is a stand-alone story written for the anime, with a villain who never appears in the manga. It "
                "shows the Elric brothers at work before the series goes back to explain how they got there. If it feels "
                "disconnected, that is why. From episode 2 the anime follows the manga.",
                "The anime and the manga finished within weeks of each other. Hiromu Arakawa's last chapter came out in June "
                "2010 and the final episode aired on July 4, 2010, so the ending on screen is the one she wrote. The 2003 "
                "series had to invent its own.",
            ]),
            ("after", "If you want more after episode 64", [
                "The 2003 series is the natural next step, and a better one second than first. Its 51 episodes take "
                "about 20 hours, and its own ending carries on into a 2005 film, Conqueror of Shamballa, so plan on "
                "the film too. After Brotherhood you meet characters you know making different choices, which is "
                "the main pleasure of it.",
                "The manga that Brotherhood follows is 27 volumes, published from 2001 to 2010. The anime adapts it "
                "so closely that reading it afterwards adds little new story.",
            ]),
        ],
        "faq": [
            ("How many episodes of Fullmetal Alchemist: Brotherhood are there?",
             "64, shown weekly from April 2009 to July 2010 with no season breaks."),
            ("Do I need to watch the 2003 Fullmetal Alchemist first?",
             "No. Brotherhood starts the story again from the beginning and follows the manga to its ending."),
            ("Is there filler in Fullmetal Alchemist: Brotherhood?",
             "Almost none. Episode 27 is mostly a recap and can be skipped; everything else adapts the manga."),
            ("Who made Fullmetal Alchemist: Brotherhood?",
             "Bones, the studio that also made the 2003 series. Yasuhiro Irie directed Brotherhood, Seiji "
             "Mizushima directed the 2003 version, and Akira Senju wrote Brotherhood's music."),
        ],
    },
    "death-note": {
        "name": "Death Note", "kind": "anime", "reviewed": ROUNDED,
        "summary": "Death Note is 37 episodes, about 14 hours: short enough for a long weekend. See how its two halves split and plan your own pace.",
        "titles": [{"kind": "anime", "title": "Death Note", "year": 2006}],
        "see_also": ["cowboy-bebop", "fullmetal-alchemist-brotherhood", "attack-on-titan"],
        "lead": [
            "Death Note is 37 episodes of about 23 minutes, a little over 14 hours in total. It is one of the shortest "
            "complete series that regularly lands on lists of the best anime, and it is a common first one.",
            "The story has two halves. The first 25 episodes are the duel between Light and the detective L. The last "
            "12 jump ahead several years and bring in new opponents. Most viewers think the first half is stronger, "
            "but the series only has one ending and it is in episode 37.",
        ],
        "parts": [
            {"name": "Part 1: Light and L", "episodes": 25, "minutes": 23, "note": "Episodes 1 to 25"},
            {"name": "Part 2: Near and Mello", "episodes": 12, "minutes": 23, "note": "Episodes 26 to 37. Episode 26 is partly a recap."},
        ],
        "sections": [
            ("pace", "A pace that works", [
                "At four hours a day Death Note takes four days, which makes it a realistic long-weekend watch. At a "
                "calmer three episodes a night it takes 13 nights.",
                "It is a show of plans inside plans, and episodes end on reveals, so it is harder than most to stop "
                "watching mid-arc. A natural break comes after episode 25. If you need a pause, take it there.",
            ]),
            ("not-counted", "What the total leaves out", [
                "Two feature-length \"Relight\" specials retell the series in condensed form with a few new scenes. They "
                "are recaps of between an hour and a half and two hours, and you do not need them after watching the episodes.",
                "The Japanese live-action films, the 2015 drama and the 2017 Netflix film are separate adaptations of "
                "the same manga and are not counted.",
            ]),
            ("one-shots", "Two short sequels", [
                "Tsugumi Ohba and Takeshi Obata, who made the manga, came back to it twice with one-shot chapters set after "
                "the ending. The first, from 2008, follows a new Kira some years after the series. The second, from 2020, has "
                "a schoolboy who finds a Death Note and tries to sell it instead of using it.",
                "Neither has been animated and neither changes the ending. Each is a single sitting, and both are collected "
                "in Death Note: Short Stories.",
            ]),
            ("makers", "Who made it, and what to watch next", [
                "Tsugumi Ohba wrote the manga and Takeshi Obata drew it. It ran in Weekly Shōnen Jump from 2003 to 2006, "
                "108 chapters in twelve volumes. The anime was made at Madhouse and directed by Tetsurō Araki, who went "
                "on to direct the first season of Attack on Titan at Wit Studio and stayed on as chief director for "
                "seasons 2 and 3. If Death Note's pace suits you, that is the obvious next series, and it has its own "
                "page here.",
                "Ohba and Obata worked together again on Bakuman, about two teenagers trying to get a manga of their own "
                "into Weekly Shōnen Jump. Its anime is 75 episodes over three seasons, from 2010 to 2013, about 29 hours, "
                "and it has none of Death Note's darkness. Platinum End, their third series together, is closer in tone, "
                "with a 24-episode anime from 2021 and 2022.",
            ]),
            ("voices", "Japanese or English voices", [
                "Both versions are complete, so watch whichever you prefer. In Japanese, Light is Mamoru Miyano, L is "
                "Kappei Yamaguchi and Ryuk is Shidō Nakamura, a kabuki actor who also voiced him in the live-action "
                "films. The English dub was recorded in Vancouver by Ocean Productions, with Brad Swaile as Light, "
                "Alessandro Juliani as L and Brian Drummond as Ryuk, and it started on Adult Swim in October 2007.",
                "The opening song changes at episode 20. The first, \"The World\", is by the rock band Nightmare. The "
                "second, \"What's up, people?!\", is by Maximum the Hormone and is a lot heavier. The score is by "
                "Yoshihisa Hirano and Hideki Taniuchi.",
            ]),
        ],
        "faq": [
            ("How many episodes of Death Note are there?",
             "37, in a single season that aired from October 2006 to June 2007."),
            ("Can I watch Death Note in a weekend?",
             "Just about. It is a little over 14 hours, so about seven hours on each of two days, or under five hours a day across a three-day weekend."),
            ("Does the Death Note anime cover the whole manga?",
             "Yes. It adapts all 108 chapters, though the second half is compressed and the final scene differs from the manga's."),
        ],
    },
    "cowboy-bebop": {
        "name": "Cowboy Bebop", "kind": "anime", "reviewed": ROUNDED,
        "summary": "Cowboy Bebop is 26 episodes, about 10 and a half hours, plus an optional two-hour film. Where the film fits and how to pace the series.",
        "titles": [{"kind": "anime", "title": "Cowboy Bebop", "year": 1998}],
        "see_also": ["death-note", "fullmetal-alchemist-brotherhood", "hunter-x-hunter-2011"],
        "lead": [
            "Cowboy Bebop is 26 episodes, which the show calls sessions, at about 24 minutes each. The series takes "
            "roughly ten and a half hours. The 2001 film adds just under two more.",
            "Most sessions are self-contained: a bounty, a chase, a different genre each week. Only a handful carry "
            "the main story of Spike's past, and they are spread from session 5 to the two-part finale. That makes "
            "Bebop unusually easy to watch a little at a time.",
        ],
        "parts": [
            {"name": "Sessions 1 to 13", "episodes": 13, "minutes": 24, "note": "Ends with the two-part \"Jupiter Jazz\"."},
            {"name": "Sessions 14 to 26", "episodes": 13, "minutes": 24, "note": "Ends with the two-part \"The Real Folk Blues\"."},
            {"name": "Cowboy Bebop: The Movie", "episodes": 1, "total": 115, "optional": True, "unit": "film",
             "note": "2001. Set between sessions 22 and 23."},
        ],
        "sections": [
            ("pace", "A pace that works", [
                "Two sessions a night finishes the series in 13 nights, and nothing is lost by taking longer. Because "
                "the episodes stand alone, this is a good series for a busy month: one session fits in a lunch break.",
                "Watch in broadcast order all the same. The crew joins the ship one at a time over the first nine "
                "sessions, and the last three only work if you have spent the full run with them.",
            ]),
            ("film", "Where the film fits", [
                "Cowboy Bebop: The Movie (also released as Knockin' on Heaven's Door) is a 115-minute stand-alone case "
                "set late in the series, between sessions 22 and 23. You can watch it there or after the finale. "
                "It is left out of the default total and you can tick it in the planner.",
                "The 2021 Netflix live-action series is a separate ten-episode remake and is not counted.",
            ]),
            ("first-broadcast", "How it first aired", [
                "Bebop's first broadcast was cut short. TV Tokyo showed only twelve sessions in the spring of 1998, plus a "
                "recap special, because of concerns about violence on early-evening television. The full series aired later "
                "that year on the satellite channel WOWOW, finishing in April 1999.",
                "The recap special, \"Session XX: Mish-Mash Blues\", is not counted here. In the US, Cowboy Bebop was the first "
                "anime shown on Adult Swim, on the block's opening night in September 2001.",
            ]),
            ("crew", "Whose story each session tells", [
                "Spike's past is only one thread. Each of the crew gets sessions of their own, which helps if you want to "
                "know what kind of night you are in for. Jet, who owns the ship and used to be a police officer, has "
                "\"Ganymede Elegy\" (session 10) and \"Black Dog Serenade\" (session 16). Faye Valentine, who first "
                "appears in session 3, has \"My Funny Valentine\" (15), \"Speak Like a Child\" (18) and \"Hard Luck "
                "Woman\" (24).",
                "Ein, the corgi, comes aboard in session 2, \"Stray Dog Strut\", and the hacker Ed in session 9, "
                "\"Jamming with Edward\". Many session titles borrow from records: \"Honky Tonk Women\" and \"Sympathy "
                "for the Devil\" from the Rolling Stones, \"Bohemian Rhapsody\" from Queen, \"Toys in the Attic\" from "
                "Aerosmith. Yoko Kanno wrote the music and recorded it with her band, the Seatbelts, including the "
                "opening theme, \"Tank!\".",
            ]),
            ("next", "What Watanabe made next", [
                "Shinichirō Watanabe directed Bebop at the studio Sunrise. His next series was Samurai Champloo, 26 "
                "episodes from 2004 and 2005 about two swordsmen and a girl crossing Edo-period Japan to find \"the "
                "samurai who smells of sunflowers\", set to a hip-hop score. It is built the same way, a road trip of "
                "mostly self-contained episodes, and it takes about the same ten hours.",
                "His 2025 series, Lazarus, is 13 episodes made at MAPPA and first shown on Adult Swim. It is closest "
                "to Bebop's darker sessions: a miracle painkiller turns out to be a slow poison, and a small team has "
                "30 days to find the man who made it. Between the two he also made Space Dandy, a broad comedy, and "
                "Carole & Tuesday, about two young musicians on Mars, if you want something lighter.",
            ]),
        ],
        "faq": [
            ("How many episodes of Cowboy Bebop are there?",
             "26 sessions, first shown in Japan in 1998 and 1999, plus one film from 2001."),
            ("Do I have to watch every episode of Cowboy Bebop?",
             "The stand-alone sessions are most of what people love about it, so yes. If you only want Spike's story, "
             "it runs through sessions 5, 12, 13, 25 and 26."),
            ("How long is the Cowboy Bebop movie?",
             "115 minutes. With the film, the whole of Cowboy Bebop is about 12 hours 20 minutes."),
        ],
    },
    "hunter-x-hunter-2011": {
        "name": "Hunter x Hunter (2011)", "kind": "anime", "reviewed": ROUNDED,
        "summary": "Hunter x Hunter (2011) is 148 episodes, about 57 hours. Arc-by-arc lengths, including the 61-episode Chimera Ant arc, and a planner.",
        "titles": [{"kind": "anime", "title": "Hunter x Hunter", "year": 2011, "aka": ["Hunter x Hunter (2011)", "Hunter × Hunter"]}],
        "see_also": ["fullmetal-alchemist-brotherhood", "naruto-and-shippuden", "one-piece"],
        "lead": [
            "The 2011 Hunter x Hunter anime is 148 episodes of about 23 minutes, close to 57 hours. It ran weekly "
            "from October 2011 to September 2014 with no filler arcs, which is rare for a show of its length.",
            "It is built from seven arcs of very different sizes. The shortest is five episodes. The Chimera Ant arc "
            "is 61, about 23 hours on its own and two fifths of the whole series, so most of a plan for this show is "
            "really a plan for that arc.",
        ],
        "parts": [
            {"name": "Hunter Exam", "episodes": 21, "minutes": 23, "note": "Episodes 1 to 21"},
            {"name": "Zoldyck Family", "episodes": 5, "minutes": 23, "note": "Episodes 22 to 26"},
            {"name": "Heavens Arena", "episodes": 10, "minutes": 23, "note": "Episodes 27 to 36"},
            {"name": "Yorknew City", "episodes": 22, "minutes": 23, "note": "Episodes 37 to 58"},
            {"name": "Greed Island", "episodes": 17, "minutes": 23, "note": "Episodes 59 to 75"},
            {"name": "Chimera Ant", "episodes": 61, "minutes": 23, "note": "Episodes 76 to 136"},
            {"name": "13th Hunter Chairman Election", "episodes": 12, "minutes": 23, "note": "Episodes 137 to 148"},
        ],
        "sections": [
            ("pace", "A pace that works", [
                "Four episodes a night finishes the series in 37 nights. The early arcs are short enough to clear in a "
                "few evenings each, and each one changes the setting and the rules, so the show keeps feeling new.",
                "The Chimera Ant arc starts slowly, with a narrator and a new cast, and it loses some viewers in its "
                "first ten episodes. It is also the part most fans rank highest once it is over. If you stall there, "
                "set a small target of three episodes a night for a week and see where you are.",
            ]),
            ("ending", "Where the anime stops", [
                "Episode 148 is a proper stopping point, and one of the better endings a long anime has managed, but "
                "the manga continues past it. The later Dark Continent material has not been animated.",
                "The 1999 series is an older adaptation of the first few arcs and is not counted. The two 2013 films, "
                "Phantom Rouge and The Last Mission, are side stories outside the manga. Episodes 13 and 26 are "
                "recaps and can be skipped.",
            ]),
            ("break", "Where to take a break", [
                "The best place to stop for a while is after Greed Island, at episode 75. It closes the run of shorter arcs, "
                "and the Chimera Ant arc that follows works best with a clear run at it. At four episodes a night that arc is "
                "about two weeks on its own.",
                "The Election arc that ends the series is twelve episodes, under five hours, and ties back to characters and "
                "promises from the very first arc. Leave enough time to watch it soon after Chimera Ant.",
            ]),
            ("reading-on", "Reading on after episode 148", [
                "To carry on past episode 148 you have to read. The Dark Continent Expedition arc comes out in short "
                "batches with long gaps, because of the back problems its author, Yoshihiro Togashi, has spoken "
                "about, and it is still unfinished, so expect to catch up and then wait.",
                "If you would rather go back than forward, the 1999 series covers the story into the Yorknew City "
                "arc in its 62 TV episodes, about 24 hours, and three series released on video finish Yorknew and "
                "carry it through Greed Island. It is slower than the 2011 version and darker in look.",
            ]),
        ],
        "faq": [
            ("How many episodes of Hunter x Hunter are there?",
             "The 2011 series has 148. The older 1999 series has 62 plus three short follow-up series released on video."),
            ("How long is the Chimera Ant arc?",
             "61 episodes, numbers 76 to 136. That is about 23 hours, more than the first three arcs put together."),
            ("Does Hunter x Hunter have filler?",
             "The 2011 series has no filler arcs. Two episodes, 13 and 26, are recaps."),
            ("Who voices Gon and Killua?",
             "In Japanese, Megumi Han plays Gon and Mariya Ise plays Killua. In the English dub, which began on "
             "Adult Swim's Toonami block in 2016, they are Erica Mendez and Cristina Vee."),
        ],
    },
    "dragon-ball-z": {
        "name": "Dragon Ball Z", "kind": "anime", "reviewed": FILLED, "in_order": "dragon-ball",
        "summary": "Dragon Ball Z is 291 episodes, about 116 hours. Saga-by-saga lengths, how much shorter Dragon Ball Z Kai is, and a pace planner.",
        "titles": [{"kind": "anime", "title": "Dragon Ball Z", "year": 1989}],
        "see_also": ["naruto-and-shippuden", "one-piece", "hunter-x-hunter-2011"],
        "lead": [
            "Dragon Ball Z is 291 episodes in its original Japanese run, which aired from 1989 to 1996. At about 24 "
            "minutes each that is roughly 116 hours, a little under five days of continuous watching.",
            "It was made weekly alongside the manga, and when the anime caught up it stretched: fights run for many "
            "episodes, and whole side plots were added to buy time. That padding is why Dragon Ball Z Kai exists. "
            "Kai is a re-edit of the same footage that tells the story in 167 episodes.",
        ],
        "parts": [
            {"name": "Season 1: Saiyan saga", "episodes": 39, "minutes": 24, "note": "Episodes 1 to 39"},
            {"name": "Season 2: Namek and Captain Ginyu", "episodes": 35, "minutes": 24, "note": "Episodes 40 to 74"},
            {"name": "Season 3: Frieza", "episodes": 33, "minutes": 24, "note": "Episodes 75 to 107"},
            {"name": "Season 4: Garlic Jr., Trunks and the Androids", "episodes": 32, "minutes": 24,
             "note": "Episodes 108 to 139. The ten Garlic Jr. episodes are not in the manga."},
            {"name": "Season 5: Imperfect and Perfect Cell", "episodes": 26, "minutes": 24, "note": "Episodes 140 to 165"},
            {"name": "Season 6: Cell Games", "episodes": 29, "minutes": 24, "note": "Episodes 166 to 194"},
            {"name": "Season 7: Great Saiyaman and World Tournament", "episodes": 25, "minutes": 24, "note": "Episodes 195 to 219"},
            {"name": "Season 8: Babidi and Majin Buu", "episodes": 34, "minutes": 24, "note": "Episodes 220 to 253"},
            {"name": "Season 9: Fusion and Kid Buu", "episodes": 38, "minutes": 24, "note": "Episodes 254 to 291"},
        ],
        "sections": [
            ("kai", "Dragon Ball Z or Kai", [
                "Kai cuts the anime-only material and tightens the fights. Its international version is 167 episodes, "
                "about 64 hours at 23 minutes each, so it saves roughly 52 hours. If you want the story, Kai is the "
                "efficient choice. If you grew up on the original and want the music and the pacing you remember, "
                "the 291-episode run is the one.",
                "The nine seasons above follow the way the uncut series is sold on disc and on most streaming "
                "services. The first English TV broadcast cut and merged early episodes, which is why older guides "
                "give a total of 276.",
            ]),
            ("pace", "A pace that works", [
                "Five episodes a night is two hours and finishes the series in 59 nights. One disc season a week "
                "takes nine weeks, which is about the same, and gives you a clear target every Sunday.",
                "The Frieza fight is the famous slow patch: the planet has five minutes to live for about ten "
                "episodes. It is fine to watch that stretch with one eye. The original Dragon Ball (153 episodes) "
                "comes first in the story, and Dragon Ball Z's films and TV specials are not counted here.",
            ]),
            ("anime-only", "The anime-only stretches", [
                "Most of what Kai trims is padding inside episodes, but two whole stories were made for the anime "
                "alone. The Garlic Jr. saga, episodes 108 to 117, comes between Frieza and the arrival of Trunks. It "
                "is ten episodes, about four hours, and it follows on from the 1989 film Dead Zone, where Garlic Jr. "
                "first appears. The Other World Tournament, episodes 195 to 199, has Goku fighting in the afterlife "
                "before the Great Saiyaman story starts.",
                "If you want the uncut series but less of it, those fifteen episodes are the cleanest cut: about six "
                "hours, and the main story never needs them. Without them the series comes to about 110 hours "
                "instead of 116.",
            ]),
            ("breaks", "Where to take a break", [
                "The series falls into three long stories, and the gaps between them are the places to stop. The "
                "Frieza fight ends at episode 107, about 43 hours in. The Cell Games end at episode 194, about 78 hours "
                "in, and the story then jumps forward seven years.",
                "Akira Toriyama meant Gohan to take over as the hero after Cell, which is why the episodes that follow "
                "start with him at high school. A long pause there costs you nothing. The Babidi and Majin Buu "
                "stretch from episode 220 to the end is 72 episodes, about 29 hours, and works best watched without "
                "a gap.",
            ]),
        ],
        "faq": [
            ("How many episodes of Dragon Ball Z are there?",
             "291 in the original Japanese run. The first English broadcast edited that down to 276."),
            ("How long is Dragon Ball Z Kai?",
             "167 episodes in the international version, about 64 hours. In Japan it aired as 159 episodes."),
            ("Do I need to watch Dragon Ball before Dragon Ball Z?",
             "It helps but is not required. Z opens five years after Dragon Ball ends and reintroduces the main "
             "characters. The original series is 153 episodes, about 61 hours."),
        ],
    },
    "naruto-and-shippuden": {
        "name": "Naruto and Naruto Shippuden", "kind": "anime", "reviewed": WIDENED,
        "summary": "Naruto and Naruto Shippuden are 720 episodes, about 276 hours, or about 163 hours without filler. Plan either version at your own pace.",
        "titles": [{"kind": "anime", "title": "Naruto", "year": 2002},
                   {"kind": "anime", "title": "Naruto Shippuden", "year": 2007,
                    "aka": ["Naruto: Shippuden", "Naruto Shippūden", "Naruto: Shippūden"]}],
        "alt": {"label": "Skip filler", "summary": "without filler",
                "note": "Takes out the episodes fan filler lists mark as anime-only: about 90 in Naruto and 205 in Shippuden."},
        "see_also": ["one-piece", "dragon-ball-z", "hunter-x-hunter-2011"],
        "lead": [
            "Naruto is 220 episodes and its sequel, Naruto Shippuden, is 500. Together that is 720 episodes of about "
            "23 minutes, or roughly 276 hours: eleven and a half days without a break.",
            "A large share of that is filler, meaning stories the anime invented while it waited for the manga. Fan "
            "filler lists mark about 90 episodes of Naruto and 205 of Shippuden as anime-only, around 41 percent of "
            "each. Skip them and the total drops to 425 episodes and about 163 hours.",
        ],
        "parts": [
            {"name": "Naruto", "episodes": 220, "minutes": 23, "skip": 90,
             "note": "2002 to 2007. Episodes 136 to 219 are one long run of filler."},
            {"name": "Naruto Shippuden", "episodes": 500, "minutes": 23, "skip": 205,
             "note": "2007 to 2017. Filler arcs are spread throughout."},
            {"name": "The Last: Naruto the Movie", "episodes": 1, "total": 112, "optional": True, "unit": "film",
             "note": "2014. Part of the main story, set before the final episodes of Shippuden."},
        ],
        "sections": [
            ("filler", "How to handle the filler", [
                "In the first series it is simple. The story runs to episode 135, and nearly everything from 136 to "
                "219 is filler. Many viewers stop at 135, watch episode 220, and go straight to Shippuden. That alone "
                "saves about 32 hours.",
                "Shippuden is harder, because the filler comes in blocks of ten to twenty episodes between story arcs, "
                "and flashback episodes are mixed into the final war. Keep a filler list open in another tab and check "
                "it at the start of each arc. Some filler is well liked, so skipping it all is a choice and you can "
                "always go back.",
            ]),
            ("pace", "A pace that works", [
                "Without filler, five episodes a night is under two hours and takes 85 nights, a little under three "
                "months. With everything included, the same pace takes 144 nights, close to five months.",
                "The Last: Naruto the Movie is canon and worth adding near the end. Boruto, the sequel series about "
                "the next generation, is not counted.",
            ]),
            ("after-war", "The last episodes, The Last and Boruto", [
                "Once the war that fills most of Shippuden's second half is over, the remaining episodes mostly adapt "
                "spin-off novels. Episodes 494 to 500 are an arc about a wedding, set after The Last: Naruto the Movie, so "
                "watch the film before episode 494.",
                "Boruto: Naruto Next Generations is another 293 episodes, from 2017 to 2023, about 112 hours more, and its "
                "story carries on in the manga. Neither the film nor Boruto is in the totals above.",
            ]),
            ("arcs", "Where the big arcs fall", [
                "Knowing where each story arc starts makes the filler easier to skip and the run easier to plan. In the "
                "first series the mission to the Land of Waves is episodes 1 to 19, the Chunin Exams 20 to 67 with the "
                "attack on the village straight after in 68 to 80, the search for Tsunade 81 to 100, and the mission to "
                "bring Sasuke back 107 to 135. Those 135 episodes come to about 52 hours.",
                "Shippuden opens with the rescue of the Kazekage, episodes 1 to 32, and the mission to the Tenchi Bridge, "
                "33 to 53. Pain's assault on the village runs from 152 to 175, apart from a two-episode break at 170 and "
                "171, and it is where much of what the first series set up pays off. The Five Kage Summit, from 197, "
                "leads into the Fourth Great Ninja War, which fills most of the episodes after it, filler and flashbacks "
                "included.",
            ]),
        ],
        "faq": [
            ("How many episodes of Naruto are there in total?",
             "720: 220 in Naruto and 500 in Naruto Shippuden."),
            ("How long does Naruto take without filler?",
             "About 425 episodes and 163 hours, against 276 hours with everything included."),
            ("Can I skip the original Naruto and start with Shippuden?",
             "It is not a good idea. Shippuden picks up two and a half years later and depends on relationships set "
             "up in the first series. Watch at least episodes 1 to 135."),
        ],
    },
    "attack-on-titan": {
        "name": "Attack on Titan", "kind": "anime", "reviewed": ROUNDED,
        "summary": "Attack on Titan is 87 episodes and two feature-length finale specials, about 37 hours. Season lengths and how the Final Season is split.",
        "titles": [{"kind": "anime", "title": "Attack on Titan", "year": 2013, "aka": ["Shingeki no Kyojin"]}],
        "see_also": ["fullmetal-alchemist-brotherhood", "death-note", "hunter-x-hunter-2011"],
        "lead": [
            "Attack on Titan is 87 regular episodes and two long specials that close the story. Episodes run about 24 "
            "minutes and the specials together run nearly two and a half hours, so the complete series takes about 37 "
            "hours.",
            "The numbering is the confusing part. There are four seasons, but the fourth, called The Final Season, was "
            "released in four pieces over three years: Part 1, Part 2, and then The Final Chapters as two specials. "
            "They are all listed below so you can see where you are.",
        ],
        "parts": [
            {"name": "Season 1", "episodes": 25, "minutes": 24, "note": "2013"},
            {"name": "Season 2", "episodes": 12, "minutes": 24, "note": "2017"},
            {"name": "Season 3", "episodes": 22, "minutes": 24, "note": "2018 and 2019, in two halves of 12 and 10."},
            {"name": "The Final Season Part 1", "episodes": 16, "minutes": 24, "note": "2020 to 2021"},
            {"name": "The Final Season Part 2", "episodes": 12, "minutes": 24, "note": "2022"},
            {"name": "The Final Chapters", "episodes": 2, "total": 146, "unit": "special",
             "note": "2023. Two specials, about 61 and 85 minutes."},
        ],
        "sections": [
            ("pace", "A pace that works", [
                "Four episodes a night is a little over an hour and a half and gets through the regular episodes in 22 "
                "nights. Add two evenings for the specials and the whole series fits in under four weeks.",
                "Season 1 is the longest and the most traditional. From the second half of season 3 the show becomes a "
                "different kind of story, more political and much darker, and it is best watched without long gaps. A "
                "lot of what happens depends on remembering who knew what and when.",
            ]),
            ("counting", "Why episode counts differ", [
                "The two Final Chapters specials were broadcast as feature-length episodes. Some streaming services "
                "cut them into regular-length episodes, so you will see totals higher than 89 for exactly the same "
                "footage.",
                "Not counted: the eight bonus episodes released with manga volumes, the recap films, and the parody "
                "series Attack on Titan: Junior High. None of them are needed for the story.",
            ]),
            ("studios", "Two studios, one story", [
                "Wit Studio animated seasons 1 to 3. MAPPA took over for The Final Season, and the look changes with it: new "
                "character designs and many more computer-animated Titans. The Japanese and English voice casts stay the "
                "same.",
                "There was a four-year wait between seasons 1 and 2, from 2013 to 2017, but season 2 picks up where season 1 "
                "left off, so there is no reason to leave a gap now. The 2024 cinema release Attack on Titan: The Last Attack "
                "is a re-edit of the two Final Chapters specials and adds nothing you need.",
            ]),
            ("break", "Where to take a break", [
                "The cleanest stopping point is the end of season 3. Episode 59, \"The Other Side of the Wall\", closes "
                "the story inside the walls that the series has been telling since its first episode, and The Final "
                "Season opens somewhere new, with characters you have not met. That is about 24 hours in, with about 13 "
                "to go.",
                "Inside season 3, the two halves split after episode 49, twelve episodes in, and that is a fair place to "
                "pause for a few days. Don't stop between The Final Season Part 2 and The Final Chapters. Part 2 ends "
                "partway through the last arc, and viewers at the time waited from April 2022 to March 2023 for the first "
                "special and until November 2023 for the second. You can watch them straight through.",
            ]),
        ],
        "faq": [
            ("How many episodes of Attack on Titan are there?",
             "89 as broadcast: 87 regular episodes plus two feature-length specials. Services that split the specials list more."),
            ("How long is the Attack on Titan finale?",
             "The Final Chapters are two specials of about 61 and 85 minutes, roughly two hours 26 minutes together."),
            ("Does the anime finish the story?",
             "Yes. The Final Chapters adapt the last chapters of the manga, which ended in 2021."),
            ("Who wrote Attack on Titan?",
             "Hajime Isayama, who wrote and drew the manga. It ran in Kodansha's Bessatsu Shōnen Magazine from "
             "2009 to 2021, 139 chapters in 34 volumes, and the last two specials follow its ending."),
        ],
    },
    "one-piece": {
        "name": "One Piece", "kind": "anime", "reviewed": FILLED, "ongoing": True,
        "summary": "One Piece has 1,180 episodes as of November 2026, about 472 hours. Saga-by-saga lengths and a planner for catching up from any point.",
        "titles": [{"kind": "anime", "title": "One Piece", "year": 1999}],
        "see_also": ["naruto-and-shippuden", "dragon-ball-z", "hunter-x-hunter-2011"],
        "lead": [
            "One Piece has aired 1,180 episodes as of November 2026 and is still going. At about 24 minutes each that "
            "is roughly 472 hours, or close to 20 days of continuous watching. No other series in this section comes "
            "near it.",
            "The good news for anyone catching up is that the gap has stopped growing so quickly. One Piece aired "
            "almost every week from 1999 to 2025. Since April 2026 it has moved to a seasonal schedule of about 26 "
            "episodes a year, so a steady viewer now gains on it much faster than before.",
        ],
        "parts": [
            {"name": "East Blue", "episodes": 61, "minutes": 24, "note": "Episodes 1 to 61"},
            {"name": "Alabasta", "episodes": 74, "minutes": 24, "note": "Episodes 62 to 135"},
            {"name": "Sky Island", "episodes": 71, "minutes": 24, "note": "Episodes 136 to 206"},
            {"name": "Water 7", "episodes": 119, "minutes": 24, "note": "Episodes 207 to 325. Includes Enies Lobby."},
            {"name": "Thriller Bark", "episodes": 59, "minutes": 24, "note": "Episodes 326 to 384"},
            {"name": "Summit War", "episodes": 132, "minutes": 24, "note": "Episodes 385 to 516. Includes Marineford."},
            {"name": "Fish-Man Island", "episodes": 58, "minutes": 24, "note": "Episodes 517 to 574"},
            {"name": "Dressrosa", "episodes": 172, "minutes": 24, "note": "Episodes 575 to 746. Includes Punk Hazard."},
            {"name": "Whole Cake Island", "episodes": 143, "minutes": 24, "note": "Episodes 747 to 889. Includes Zou."},
            {"name": "Wano Country", "episodes": 196, "minutes": 24, "note": "Episodes 890 to 1085"},
            {"name": "Final saga so far", "episodes": ONE_PIECE_EPISODES - 1085, "minutes": 24,
             "note": "Episodes 1086 onward: Egghead, then Elbaf from April 2026."},
        ],
        "sections": [
            ("pace", "What catching up really takes", [
                "At two hours a day, which is five episodes, the current run takes 236 days: about eight months. At "
                "one hour a day it is well over a year. Three hours a day brings it down to 158 days, a little over "
                "five months.",
                "Those numbers look impossible until you break them down by saga. East Blue is a two-week job at five "
                "episodes a night. Use the list below to tick off the sagas you have finished and the planner will "
                "show only what is left.",
            ]),
            ("shorter", "Ways to shorten it", [
                "Skipping openings, recaps and previews saves more here than anywhere else. From the middle of the "
                "series onward, episodes often open with several minutes of recap. The skip box in the planner takes "
                "three minutes off each episode, which is 59 hours across the whole run, and in later sagas the real "
                "saving is larger.",
                "Fan filler lists mark fewer than one episode in ten as filler, far less than Naruto, so there is no "
                "big block to cut. The films are side stories and are not counted, and neither is the Netflix "
                "live-action series.",
            ]),
            ("pauses", "Good places to pause", [
                "Two years pass in the story between episodes 516 and 517, while the crew trains apart after the "
                "Summit War. That is the biggest natural break in the series. By then 516 episodes, about 206 hours, "
                "are behind you and 664 are left.",
                "Earlier, the end of Water 7 at episode 325 is a good place to stop for a while: the crew has a new "
                "ship and a new member, and the next saga starts somewhere new. After the time skip, Wano is the "
                "longest saga at 196 episodes, about forty nights on its own at five a night.",
                "The anime is on a long pause of its own. Episode 1180, on September 27, 2026, closed the first part "
                "of Elbaf, and the next episodes are due in 2027 with no date set yet. Anyone starting now has until "
                "then to gain ground without the total moving.",
            ]),
        ],
        "faq": [
            ("How many episodes of One Piece are there?",
             "1,180. The latest, episode 1180, aired on September 27, 2026, and new episodes are due in 2027. The "
             "count goes up by about 26 a year on the current seasonal schedule."),
            ("How long would it take to watch all of One Piece?",
             "About 472 hours. That is 236 days at two hours a day, or just under 20 days with no breaks at all."),
            ("Where should I start One Piece?",
             "At episode 1. The story is one continuous voyage, and later sagas pay off details from the very first arc."),
        ],
    },
}
