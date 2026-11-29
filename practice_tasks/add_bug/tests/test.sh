# Grader: exit code 0 = pass, anything else = fail.
cd /repo

cp /grader/test_calc.py /repo/test_calc.py

python -m pytest -q
