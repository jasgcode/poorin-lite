"""Dated dev versions and their claims (repro.experiment.dev_versions)."""

import threading
from datetime import date
from pathlib import Path

import pytest

from repro.execution.artifact import ArtifactRecord, write_record
from repro.execution.step_status import STATUS_SUCCESS, StatusFile
from repro.experiment.dev_versions import CLAIMS_DIR, claim_dev_version, dev_label, next_dev_version
from repro.experiment.run_refs import DevVersion

TODAY = date(2026, 12, 8)


@pytest.fixture
def prefix(tmp_path) -> str:
    return str(tmp_path / "prefix")


def _output(prefix: str, name: str, version: str) -> None:
    path = Path(prefix) / name / version
    path.mkdir(parents=True)
    write_record(ArtifactRecord(name=name, version=version, output_path=str(path)))
    StatusFile(str(path)).write_status(STATUS_SUCCESS)


def test_the_first_run_of_a_day_has_no_count(prefix):
    assert claim_dev_version(prefix, None, TODAY) == "2026-12-08-dev"


def test_the_second_claim_takes_count_two(prefix):
    claim_dev_version(prefix, None, TODAY)
    assert claim_dev_version(prefix, None, TODAY) == "2026-12-08-2-dev"


def test_a_label_prefixes_the_date_and_counts_on_its_own(prefix):
    claim_dev_version(prefix, None, TODAY)
    assert claim_dev_version(prefix, "probe", TODAY) == "probe-2026-12-08-dev"


def test_an_existing_output_without_a_claim_is_skipped(prefix):
    _output(prefix, "users/ana/toy/train", "2026-12-08-dev")
    assert claim_dev_version(prefix, None, TODAY) == "2026-12-08-2-dev"


def test_concurrent_claims_get_distinct_versions(prefix):
    barrier = threading.Barrier(8)
    claimed: list[str] = []

    def claim() -> None:
        barrier.wait()
        claimed.append(claim_dev_version(prefix, None, TODAY))

    threads = [threading.Thread(target=claim) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(set(claimed)) == 8


def test_the_next_version_is_not_claimed(prefix):
    assert next_dev_version(prefix, None, TODAY) == "2026-12-08-dev"
    assert next_dev_version(prefix, None, TODAY) == "2026-12-08-dev"
    assert not (Path(prefix) / CLAIMS_DIR).exists()


def test_dev_label_reads_the_label_of_a_mutable_version():
    assert dev_label("dev") is None
    assert dev_label("probe-dev") == "probe"


@pytest.mark.parametrize(
    "version", ["2026-12-08-dev", "2026-12-08-2-dev", "probe-2026-12-08-dev", "a-b-2026-12-08-12-dev"]
)
def test_a_dev_version_round_trips(version):
    parsed = DevVersion.parse(version)
    assert parsed is not None and str(parsed) == version


def test_a_label_that_ends_in_digits_parses():
    assert DevVersion.parse("probe2-2026-12-08-3-dev") == DevVersion("probe2", TODAY, 3)


@pytest.mark.parametrize(
    "version",
    ["20261208-061927-937b-dev", "2026-12-08-1-dev", "2026-13-40-dev", "dev", "2026.12.08", "probe-dev"],
)
def test_other_versions_are_not_dev_versions(version):
    assert DevVersion.parse(version) is None


def test_the_short_form_drops_dev():
    assert DevVersion("probe", TODAY, 2).short == "probe-2026-12-08-2"


def test_a_half_written_record_does_not_stop_a_claim(prefix):
    path = Path(prefix) / "other" / "2026.12.01"
    path.mkdir(parents=True)
    (path / ".artifact.json").write_text('{"name": ')
    StatusFile(str(path)).write_status(STATUS_SUCCESS)
    assert claim_dev_version(prefix, None, TODAY) == "2026-12-08-dev"


def test_two_users_never_share_a_version(prefix):
    # A shared dataset name is not namespaced per user, so two users' launches must not share one.
    assert claim_dev_version(prefix, None, TODAY) != claim_dev_version(prefix, None, TODAY)
