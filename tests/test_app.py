from pathlib import Path
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]


def test_workspace_views_and_reset():
    app = AppTest.from_file(str(ROOT / "src/gui/streamlit_app.py")).run()
    assert not app.exception
    assert app.header[0].value == "Extract documents"
    app.radio[0].set_value("Author blueprint").run()
    assert not app.exception and app.header[0].value == "Author an invoice blueprint"
    app.sidebar.button[0].click().run()
    assert not app.exception
