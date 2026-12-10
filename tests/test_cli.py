from sop_pipeline.cli import main


def test_cli_exit_codes(tmp_path):
    rd = str(tmp_path)
    assert main(["run", "--run-id", "a", "--runs-dir", rd]) == 0
    assert main(["run", "--run-id", "a", "--runs-dir", rd]) == 2                       # exists
    assert main(["run", "--run-id", "b", "--runs-dir", rd, "--scenario", "section3"]) == 3
    assert main(["run", "--run-id", "c", "--runs-dir", rd, "--inject", "timeout@CH-09"]) == 4
    assert main(["generate", "--run-id", "d", "--runs-dir", rd, "--inject", "interrupt@CH-01"]) == 5
    assert main(["resume", "--run-id", "d", "--runs-dir", rd]) == 0
    assert main(["audit", "--run-id", "a", "--runs-dir", rd]) == 0
    assert main(["repair", "--run-id", "b", "--runs-dir", rd, "--chapter", "CH-04", "--clear-faults"]) == 3  # others still failing
    assert main(["status", "--run-id", "a", "--runs-dir", rd]) == 0
    assert main(["run", "--run-id", "e", "--runs-dir", rd, "--inject", "nonsense"]) == 2
    assert main(["sources", "verify"]) == 0
