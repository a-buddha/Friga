import os

# Headless Qt for any test that does import a Qt module in CI.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
