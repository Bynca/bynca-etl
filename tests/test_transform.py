from datetime import date

from etl.contracts import RawItem
from etl.domain.transform import transform_items


def test_transform_normalizes_deduplicates_and_flags_2_2():
    items = [
        RawItem(
            source="fixture",
            ticker="egm1",
            published_at=date(2026, 12, 4),
            raw_title="  Avviso   Price Sensitive  ",
            raw_code="2.2",
        ),
        RawItem(
            source="fixture",
            ticker="EGM1",
            published_at=date(2026, 12, 4),
            raw_title="avviso price sensitive",
            raw_code="2.2",
        ),
        RawItem(
            source="fixture",
            ticker="EGM2",
            published_at=date(2026, 12, 4),
            raw_title="Altro comunicato",
            raw_code="1.1",
        ),
    ]

    result = transform_items(items)

    assert len(result) == 2
    assert result[0].ticker == "EGM1"
    assert result[0].normalized_title == "avviso price sensitive"
    assert result[0].is_price_sensitive is True
    assert result[1].is_price_sensitive is False
