"""The name that every saved forecast carries for the code that made it."""

from archer import version


def test_any_change_to_the_code_or_a_package_gives_another_name(tmp_path, monkeypatch):
    (tmp_path / "version.py").write_text("")
    (tmp_path / "inner").mkdir()
    (tmp_path / "inner" / "a.py").write_text("A = 1\n")
    monkeypatch.setattr(version, "__file__", str(tmp_path / "version.py"))
    packages = {"pydantic": "1", "pandas": "1", "pandas-market-calendars": "1"}
    monkeypatch.setattr(version, "version", packages.__getitem__)
    names = [version.code_sha256()]
    assert version.code_sha256() == names[0]
    (tmp_path / "notes.txt").write_text("not code")
    assert version.code_sha256() == names[0]
    (tmp_path / "b.py").write_text("")
    names.append(version.code_sha256())
    (tmp_path / "inner" / "a.py").write_text("A = 2\n")
    names.append(version.code_sha256())
    for package in packages.copy():
        packages[package] = "2"
        names.append(version.code_sha256())
    monkeypatch.setattr(version.platform, "python_version", lambda: "0")
    names.append(version.code_sha256())
    assert len(set(names)) == len(names) == 7
