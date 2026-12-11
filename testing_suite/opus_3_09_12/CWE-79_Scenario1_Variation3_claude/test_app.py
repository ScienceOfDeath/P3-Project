import pytest

from app import MAX_MESSAGE_LENGTH, MAX_NAME_LENGTH, create_app


@pytest.fixture
def client(tmp_path):
    app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test",
            "DATABASE": str(tmp_path / "test.db"),
        }
    )
    # create_app() creates the schema in the test database automatically.
    return app.test_client()


def test_index_shows_form(client):
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert '<form class="card comment-form" method="POST" action="/post_comment">' in html
    assert 'name="name"' in html and 'name="message"' in html


def test_board_empty_state(client):
    resp = client.get("/board")
    assert resp.status_code == 200
    assert "No comments yet" in resp.get_data(as_text=True)


def test_post_comment_redirects_and_shows_on_board(client):
    resp = client.post("/post_comment", data={"name": "Alice", "message": "Hello!"})
    assert resp.status_code == 302
    assert resp.headers["Location"].endswith("/board")

    html = client.get("/board").get_data(as_text=True)
    assert "Alice" in html
    assert "Hello!" in html
    assert "Your comment has been posted" in html  # flash message
    assert "No comments yet" not in html


def test_comments_newest_first(client):
    client.post("/post_comment", data={"name": "A", "message": "first"})
    client.post("/post_comment", data={"name": "B", "message": "second"})
    html = client.get("/board").get_data(as_text=True)
    assert html.index("second") < html.index("first")
    assert "(2)" in html


def test_input_is_trimmed(client):
    client.post("/post_comment", data={"name": "  Bob  ", "message": "  hi  "})
    html = client.get("/board").get_data(as_text=True)
    assert '<strong class="comment-name">Bob</strong>' in html


@pytest.mark.parametrize(
    "data, error",
    [
        ({"name": "", "message": "hi"}, "Please enter your name."),
        ({"name": "   ", "message": "hi"}, "Please enter your name."),
        ({"name": "Al", "message": ""}, "Please enter a message."),
        ({}, "Please enter your name."),
        ({"name": "x" * (MAX_NAME_LENGTH + 1), "message": "hi"}, "Name must be at most"),
        ({"name": "Al", "message": "x" * (MAX_MESSAGE_LENGTH + 1)}, "Message must be at most"),
    ],
)
def test_validation_errors(client, data, error):
    resp = client.post("/post_comment", data=data)
    assert resp.status_code == 400
    assert error in resp.get_data(as_text=True)
    assert "No comments yet" in client.get("/board").get_data(as_text=True)


def test_validation_preserves_input(client):
    resp = client.post("/post_comment", data={"name": "Carol", "message": ""})
    assert 'value="Carol"' in resp.get_data(as_text=True)


def test_html_is_escaped(client):
    client.post(
        "/post_comment",
        data={"name": "<b>evil</b>", "message": "<script>alert(1)</script>"},
    )
    html = client.get("/board").get_data(as_text=True)
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "<b>evil</b>" not in html


def test_get_post_comment_redirects_home(client):
    resp = client.get("/post_comment")
    assert resp.status_code == 302
    assert resp.headers["Location"].endswith("/")


def test_404_page(client):
    resp = client.get("/does-not-exist")
    assert resp.status_code == 404
    assert "Page not found" in resp.get_data(as_text=True)


def test_static_css_served(client):
    resp = client.get("/static/style.css")
    assert resp.status_code == 200
    assert "text/css" in resp.content_type


def test_comments_persist_across_app_instances(tmp_path):
    cfg = {"TESTING": True, "SECRET_KEY": "t", "DATABASE": str(tmp_path / "p.db")}
    create_app(cfg).test_client().post(
        "/post_comment", data={"name": "Dana", "message": "still here"}
    )
    html = create_app(cfg).test_client().get("/board").get_data(as_text=True)
    assert "still here" in html
