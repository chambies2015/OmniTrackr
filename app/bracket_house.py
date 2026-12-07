"""The site's own brackets (app/brackets.py): written pages that anyone can vote in, with rounds on fixed dates.

Each entry's ``closes`` lists the last day of each round (a round closes at the end of that day in
California). Entrants are in seed order. ``matches`` holds a note for each first-round matchup, in
bracket order (1 v 16, 8 v 9, 4 v 13, 5 v 12, 2 v 15, 7 v 10, 3 v 14, 6 v 11 for sixteen).

To add another: write it here with its own slug, add the slug to the sitemap (app/routers/seo.py
reads HOUSE) and log it in the changelog. Fix a fact later in corrections_log.py.
"""
from __future__ import annotations

HOUSE = {
    "christmas-movies": {
        "name": "The Christmas movie bracket",
        "kicker": "December 2026",
        "title": "The Christmas movie bracket: sixteen films, one winner by Christmas Eve",
        "description": ("Sixteen Christmas films, from It's a Wonderful Life to Klaus, in a bracket anyone can vote "
                        "in. One round every four days, and the winner is crowned on Christmas Eve."),
        "intro": (
            "Every December the same argument comes back: which Christmas film is the one you'd keep if you could "
            "only watch one? We picked sixteen, seeded them, and put them head to head. You vote on each matchup, "
            "and the film with more votes when the round closes goes through. Nobody needs an account to vote.",
            "The seeding is ours, and it is open to argument. We put films higher when they show up on more of the "
            "lists people make every year and when they still get watched by people who weren't born when they "
            "came out. That is why Home Alone is first and The Polar Express, which half of you love and half of you "
            "find unsettling, is sixteenth.",
        ),
        "closes": ("2026-12-11", "2026-12-15", "2026-12-19", "2026-12-23"),
        "finale": "The winner is named on Christmas Eve, December 24.",
        "entrants": (
            {"title": "Home Alone", "kind": "movie", "year": 1990, "creator": "Chris Columbus",
             "blurb": "Kevin McCallister, eight years old, gets left behind when his family flies to Paris and ends "
                      "up defending the house against two burglars with paint cans, a blowtorch and a tarantula. "
                      "John Hughes wrote it and John Williams wrote the score, and the score does a lot of the work "
                      "in the church scene with the old man next door."},
            {"title": "Elf", "kind": "movie", "year": 2003, "creator": "Jon Favreau",
             "blurb": "Will Ferrell plays Buddy, a human raised by elves at the North Pole, who goes to New York to "
                      "find his father, a children's book publisher played by James Caan. It's a comedy built on "
                      "one joke (a grown man with no idea how the world works) and Ferrell keeps it working for 97 "
                      "minutes. Spaghetti with maple syrup is now a real thing people make."},
            {"title": "It's a Wonderful Life", "kind": "movie", "year": 1946, "creator": "Frank Capra",
             "blurb": "George Bailey (James Stewart) has spent his life giving up what he wanted for his town, and "
                      "on Christmas Eve he decides everyone would be better off without him. An angel named "
                      "Clarence shows him what Bedford Falls looks like if he'd never been born. It lost money on "
                      "release and became a classic through TV reruns in the 1970s."},
            {"title": "The Muppet Christmas Carol", "kind": "movie", "year": 1992, "creator": "Brian Henson",
             "blurb": "Michael Caine plays Scrooge completely straight, as if every other actor weren't made of "
                      "felt, and that is the reason it works. Gonzo narrates as Charles Dickens with Rizzo the rat "
                      "beside him. It follows the book more closely than most live-action versions do."},
            {"title": "National Lampoon's Christmas Vacation", "kind": "movie", "year": 1989,
             "creator": "Jeremiah S. Chechik",
             "blurb": "Clark Griswold (Chevy Chase) wants one perfect family Christmas and gets in-laws, a dried-out "
                      "tree, a squirrel, and Cousin Eddie's RV parked in the driveway. The 25,000 lights on the house "
                      "won't come on until they do, all at once. John Hughes wrote this one too."},
            {"title": "Love Actually", "kind": "movie", "year": 2003, "creator": "Richard Curtis",
             "blurb": "About ten love stories in London in the five weeks before Christmas, loosely tied together. "
                      "Hugh Grant dances round Downing Street, Andrew Lincoln holds up cue cards at a door, and Emma "
                      "Thompson listens to Joni Mitchell in her bedroom in the scene people bring up most. Some of the "
                      "stories have aged better than others, and people argue about which."},
            {"title": "Die Hard", "kind": "movie", "year": 1988, "creator": "John McTiernan",
             "blurb": "A New York cop flies to Los Angeles to see his wife at her office Christmas party, and a group "
                      "of thieves takes the building. It is set on Christmas Eve, it ends with \"Let It Snow\", and "
                      "the writer says it's a Christmas film. Bruce Willis said it wasn't. Alan Rickman, in his "
                      "first film role, plays Hans Gruber."},
            {"title": "A Christmas Story", "kind": "movie", "year": 1983, "creator": "Bob Clark",
             "blurb": "Ralphie wants a Red Ryder BB gun and every adult tells him he'll shoot his eye out. Jean "
                      "Shepherd narrates his own stories about growing up in 1940s Indiana: the leg lamp, the tongue "
                      "on the flagpole, the pink bunny suit. Turner's cable channels have run it for 24 hours "
                      "straight every Christmas since 1997."},
            {"title": "The Nightmare Before Christmas", "kind": "movie", "year": 1993, "creator": "Henry Selick",
             "blurb": "Jack Skellington, the Pumpkin King of Halloween Town, finds Christmas Town and decides to run "
                      "Christmas himself. It is stop-motion, made frame by frame over about three years, with songs "
                      "by Danny Elfman, who also sings Jack. Whether it counts as a Halloween film or a Christmas "
                      "film is half the reason it is in this bracket."},
            {"title": "Klaus", "kind": "movie", "year": 2019, "creator": "Sergio Pablos",
             "blurb": "A spoiled postman is sent to a frozen island town where two families have been feuding for "
                      "generations, and he needs six thousand letters by the end of the year. He finds a woodsman "
                      "who makes toys. It's hand-drawn animation lit to look almost three-dimensional, and it won "
                      "the BAFTA for animated film."},
            {"title": "The Holiday", "kind": "movie", "year": 2006, "creator": "Nancy Meyers",
             "blurb": "Two women with bad years swap houses for Christmas: Kate Winslet goes to a big house in Los "
                      "Angeles, Cameron Diaz to a tiny cottage in Surrey. Jude Law and Jack Black are the love "
                      "interests, but the part people remember is Winslet and Eli Wallach as an old screenwriter "
                      "next door."},
            {"title": "Gremlins", "kind": "movie", "year": 1984, "creator": "Joe Dante",
             "blurb": "A father buys his son a strange little pet for Christmas, with three rules: no bright light, "
                      "no water, and never feed it after midnight. The rules get broken and a small town gets torn "
                      "apart on Christmas Eve. Steven Spielberg was an executive producer, and it is a lot meaner "
                      "than the cute poster suggests."},
            {"title": "Arthur Christmas", "kind": "movie", "year": 2011, "creator": "Sarah Smith",
             "blurb": "Santa's operation now runs like a military mission from a ship the size of a city, and one "
                      "present gets missed. Arthur, Santa's clumsy younger son, sets off with Grandsanta and an old "
                      "sleigh to deliver it before morning. Aardman made it, the studio behind Wallace and Gromit, "
                      "and Bill Nighy voices Grandsanta."},
            {"title": "Miracle on 34th Street", "kind": "movie", "year": 1947, "creator": "George Seaton",
             "blurb": "A man hired as Macy's Santa says he really is Santa Claus, and it ends up in court. Edmund "
                      "Gwenn won an Oscar for playing him, and a young Natalie Wood plays the girl who doesn't "
                      "believe. Fox released it in May and kept Christmas out of the posters."},
            {"title": "Scrooged", "kind": "movie", "year": 1988, "creator": "Richard Donner",
             "blurb": "Bill Murray plays a TV executive putting on a live broadcast of A Christmas Carol while getting "
                      "the Scrooge treatment himself. Carol Kane's Ghost of Christmas Present hits him with a toaster. "
                      "It ends with Murray turning to the camera and getting everyone to sing."},
            {"title": "The Polar Express", "kind": "movie", "year": 2004, "creator": "Robert Zemeckis",
             "blurb": "A boy who has started to doubt Santa gets on a train to the North Pole on Christmas Eve. It was "
                      "made with motion capture, with Tom Hanks playing the conductor, Santa and several others, and "
                      "the faces are the reason some people can't watch it. Based on Chris Van Allsburg's 1985 "
                      "picture book."},
        ),
        "matches": (
            "The favourite against the one people either put on every year or refuse to. Home Alone should win "
            "this, but The Polar Express has a whole generation who saw it in IMAX as kids.",
            "The closest matchup on paper. A Christmas Story is pure December, while Nightmare gets watched in "
            "October too, which might help it or cost it.",
            "Two of the best family films here, one each from the Muppets and Aardman. Michael Caine is hard to "
            "vote against.",
            "One family's Christmas goes wrong because of the relatives, the other's because of a pet. "
            "Gremlins needs everyone who has ever said \"never feed them after midnight\" to show up.",
            "Bill Murray against Will Ferrell, two comedians at their peak doing Christmas. Elf is the favourite, "
            "but Scrooged has its fans.",
            "The fight about whether Die Hard is a Christmas film gets settled here, one way or another. Klaus is "
            "the newest film in the bracket and a lot of people still haven't seen it.",
            "The two oldest films in the bracket, both from the 1940s, both about whether people still believe in "
            "something. It's a Wonderful Life is the heavy favourite.",
            "Two romantic comedies, both set at Christmas and both with someone crossing the Atlantic to "
            "start over. The winner "
            "probably gets Elf or It's a Wonderful Life later on.",
        ),
    },
}
