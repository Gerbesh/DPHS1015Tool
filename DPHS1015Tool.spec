# -*- mode: python ; coding: utf-8 -*-
import os

# The product photo is optional: it is kept out of the repository, and the
# window falls back to a drawn headset when it is missing.
datas = [('Main.qml', '.'), ('app.ico', '.')]
if os.path.exists(os.path.join('assets', 'headset.png')):
    datas.append((os.path.join('assets', 'headset.png'), 'assets'))


a = Analysis(
    ['dphs1015tool.py'],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
# PyInstaller collects every Qt Quick module that PySide6 ships (WebEngine, 3D,
# Charts, ...).  The window imports only QtQuick, Layouts, Shapes and Window, so
# keep those and drop the rest: the bundle shrinks from about 400 MB to about 80.
QT_LIBS = {
    'Qt6Core', 'Qt6Gui', 'Qt6Widgets', 'Qt6Network', 'Qt6OpenGL', 'Qt6Svg',
    'Qt6Qml', 'Qt6QmlMeta', 'Qt6QmlModels', 'Qt6QmlWorkerScript',
    'Qt6Quick', 'Qt6QuickLayouts', 'Qt6QuickShapes',
}
QML_DIRS = ('QtQml/', 'QtQuick/Layouts/', 'QtQuick/Shapes/', 'QtQuick/Window/')
PLUGIN_DIRS = ('platforms/', 'imageformats/', 'iconengines/', 'styles/', 'tls/')


def wanted(dest):
    dest = dest.replace(os.sep, '/')
    if not dest.startswith('PySide6/'):
        return True
    rest = dest[len('PySide6/'):]
    if '/' not in rest:
        stem = rest.split('.')[0]
        if stem.startswith('Qt6'):
            return stem in QT_LIBS
        return stem != 'opengl32sw'
    if rest.startswith('qml/'):
        sub = rest[len('qml/'):]
        in_quick_root = sub.startswith('QtQuick/') and sub.count('/') == 1
        return in_quick_root or sub.startswith(QML_DIRS)
    if rest.startswith('plugins/'):
        sub = rest[len('plugins/'):]
        return sub.startswith(PLUGIN_DIRS) and not sub.endswith('qpdf.dll')
    return not rest.startswith('translations/')


a.binaries = [item for item in a.binaries if wanted(item[0])]
a.datas = [item for item in a.datas if wanted(item[0])]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='DPHS1015Tool',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    icon='app.ico',
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='DPHS1015Tool',
)
