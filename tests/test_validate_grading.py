import csv

import pytest

from scripts.validate_grading import ESSENTIAL, validate


@pytest.fixture
def sheet(tmp_path):
    path = tmp_path / "grading.csv"

    def write(**overrides):
        grade = dict(answer_id="anon", prompt_id="test", prompt=" raw\nprompt ",response=" raw\nresponse ",
                     correctness="2.0", completeness="2", instruction_following="1",
                     critical_error="No", notes="Grader comment")
        grade.update(overrides)
        grade = {k:v for k,v in grade.items() if v is not None}
        with path.open("w",newline="") as f:
            writer = csv.DictWriter(f,fieldnames=list(grade))
            writer.writeheader()
            writer.writerow(grade)
        return path
    return write


@pytest.mark.parametrize("changes,expected",[
    ({ESSENTIAL:"Yes"}, "PASS"), ({ESSENTIAL:"No"}, "FAIL"),
    ({"critical_error":"Yes"}, "FAIL"), ({}, "UNVERIFIED"),
    ({"completeness":""}, "UNVERIFIED"), ({ESSENTIAL:"Yes","notes":""}, "UNVERIFIED"),
    ({"correctness":"1"}, "FAIL"),
])
def test_outcomes(sheet,changes,expected):
    path = sheet(**changes)
    before = path.read_bytes()
    assert validate(path)[0]["outcome"] == expected
    assert path.read_bytes() == before


@pytest.mark.parametrize("changes",[
    {"correctness":"2.5"}, {"correctness":"3"}, {"notes":None},
    {"critical_error":"maybe"}, {"model":"private"},
])
def test_invalid(sheet,changes):
    with pytest.raises(ValueError):
        validate(sheet(**changes))


def test_duplicate(sheet):
    path = sheet()
    with path.open(newline="") as f:
        reader = csv.reader(f)
        header, row = list(reader)
    with path.open("w",newline="") as f:
        csv.writer(f).writerows([header,row,row])
    with pytest.raises(ValueError,match="Duplicate"):
        validate(path)
