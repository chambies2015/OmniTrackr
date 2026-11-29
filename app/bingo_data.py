"""The writing for December bingo (/holidays/bingo), one edition per year. The logic is in bingo.py.

Each square:
    key      stable id; stored nowhere except in the card's layout, so renaming one is safe
    short    what the square says on the card itself (two or three words). A word too wide for a square on a
             320px phone ("Recommend", "December", anything of nine letters or more) carries a soft hyphen
             (U+00AD) where it may break; the hyphen shows only when the word is broken there
    label    the square written out, as the page and screen readers give it
    detail   the longer explanation on the page, under "The squares"
    target   how many it takes (1 for most)
    unit     the count's noun for squares with a target above 1, singular and plural
    help     optional (path, link text) for where to do it

How each square is counted lives in bingo.COUNTERS, keyed the same way. A new edition can reuse
any of these keys, or add a counter for a new one.
"""

EDITIONS = {
    2026: {
        "published": "2026-12-01",
        "reviewed": "2026-11-28",
        "search_title": "December bingo 2026: a bingo card for films, TV, books, games and albums",
        "headline": "December bingo",
        "deck": ("Twenty-four squares for the last month of the year, filled in by what you watch, read, play and "
                 "listen to. Five in a row is a bingo. All twenty-five is a full house."),
        "summary": ("A free December bingo card for films, TV, books, games, albums and more. Squares fill in as you "
                    "log what you finish, and friends can race you on their own cards."),
        "card": "A bingo card that fills itself in as you log films, books, games and albums in December.",
        "intro": [
            "Libraries and book clubs have run reading bingo cards for years. This one covers every format OmniTrackr "
            "tracks. Each square asks for one thing in December: finish a film, finish something from before 1990, "
            "open five doors of the advent calendar, log something on Christmas Eve. When the thing is in your "
            "library or journal, the square fills in by itself. There is nothing to tick.",
            "Everyone gets the same 24 squares, shuffled into a different order on each card, so the line you finish "
            "first probably won't be the one a friend finishes first. Squares that ask for a number, like ten "
            "finishes or twelve different days, show how far along you are.",
            "The card counts what you log from December 1 to December 31. Finishes from before December don't count, "
            "but a top nine or an awards ballot you made in November does.",
        ],
        "how": [
            ("Start your card", "Press Start on this page or on your home screen. Your squares are shuffled once "
                                "and stay put for the month."),
            ("Log as you normally would", "Mark things finished, rate them, write a few words, move an episode or "
                                          "chapter on. The card checks your library whenever you open it or your "
                                          "home screen."),
            ("Make a line", "Five in a row across, down or corner to corner is a bingo. The free square in the "
                            "middle counts for every line through it, and the card has twelve lines in all."),
            ("Race your friends", "Friends who start a card see each other's counts and which squares are filled, "
                                  "never the names of the squares or the titles behind them. An invite link makes "
                                  "you friends when the other person signs up."),
            ("Share it", "Post a picture of your card or send a link to it. A shared card shows which squares you "
                         "filled, not what you filled them with."),
        ],
        "faq": [
            ("Do I tick the squares myself?",
             "No. The card reads your library and journal, so a square fills in once the thing it asks for is there. "
             "If you remove a title, a square it filled can empty again."),
            ("When does December start and end?",
             "December 1 to December 31 in UTC, the same as the monthly challenge, so the first and last few hours "
             "can fall on the next or previous day where you live. The Christmas Eve square and the twelve-days "
             "square go by your own time zone."),
            ("What if I can't do one of the squares?",
             "Skip it. A bingo needs five squares in a row, and with twelve lines on the card there is nearly always "
             "a way around a square you don't want. The rarely-used-format square changes to fit you: it asks for "
             "whichever formats you have finished least."),
            ("Can friends see what I've been watching?",
             "No. Friends who play see how many squares and lines you have and which spots on your card are filled. "
             "They don't see what the squares are, and nothing names a title. You can hide your card from friends "
             "altogether."),
            ("Is there a prize?",
             "A badge called Bingo: bronze for your first line, silver for four lines, gold for a full house."),
            ("Does it cost anything?",
             "No. The card comes with a free account, and the page itself can be read without one."),
        ],
        "method": [
            "We picked squares that a person who logs a few things a week could fill most of in a month, with a "
            "handful of harder ones. Every format can fill at least one square, and no square needs a particular "
            "title or a paid service.",
            "Six squares point at other December pages on the site (the advent calendar, the 2027 pledge, the top "
            "nine maker, the awards ballots and the holiday guides) because those are the things people already do "
            "here in December.",
        ],
        # Headings for "The squares", each over the next ``count`` squares in order.
        "groups": [
            ("Six formats", 6),
            ("Six kinds of title", 6),
            ("Six habits", 6),
            ("Words and friends", 2),
            ("December on OmniTrackr", 4),
        ],
        "squares": [
            # Formats
            {"key": "film", "short": "A film", "label": "Finish a film",
             "detail": "Any film you mark as watched in December. A long, quiet evening is a good time for the one "
                       "you kept putting off because of its running time."},
            {"key": "book", "short": "A book", "label": "Finish a book",
             "detail": "A book you finish reading or listening to. Audiobooks count here, so a long drive home for "
                       "the holidays can fill it."},
            {"key": "game", "short": "A game", "label": "Finish a game",
             "detail": "Mark a game as played. A two-hour indie game counts the same as a sixty-hour role-playing "
                       "game."},
            {"key": "series", "short": "A show or anime", "label": "Finish a TV show or an anime",
             "detail": "A whole show, or a season if you track seasons as their own entries. A miniseries is the "
                       "quickest way to fill it."},
            {"key": "album", "short": "A whole album", "label": "Listen to a whole album",
             "detail": "Play one from start to finish and mark it as listened. A Christmas album counts, and so does "
                       "an old favourite."},
            {"key": "stretch", "short": "A format you rarely use", "label": "Finish something in a format you rarely use",
             "detail": "Something in a format where you had finished fewer than three titles before December. If "
                       "you already have three in every format, your least-finished ones count. Your card says "
                       "which formats those are for you."},
            # Kinds of title
            {"key": "new", "short": "From 2026", "label": "Finish something from 2026",
             "detail": "Anything released in 2026, going by the year saved on the title. If you need ideas, the "
                       "best of 2026 page has one list per format.",
             "help": ("/best-of", "The best of 2026")},
            {"key": "old", "short": "From before 1990", "label": "Finish something from before 1990",
             "detail": "Going by the year saved on the title. An old film or album is the quickest way to do it, "
                       "and the Essential 100 lists have plenty of both.",
             "help": ("/essentials", "The Essential 100")},
            {"key": "waiting", "short": "Saved before Decem\u00adber", "label": "Finish something you saved before December",
             "detail": "Something that was already in your library on December 1. The backlog draw on your home "
                       "screen deals you three to choose from.",
             "help": ("/#backlog-draw", "Draw from your backlog")},
            {"key": "holiday", "short": "A holiday pick", "label": "Finish a holiday pick",
             "detail": "A pick from the advent calendar, the Christmas guide or the holiday picks, or any title "
                       "with Christmas, Hanukkah, Santa or another holiday word in its name.",
             "help": ("/holidays", "Holiday picks")},
            {"key": "friend", "short": "A friend's pick", "label": "Finish something a friend recommended",
             "detail": "A title whose \"Why I added it\" note says a friend or someone you know suggested it. You "
                       "can add the note on the finish screen after you finish."},
            {"key": "revisit", "short": "An old favour\u00adite", "label": "Revisit an old favourite",
             "detail": "Log a rewatch, reread or replay in your journal, or finish something again that you had "
                       "finished before."},
            # Habits
            {"key": "double", "short": "Two in one day", "label": "Finish two things in one day",
             "detail": "Two finishes less than 24 hours apart. A film and an album on the same evening will do it."},
            {"key": "ten", "short": "Ten finishes", "label": "Finish ten things", "target": 10, "unit": ("finish", "finishes"),
             "detail": "Ten finishes in December, in any formats. Each title counts once, however many times you "
                       "log it."},
            {"key": "formats", "short": "Three formats", "label": "Finish things in three formats", "target": 3, "unit": ("format", "formats"),
             "detail": "Finishes in three of the nine formats. This is also a step of December's monthly "
                       "challenge, so the two fill up together.",
             "help": ("/challenges/december-2026", "The December challenge")},
            {"key": "days", "short": "Twelve days", "label": "Log something on twelve different days", "target": 12, "unit": ("day", "days"),
             "detail": "Adding a title, finishing one, rating it or moving an episode or chapter on all count for "
                       "the day. Days follow your own time zone."},
            {"key": "eve", "short": "Christ\u00admas Eve or Day", "label": "Log something on Christmas Eve or Day",
             "detail": "Anything you log on December 24 or 25 in your own time zone. This is the one square you "
                       "can't fill early."},
            {"key": "reflect", "short": "Rate three", "label": "Rate or note three finishes", "target": 3, "unit": ("finish", "finishes"),
             "detail": "Give three of your December finishes a rating or a few words on the finish screen."},
            # Words and friends
            {"key": "words", "short": "Fifty words", "label": "Write 50 words about a finish",
             "detail": "For one December finish, its review, the takeaway on the finish screen and any journal "
                       "notes are added together. Fifty words is a short paragraph."},
            {"key": "recommend", "short": "Recom\u00admend one", "label": "Recommend something to a friend",
             "detail": "Send a title to a friend from its page or from your library. They don't need an account "
                       "to open it."},
            # December on OmniTrackr
            {"key": "advent", "short": "Five advent doors", "label": "Open five advent calendar doors", "target": 5, "unit": ("door", "doors"),
             "detail": "A new door opens every morning until Christmas Eve, each with a pick behind it.",
             "help": ("/holidays/advent-calendar", "The advent calendar")},
            {"key": "pledge", "short": "Your 2027 pledge", "label": "Make your 2027 pledge",
             "detail": "Say how many books, films, games and albums you want to finish in 2027. It takes about a "
                       "minute.",
             "help": ("/new-year-challenge/2027#pledge", "The 2027 New Year challenge")},
            {"key": "topnine", "short": "Your top nine", "label": "Make your top nine of 2026",
             "detail": "Nine favourites from the year in a three-by-three grid you can post. One you made in "
                       "November counts.",
             "help": ("/top-nine", "Make your top nine")},
            {"key": "ballot", "short": "An awards ballot", "label": "Fill in an awards ballot",
             "detail": "Pick winners for any show on the awards page. The Game Awards ballot locks when the show "
                       "starts on December 10, and the Grammys ballot stays open until that show on February 7.",
             "help": ("/awards", "Awards ballots")},
        ],
    },
}
