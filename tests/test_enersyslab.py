from importlib.metadata import version
from importlib.resources import files


def test_installed_package() -> None:
    """The distribution is installed and includes its typing marker."""
    assert version("enersyslab") == "0.1.0"
    assert files("enersyslab").joinpath("py.typed").is_file()
