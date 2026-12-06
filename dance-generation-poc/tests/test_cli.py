from main import main


def test_dry_run_does_not_call_generation(monkeypatch, capsys):
    def forbidden(*args, **kwargs):
        raise AssertionError("dry-run made an API call")
    monkeypatch.setattr("main.generate", forbidden)
    assert main(["--experiment", "01", "--dry-run"]) == 0
    output = capsys.readouterr().out
    assert "minimax/h3-max/text-to-video" in output
    assert "Estimated total video cost" in output
