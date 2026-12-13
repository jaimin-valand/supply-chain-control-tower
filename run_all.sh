#!/usr/bin/env bash
# Full rebuild, start to finish.
set -e
python3 src/01_generate_source_data.py
python3 src/02_build_warehouse.py
python3 src/03_build_marts_and_validate.py
python3 src/04_dataset_swap_test.py
python3 src/05_export_for_tableau.py
python3 src/06_build_preview_dashboard.py
echo "done - preview: docs/aquaforce_dashboard_preview.html"
echo "build the workbook on tableau/extracts/"
