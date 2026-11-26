import subprocess
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from dash.catalog import Catalog, Hub
from dash.files import PREVIEW_CSP, FilesUnavailableError
from dash.files.api import create_router
from dash.files.client import FilesClient
from dash.files.service import GitReader, allowed_hubs, create_files_service_app


def git(cwd: Path, *args: str) -> str:
    """Run git in `cwd` and return stdout."""
    res = subprocess.run(  # noqa: S603
        ["git", "-C", str(cwd), *args],  # noqa: S607
        check=True,
        capture_output=True,
        text=True,
    )
    return res.stdout.strip()


def make_bare_hub(root: Path, name: str) -> tuple[Path, Path]:
    """Create a working repo and bare hub `<root>/<name>.git` with an initial commit."""
    work = root / f"work-{name}"
    bare = root / f"{name}.git"
    work.mkdir(parents=True)
    git(work, "init", "-q", "-b", "main")
    git(work, "config", "user.name", "tester")
    git(work, "config", "user.email", "tester@example.com")
    (work / "README.md").write_text("# Hello\n")
    git(work, "add", "README.md")
    git(work, "commit", "-qm", "initial commit")
    subprocess.run(  # noqa: S603
        ["git", "clone", "-q", "--bare", str(work), str(bare)],  # noqa: S607
        check=True,
    )
    git(work, "remote", "add", "origin", str(bare))
    return work, bare


def commit_file(work: Path, rel: str, content: bytes | str, message: str) -> str:
    """Write a file in `work`, commit it and push to origin main."""
    target = work / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        target.write_bytes(content)
    else:
        target.write_text(content)
    git(work, "add", "--", rel)
    git(work, "commit", "-qm", message)
    git(work, "push", "-q", "origin", "HEAD:main")
    return git(work, "rev-parse", "HEAD")


def api_client(
    root: Path,
    *,
    catalog: Catalog | None = None,
    max_bytes: int = 10_000_000,
) -> TestClient:
    """Return a TestClient mounted with `/api/files` talking to `GitReader`."""
    reader = GitReader(root, allowed_hubs(catalog or Catalog()), max_bytes=max_bytes)
    app = FastAPI()
    app.include_router(create_router(files=reader, max_bytes=max_bytes))
    return TestClient(app)


def test_lists_builtins_first_and_catalog_hubs_sorted(tmp_path: Path) -> None:
    catalog = Catalog(hubs=[Hub(name="zeta", summary="Z"), Hub(name="alpha", summary="A")])
    client = api_client(tmp_path, catalog=catalog)

    hubs = client.get("/api/files").json()

    assert [(h["name"], h["builtin"]) for h in hubs] == [
        ("artifacts", True),
        ("wiki", True),
        ("alpha", False),
        ("zeta", False),
    ]


def test_returns_503_when_files_service_is_unconfigured() -> None:
    app = FastAPI()
    app.include_router(create_router(files=None))
    client = TestClient(app)

    assert client.get("/api/files").status_code == 503
    assert client.get("/api/files/wiki/tree").status_code == 503


def test_tree_lists_files_dirs_and_symlinks_without_following(tmp_path: Path) -> None:
    work, _ = make_bare_hub(tmp_path, "toolhead")
    commit_file(work, "docs/guide.md", "# Guide\n", "add guide")
    (work / "escape").symlink_to("/etc/passwd")
    git(work, "add", "escape")
    git(work, "commit", "-qm", "add symlink")
    git(work, "push", "-q", "origin", "HEAD:main")

    client = api_client(tmp_path, catalog=Catalog(hubs=[Hub(name="toolhead")]))
    root_tree = client.get("/api/files/toolhead/tree").json()
    by_path = {entry["path"]: entry for entry in root_tree["entries"]}

    assert by_path["README.md"]["type"] == "file"
    assert by_path["docs"]["type"] == "dir"
    assert by_path["escape"]["type"] == "symlink"
    assert client.get("/api/files/toolhead/raw", params={"path": "escape"}).status_code == 404


def test_raw_headers_enforce_attachment_for_html_svg_and_unknown(tmp_path: Path) -> None:
    work, _ = make_bare_hub(tmp_path, "toolhead")
    png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
    pdf_bytes = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n"
    commit_file(work, "render.png", png_bytes, "add png")
    commit_file(work, "spec.pdf", pdf_bytes, "add pdf")
    commit_file(work, "page.html", "<h1>Hi</h1><script>alert(1)</script>", "add html")
    commit_file(work, "diagram.svg", "<svg><script>alert(1)</script></svg>", "add svg")
    commit_file(work, "out.bin", b"\x00\x01\x02", "add bin")
    client = api_client(tmp_path, catalog=Catalog(hubs=[Hub(name="toolhead")]))

    png = client.get("/api/files/toolhead/raw", params={"path": "render.png"})
    assert png.status_code == 200
    assert png.content == png_bytes
    assert png.headers["content-type"] == "image/png"
    assert png.headers["x-content-type-options"] == "nosniff"
    assert png.headers["cache-control"] == "no-store"
    assert png.headers["content-security-policy"] == "default-src 'none'; frame-ancestors 'self'"
    assert "content-disposition" not in png.headers

    pdf = client.get("/api/files/toolhead/raw", params={"path": "spec.pdf"})
    assert pdf.status_code == 200
    assert pdf.headers["content-type"] == "application/pdf"
    assert "content-disposition" not in pdf.headers

    for name, expected_ct in [
        ("page.html", "text/html; charset=utf-8"),
        ("diagram.svg", "image/svg+xml; charset=utf-8"),
        ("out.bin", "application/octet-stream"),
    ]:
        res = client.get("/api/files/toolhead/raw", params={"path": name})
        assert res.status_code == 200
        assert res.headers["content-type"] == expected_ct
        assert res.headers["content-disposition"].startswith("attachment;")
        assert res.headers["x-content-type-options"] == "nosniff"
        assert (
            res.headers["content-security-policy"] == "default-src 'none'; frame-ancestors 'self'"
        )


def test_preview_isolates_html_and_svg_and_rejects_other_types(tmp_path: Path) -> None:
    work, _ = make_bare_hub(tmp_path, "toolhead")
    commit_file(work, "page.html", "<h1>Hi</h1>", "add html")
    commit_file(work, "pic.svg", "<svg></svg>", "add svg")
    commit_file(work, "notes.md", "# Notes", "add md")
    client = api_client(tmp_path, catalog=Catalog(hubs=[Hub(name="toolhead")]))

    for name in ("page.html", "pic.svg"):
        res = client.get("/api/files/toolhead/preview", params={"path": name})
        assert res.status_code == 200
        assert res.headers["content-security-policy"] == PREVIEW_CSP
        assert (
            "sandbox allow-scripts allow-forms allow-downloads;"
            in res.headers["content-security-policy"]
        )
        assert res.headers["x-content-type-options"] == "nosniff"
        assert res.headers["referrer-policy"] == "no-referrer"
        assert res.headers["x-frame-options"] == "SAMEORIGIN"
        assert res.headers["cache-control"] == "no-store"

    assert client.get("/api/files/toolhead/preview", params={"path": "notes.md"}).status_code == 415


def test_security_validation_for_traversal_flags_revs_hubs_and_caps(tmp_path: Path) -> None:
    work, _ = make_bare_hub(tmp_path, "toolhead")
    commit_file(work, "-leading.md", "safe dash file", "add dash file")
    commit_file(work, "big.bin", b"x" * 2048, "add big")
    client = api_client(tmp_path, catalog=Catalog(hubs=[Hub(name="toolhead")]), max_bytes=1024)

    assert client.get("/api/files/unknown/tree").status_code == 404
    for bad_path in ("../../hubs/other.git/config", "/etc/passwd", "a/../b", "a\\b"):
        assert client.get("/api/files/toolhead/raw", params={"path": bad_path}).status_code == 400
    for bad_rev in ("HEAD", "--all", "ABCDEF1", "abc", "main~-1"):
        assert (
            client.get(
                "/api/files/toolhead/raw", params={"path": "README.md", "rev": bad_rev}
            ).status_code
            == 400
        )

    dash_file = client.get("/api/files/toolhead/raw", params={"path": "-leading.md"})
    assert dash_file.status_code == 200
    assert dash_file.text == "safe dash file"

    assert client.get("/api/files/toolhead/raw", params={"path": "big.bin"}).status_code == 413


def test_log_version_anchoring_status_and_diff(tmp_path: Path) -> None:
    work, _ = make_bare_hub(tmp_path, "artifacts")
    c1 = commit_file(
        work, "plan/doc.md", "v1\n", "first\n\nDash-Conversation: c-1\nDash-Message: 7"
    )
    c2 = commit_file(work, "plan/doc.md", "v2\n", "second")
    c3 = commit_file(work, "plan/doc.md", "v3\n", "third")
    commit_file(work, "pic.png", b"\x89PNG\r\n\x1a\n", "png")
    client = api_client(tmp_path)

    full = client.get("/api/files/artifacts/log", params={"path": "plan/doc.md"}).json()
    assert [(e["version"], e["status"], e["summary"], e["rev"]) for e in full] == [
        (3, "modified", "third", c3),
        (2, "modified", "second", c2),
        (1, "added", "first", c1),
    ]
    assert full[-1]["conversation_id"] == "c-1"
    assert full[-1]["message_id"] == 7

    limited = client.get(
        "/api/files/artifacts/log", params={"path": "plan/doc.md", "limit": 2}
    ).json()
    assert [e["version"] for e in limited] == [3, 2]

    diff = client.get(
        "/api/files/artifacts/diff", params={"path": "plan/doc.md", "from": c1, "to": c3}
    )
    assert diff.status_code == 200
    assert "-v1" in diff.json()["diff"]
    assert "+v3" in diff.json()["diff"]

    assert (
        client.get(
            "/api/files/artifacts/diff", params={"path": "pic.png", "from": c1, "to": c3}
        ).status_code
        == 415
    )


async def test_files_client_talks_to_service_over_http(tmp_path: Path) -> None:
    work, _ = make_bare_hub(tmp_path, "wiki")
    commit_file(work, "_index.md", "# Index\n- [[home]]\n", "index")
    commit_file(work, "home.md", "# Home\nLives in Oakland.\n", "home")
    reader = GitReader(tmp_path, allowed_hubs(Catalog()))
    service_app = create_files_service_app(reader)
    client = FilesClient("http://files.test", transport=httpx.ASGITransport(app=service_app))
    try:
        hubs = await client.list_hubs()
        assert [h.name for h in hubs] == ["artifacts", "wiki"]
        summary = await client.wiki_summary()
        assert [(s.name, s.title) for s in summary] == [
            ("README", "Hello"),
            ("_index", "Index"),
            ("home", "Home"),
        ]
        raw = await client.raw("wiki", "home.md")
        assert b"Oakland" in raw.content
    finally:
        await client.close()

    def down(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    broken = FilesClient("http://files.test", transport=httpx.MockTransport(down))
    try:
        with pytest.raises(FilesUnavailableError):
            await broken.list_hubs()
    finally:
        await broken.close()
