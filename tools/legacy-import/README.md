# Legacy import converters

`convert_agg_casa.py` turns the legacy **AGG_CASA** workbook (one sheet per aggregation site, AGG/ITN blocks side by side)
into a workbook that NOC-STE's **Legacy Data Transition** screen imports directly: numbered sheets
(`1_sites` … `8_services`) plus a `READ ME` and an `Issues` sheet listing every data problem found.

```bash
pip install openpyxl
python3 tools/legacy-import/convert_agg_casa.py AGG_CASA.xlsx NOC-STE_import_AGG_CASA.xlsx
```

Import the numbered sheets in order. Before `6_vlans`, create the VLAN scopes named after the PEs
(`PE8CA-AN-ASR9910`, `PE9CA-NU-ASR9910`, type PE).

Spreadsheets are git-ignored on purpose: they contain customer names and numbers.
