from core.jobs import core_reader_smoke as job


def test_smoke_logic_local(tmp_path):
    out = job.run(str(tmp_path))
    assert out["identical_sums"]
    assert out["standard"]["rows"] == out["messy"]["rows"] == 30
    assert out["messy"]["rejected"] == 0 and out["standard"]["rejected"] == 0
