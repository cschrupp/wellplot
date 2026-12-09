"""Report fields render the authoritative saved literal before source metadata."""

from wellplot.model import WellDataset
from wellplot.model.document import ReportValueSpec
from wellplot.renderers.matplotlib import MatplotlibRenderer


def test_report_value_precedence() -> None:
    """A saved literal takes precedence over metadata and the fallback."""
    dataset = WellDataset("test", well_metadata={"WELL": "Source well"})
    renderer = MatplotlibRenderer()
    assert (
        renderer._resolve_report_value(
            ReportValueSpec(value="Authored well", source_key="WELL"), dataset
        )
        == "Authored well"
    )
    assert renderer._resolve_report_value(ReportValueSpec(source_key="WELL"), dataset) == (
        "Source well"
    )
    assert (
        renderer._resolve_report_value(
            ReportValueSpec(source_key="MISSING", default="Unknown"), dataset
        )
        == "Unknown"
    )
