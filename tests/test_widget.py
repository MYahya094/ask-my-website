"""The widget files and demo page are served with the API base injected."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from ask_my_website.api import create_app
from ask_my_website.config import Settings
from ask_my_website.index import SearchIndex
from ask_my_website.providers import FakeProvider


@pytest.fixture
def client(settings: Settings, sample_index: SearchIndex) -> Iterator[TestClient]:
    app = create_app(settings=settings, provider=FakeProvider(), index=sample_index)
    with TestClient(app) as test_client:
        yield test_client


def test_widget_js_has_base_url_and_business_name_injected(client: TestClient) -> None:
    response = client.get("/widget.js")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/javascript")
    body = response.text
    assert 'var API_BASE = "http://testserver";' in body
    assert 'var BUSINESS_NAME = "Example Bakery";' in body
    assert "__API_BASE__" not in body
    assert "__BUSINESS_NAME__" not in body
    assert '"/api/ask"' in body
    assert "prefers-reduced-motion" not in body, "motion rules live in the CSS file"


def test_widget_js_ignores_forwarded_proto_without_a_proxy(client: TestClient) -> None:
    response = client.get("/widget.js", headers={"X-Forwarded-Proto": "https"})
    assert 'var API_BASE = "http://testserver";' in response.text


def test_widget_js_honours_forwarded_proto_behind_a_proxy(
    make_settings, sample_index: SearchIndex
) -> None:
    settings = make_settings(trusted_proxies=1)
    app = create_app(settings=settings, provider=FakeProvider(), index=sample_index)
    with TestClient(app) as test_client:
        response = test_client.get("/widget.js", headers={"X-Forwarded-Proto": "https"})
    assert 'var API_BASE = "https://testserver";' in response.text


def test_widget_js_escapes_business_name(tmp_path, sample_index: SearchIndex) -> None:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        site_url="https://example.com",
        business_name='Joe\'s "Best" Pies',
        data_dir=tmp_path,
    )
    app = create_app(settings=settings, provider=FakeProvider(), index=sample_index)
    with TestClient(app) as test_client:
        body = test_client.get("/widget.js").text
    assert 'var BUSINESS_NAME = "Joe\'s \\"Best\\" Pies";' in body


def test_widget_css_is_served(client: TestClient) -> None:
    response = client.get("/widget.css")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/css")
    assert ".amw-launcher" in response.text
    assert "prefers-reduced-motion" in response.text
    assert "max-width: 480px" in response.text


def test_demo_page_shows_embed_snippet(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200
    html = response.text
    assert "Example Bakery" in html
    assert '<script src="http://testserver/widget.js" defer></script>' in html
    assert "&lt;script src=&quot;http://testserver/widget.js&quot; defer&gt;" in html
