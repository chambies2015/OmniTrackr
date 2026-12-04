"""Dec 4 2026: Goodreads series notes, original years and audiobooks from book exports."""
from app import models
from app.import_studio import _plain_book_title, parse_csv


def upload(name, content):
    return {"file": (name, content.encode("utf-8"), "text/csv")}


GOODREADS = (
    "Book Id,Title,Author,Author l-f,My Rating,Binding,Year Published,Original Publication Year,Exclusive Shelf,My Review\n"
    '1,"The Way of Kings (The Stormlight Archive, #1)",Brandon Sanderson,"Sanderson, Brandon",5,Audible Audio,2010,2010,read,\n'
    "2,Pride and Prejudice,Jane Austen,\"Austen, Jane\",4,Paperback,2003,1813,read,\n"
    "3,(500) Days of Summer,Scott Neustadter,,0,Paperback,2009,,to-read,\n"
    '4,"Mistborn: The Final Empire (Mistborn, #1)",Brandon Sanderson,,4,Mass Market Paperback,2006,,read,\n'
)

STORYGRAPH = (
    "Title,Authors,Contributors,ISBN/UID,Format,Read Status,Star Rating,Review\n"
    "Project Hail Mary,Andy Weir,,1,audio,read,4.5,Rocky!\n"
    "Piranesi,Susanna Clarke,,2,paperback,read,4.25,\n"
)


def test_series_notes_come_off_but_other_brackets_stay():
    assert _plain_book_title("The Name of the Wind (The Kingkiller Chronicle, #1)") == "The Name of the Wind"
    assert _plain_book_title("Guards! Guards! (Discworld, #8; City Watch, #1)") == "Guards! Guards!"
    assert _plain_book_title("Harry Potter Boxset (Harry Potter, #1-7)") == "Harry Potter Boxset"
    assert _plain_book_title("(500) Days of Summer") == "(500) Days of Summer"
    assert _plain_book_title("Dune (Deluxe Edition)") == "Dune (Deluxe Edition)"
    assert _plain_book_title("(Series, #1)") == "(Series, #1)"


def test_goodreads_rows_get_plain_titles_original_years_and_audiobooks():
    source, rows = parse_csv(GOODREADS.encode())
    assert source == "goodreads"
    kings, pride, summer, mistborn = rows
    assert kings.category == "audiobooks"
    assert kings.data["title"] == "The Way of Kings"
    assert kings.data["author"] == "Brandon Sanderson"
    assert kings.data["listened"] is True and kings.data["rating"] == 10
    assert "read" not in kings.data
    assert pride.category == "books" and pride.data["year"] == 1813
    assert summer.data["title"] == "(500) Days of Summer" and summer.data["year"] == 2009
    assert mistborn.category == "books" and mistborn.data["title"] == "Mistborn: The Final Empire"


def test_a_mapped_title_column_is_left_exactly_as_chosen():
    content = 'Title,Author,Exclusive Shelf\n"Elantris (Elantris, #1)",Brandon Sanderson,read\n'
    _, rows = parse_csv(content.encode(), "goodreads", column_mapping={"title": "Title"})
    assert rows[0].data["title"] == "Elantris (Elantris, #1)"


def test_storygraph_audio_rows_go_on_audiobooks():
    _, rows = parse_csv(STORYGRAPH.encode())
    hail_mary, piranesi = rows
    assert hail_mary.category == "audiobooks"
    assert hail_mary.data["rating"] == 9 and hail_mary.data["listened"] is True
    assert hail_mary.data["review"] == "Rocky!" and hail_mary.data["year"] is None
    assert piranesi.category == "books"


def test_books_imported_the_old_way_are_not_added_again(authenticated_client, db_session):
    user = db_session.query(models.User).filter(models.User.id == 1).first() or db_session.query(models.User).first()
    # What the import saved before Dec 4: series in the title, audiobooks on Books.
    db_session.add_all([
        models.Book(title="The Way of Kings (The Stormlight Archive, #1)", author="Brandon Sanderson", year=2010, read=True, user_id=user.id),
        models.Book(title="Mistborn: The Final Empire (Mistborn, #1)", author="Brandon Sanderson", year=2006, read=True, user_id=user.id),
        models.Book(title="Project Hail Mary", author="Andy Weir", year=0, read=True, user_id=user.id),
    ])
    db_session.commit()
    preview = authenticated_client.post("/import-studio/preview/", files=upload("goodreads.csv", GOODREADS), data={"source": "auto"}).json()
    by_title = {row["title"]: row["status"] for row in preview["preview"]}
    assert by_title["The Way of Kings"] == "duplicate"
    assert by_title["Mistborn: The Final Empire"] == "duplicate"
    assert by_title["Pride and Prejudice"] == "ready"
    story = authenticated_client.post("/import-studio/preview/", files=upload("storygraph.csv", STORYGRAPH), data={"source": "auto"}).json()
    by_title = {row["title"]: row["status"] for row in story["preview"]}
    assert by_title["Project Hail Mary"] == "duplicate"
    assert by_title["Piranesi"] == "ready"
    # Old entries are never renamed.
    assert db_session.query(models.Book).filter_by(title="The Way of Kings (The Stormlight Archive, #1)").count() == 1


def test_audiobooks_apply_to_the_audiobooks_shelf(authenticated_client, db_session):
    preview = authenticated_client.post("/import-studio/preview/", files=upload("storygraph.csv", STORYGRAPH), data={"source": "auto"}).json()
    applied = authenticated_client.post(
        "/import-studio/apply/", files=upload("storygraph.csv", STORYGRAPH),
        data={"source": "auto", "fingerprint_confirmation": preview["fingerprint"]},
    )
    assert applied.status_code == 200
    assert applied.json()["by_category"]["audiobooks"] == 1
    assert applied.json()["by_category"]["books"] == 1
    book = db_session.query(models.Audiobook).filter_by(title="Project Hail Mary").one()
    assert book.listened is True and book.rating == 9


def test_paperback_and_audio_copies_in_one_file_both_import(authenticated_client):
    content = (
        "Title,Authors,Format,Read Status,Star Rating\n"
        "Dune,Frank Herbert,paperback,read,5\n"
        "Dune,Frank Herbert,audio,read,4\n"
    )
    preview = authenticated_client.post("/import-studio/preview/", files=upload("sg.csv", content), data={"source": "auto"}).json()
    assert [row["status"] for row in preview["preview"]] == ["ready", "ready"]
