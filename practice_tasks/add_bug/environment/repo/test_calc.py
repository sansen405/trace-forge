from calc import add, multiply

def test_add():
    assert add(2,2) == 4
    assert add(-1,1) == 0

def test_multiply():
    assert multiply(3,4) == 12