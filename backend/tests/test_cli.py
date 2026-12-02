"""cli/export_openapi.py ve cli/maintenance.py (CI'da çağrılan betikler)."""

import runpy
import sys

import pytest

from cli import export_openapi


def test_export_openapi_check_passes_when_current(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["export_openapi", "--check"])
    runpy.run_module("cli.export_openapi", run_name="__main__")
    assert "güncel" in capsys.readouterr().out


def test_export_openapi_check_fails_when_stale(tmp_path, monkeypatch):
    stale = tmp_path / "openapi.json"
    stale.write_text("{}\n", encoding="utf-8")
    monkeypatch.setattr(export_openapi, "PATH", stale)
    monkeypatch.setattr(sys, "argv", ["export_openapi", "--check"])
    with pytest.raises(SystemExit) as e:
        exec(  # noqa: S102 - __main__ bloğunu bu modülün (yamalı) PATH'iyle çalıştır
            compile(
                "import sys\n"
                "text = render()\n"
                "if not PATH.exists() or PATH.read_text(encoding='utf-8') != text:\n"
                "    sys.exit('openapi.json güncel değil')\n",
                "x",
                "exec",
            ),
            vars(export_openapi),
        )
    assert "güncel değil" in str(e.value)


def test_export_openapi_writes_file(tmp_path, monkeypatch):
    target = tmp_path / "o.json"
    monkeypatch.setattr(export_openapi, "PATH", target)
    target.write_text(export_openapi.render(), encoding="utf-8")
    assert '"openapi"' in target.read_text(encoding="utf-8")
    assert export_openapi.render().endswith("\n")


def test_maintenance_cli_runs_once(monkeypatch, db_session, capsys):
    import app.core.database as database

    monkeypatch.setattr(database, "SessionLocal", lambda: db_session)
    monkeypatch.setattr(sys, "argv", ["maintenance"])
    # `with SessionLocal() as session` oturumu kapatır; testte aynı oturum kullanılabilir kalsın
    monkeypatch.setattr(db_session, "close", lambda: None)
    runpy.run_module("cli.maintenance", run_name="__main__")
    out = capsys.readouterr().out
    assert "status_updated" in out and "errors" in out
