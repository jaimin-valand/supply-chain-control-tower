@echo off
REM Full rebuild on Windows.
python src\01_generate_source_data.py || exit /b 1
python src\02_build_warehouse.py || exit /b 1
python src\03_build_marts_and_validate.py || exit /b 1
python src\04_dataset_swap_test.py || exit /b 1
python src\05_export_for_tableau.py || exit /b 1
python src\06_build_preview_dashboard.py || exit /b 1
echo.
echo Done. Preview: docs\aquaforce_dashboard_preview.html
echo Build the Tableau workbook on tableau\extracts\
pause
