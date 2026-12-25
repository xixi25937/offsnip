# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for 时译 v3.0"""

import os
import sys
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

# 项目根目录
PROJ = os.path.abspath('.')

# 收集 rapidocr_onnxruntime 的模型文件和配置
rapidocr_datas = collect_data_files('rapidocr_onnxruntime')
# 确保 onnxruntime 的动态库被收集
onnxrt_datas = collect_data_files('onnxruntime')

datas = [
    # 项目资源
    (os.path.join(PROJ, 'assets'), 'assets'),
    (os.path.join(PROJ, 'data'), 'data'),
] + rapidocr_datas + onnxrt_datas

# 隐藏导入
hiddenimports = [
    'rapidocr_onnxruntime',
    'rapidocr_onnxruntime.utils',
    'rapidocr_onnxruntime.rapid_ocr_api',
    'onnxruntime',
    'onnxruntime.capi',
    'PIL',
    'mss',
    'numpy',
] + collect_submodules('rapidocr_onnxruntime')


a = Analysis(
    [os.path.join(PROJ, 'shiyi', '__main__.py')],
    pathex=[PROJ],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'tests', 'pytest', 'matplotlib', 'tkinter',
        'torch', 'torchvision', 'tensorflow', 'tensorboard',
        'pandas', 'scipy', 'sklearn', 'sympy',
        'IPython', 'jupyter', 'notebook',
        'win32com', 'pythoncom', 'pywintypes',
        'fsspec', 'pyarrow', 'openpyxl', 'xlrd',
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='时译',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    icon=os.path.join(PROJ, 'assets', 'logo.png'),
)
