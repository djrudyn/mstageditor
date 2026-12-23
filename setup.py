# Build a macOS .app:  python setup.py py2app
from setuptools import setup
setup(app=["app.py"], name="Tagger", py_modules=["tagcore"],
      options={"py2app": {"argv_emulation": False, "packages": ["mutagen", "PySide6"],
               "plist": {"CFBundleName": "Tagger", "CFBundleIdentifier": "org.example.tagger",
                         "CFBundleShortVersionString": "0.2.0", "NSHighResolutionCapable": True}}},
      setup_requires=["py2app"])
