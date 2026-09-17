import pytest
from django.test import override_settings

from cobrands.registry import get_cobrand
from cobrands.testing import TestCobrand


@pytest.fixture(autouse=True)
def cobrand(request):
    """
    Sets the Cobrand instance to plug into get_cobrand() based on the class
    specified in the 'closest' pytest marker, defaulting to TestCobrand.

    For example:

    def test_1():
        get_cobrand()  # returns a TestCobrand
        ...

    @pytest.mark.cobrand.with_args(MyTestCobrandSubclass)
    def test_2():
       get_cobrand()  # returns a MyTestCobrandSubclass
        ...

    pytestmark = pytest.mark.cobrand.with_args(MyOtherTestCobrandSubclass)

    def test_3():
       get_cobrand()  # returns a MyOtherTestCobrandSubclass
        ...

    """
    marker = request.node.get_closest_marker("cobrand")
    cls = marker.args[0] if marker else TestCobrand
    path = f"{cls.__module__}.{cls.__name__}"

    with override_settings(COBRAND_CLASS=path):
        yield get_cobrand()
