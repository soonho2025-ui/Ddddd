# Reference data from the EBU ADM Renderer

`psp_pvs/*.npz` are the point-source-panner test vectors shipped with the EBU ADM Renderer (`ear` 2.1.0,
`ear/core/test/data/psp_pvs`), the reference implementation of ITU-R BS.2127. They are copied unchanged so that the
native panner in `adm214.py` can be checked without installing `ear`. Licence: `LICENSE_EBU_ADM_RENDERER.txt`
(BSD-3-Clause-Clear, Copyright (c) 2018-2019 EBU ADM Renderer Authors).

`../../adm_data/bs2051_layouts.json` and `bs2094_common.json` were generated from the same package's
`2051_layouts.yaml` and `2094_common_definitions.xml` by `tools/adm_build_data.py`.
