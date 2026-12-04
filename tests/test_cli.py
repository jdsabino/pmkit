from pmkit.cli import main


def test_no_command_prints_help(capsys):
    assert main([]) == 0
    assert "validate" in capsys.readouterr().out


def test_unimplemented_command_exits_nonzero():
    assert main(["validate"]) == 2
