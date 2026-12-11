import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "save_database_url", Path(__file__).parents[1] / "tools/save_database_url.py"
)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

POOLER = "postgresql://postgres.abc:[YOUR-PASSWORD]@aws-1-eu-west-1.pooler.supabase.com:5432/db"


def test_password_is_inserted_and_encoded():
    url = tool.build_url(POOLER, "p@ss/w:rd#1")
    assert url == (
        "postgresql://postgres.abc:p%40ss%2Fw%3Ard%231@aws-1-eu-west-1.pooler.supabase.com:5432/db"
    )


@pytest.mark.parametrize(
    "bad", ["ciao", POOLER.replace("5432", "6543"), POOLER.replace("pooler", "db")]
)
def test_only_the_session_pooler_is_accepted(bad):
    with pytest.raises(ValueError):
        tool.build_url(bad, "x")
