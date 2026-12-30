"""Runs before PyInstaller's own hook for PyQt6, which replaces these variables for the window of Eumbra.

Keeps the user's values under the name that PyInstaller uses for LD_LIBRARY_PATH. backend/platform_support.py,
external_environment, gives them back to programs that are not part of the package.
"""


def _keep_users_values():
    import os
    import sys

    for name in ("QT_PLUGIN_PATH", "QML2_IMPORT_PATH"):
        value = os.environ.get(name)
        if value is not None and not value.startswith(sys._MEIPASS):  # a worker process gets the replaced values
            os.environ[f"{name}_ORIG"] = value


_keep_users_values()
del _keep_users_values
