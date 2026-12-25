# Top8000 Ramachandran Reference Distributions — Attribution & License

## Attribution

The six `rama8000-*.data` Ramachandran probability/percentile contour grids in this
directory originate from the **Richardson Lab at Duke University** (David C. Richardson,
Jane S. Richardson, Christopher J. Williams, Bradley J. Hintze, and contributors):

- **Dataset:** Top8000 Ramachandran Percentage Contour Grids (`70% homology filter, B < 30`)
- **Upstream Repository:** https://github.com/rlabduke/reference_data/tree/7b0c33dd2885380f44c49ede639d84d5e87abad9/Top8000/Top8000_ramachandran_pct_contour_grids
- **License:** Creative Commons Attribution 4.0 International (**CC BY 4.0**)
- **License Text:** https://creativecommons.org/licenses/by/4.0/

## Primary Scientific Citations

1. Williams CJ, Headd JJ, Moriarty NW, Prisant MG, Videau LL, Deis LN, Verma V,
   Keedy DA, Hintze BJ, Chen VB, Jain S, Lewis SM, Arendall WB 3rd, Snoeyink J,
   Adams PD, Lovell SC, Richardson JS, Richardson DC. *MolProbity: More and better
   reference data for improved all-atom structure validation.* **Protein Science**
   27(1):293–315 (2018). https://doi.org/10.1002/pro.3330
2. Lovell SC, Davis IW, Arendall WB 3rd, de Bakker PIW, Word JM, Prisant MG,
   Richardson JS, Richardson DC. *Structure validation by Cα geometry: φ,ψ and Cβ
   deviation.* **Proteins** 50(3):437–450 (2003). https://doi.org/10.1002/prot.10286

## Statement of Non-Modification & SHA-256 Checksums

In accordance with CC BY 4.0 Section 3(a), the six reference data files are bundled
**unmodified** for offline runtime use in Eumbra:

| File | Residue Class | Allowed / Favored | SHA-256 |
|---|---|---:|---|
| `rama8000-general-noGPIVpreP.data` | General | `0.0005` / `0.02` | `ccdbc6a201ca2510119e77b0dd169ca2cdea7f2c9ed348555a3b1129f8c2b00a` |
| `rama8000-gly-sym.data` | Glycine | `0.0010` / `0.02` | `89c75a5ac036ff3309c51b46a2412f30137827abaff4606209ed41e04fcba637` |
| `rama8000-transpro.data` | Trans-Proline | `0.0010` / `0.02` | `092b4c0bcd2fe846a063000c83d13cbe62ff43b2dafd67ecb8a47042cce747ec` |
| `rama8000-cispro.data` | Cis-Proline | `0.0020` / `0.02` | `143a3004668baefaf6749bd9c2acbe829d3b1a93059c74ba766b04f1e00f43ab` |
| `rama8000-prepro-noGP.data` | Pre-Proline | `0.0010` / `0.02` | `1cc10b92911d47ca775f0a8131a029b42634dbe26364cece4cfdc8c85b9c3fab` |
| `rama8000-ileval-nopreP.data` | Isoleucine / Valine | `0.0010` / `0.02` | `567e1318128a50b8f44362427bf717d564749936d22d5dbfd34e5b0c17819276` |

Eumbra's interpolation, residue-class assignment, and `Favored` / `Allowed` / `Outlier`
classification code in `backend/core/plots.py` is independent software of the Eumbra
project and does not imply endorsement by the Richardson Lab, MolProbity, or cctbx.

Copyright (c) 2016-2026 David C. Richardson, Jane S. Richardson, and contributors.
[Full CC BY 4.0 license text](https://creativecommons.org/licenses/by/4.0/legalcode).
