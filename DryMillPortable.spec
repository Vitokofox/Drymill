# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['src\\backend\\main.py'],
    pathex=['.'],
    binaries=[],
    datas=[('portable_v0/_staging_frontend', 'src/frontend'), ('data', 'data'), ('escuadria_potential.json', '.'), ('potenciales_lugloader.json', '.'), ('kpi_model.json', '.')],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='DryMillPortable',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=True,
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
    name='DryMillPortable',
)
