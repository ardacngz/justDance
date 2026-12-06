def pytest_configure(config):
    config.addinivalue_line("markers", "model: runs the Beat This! model (downloads it on first use)")
