import pandas as pd
import json

from pathlib import Path
from django.utils import timezone
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_http_methods
from django.http import FileResponse, HttpResponseNotFound, JsonResponse

from .scripts.utils import (
  excel_styler,
  generate_bulk_expenditures,
  result_calculation,
  final_touches,
  summary_report,
)

SESSION_REPORT_KEY = 'last_expenditure_report'
SESSION_EXAMPLE_KEY = 'last_expenditure_example'

@require_http_methods(['GET','POST'])
def expenditures_view(request):
    if request.method == 'GET':
        return render(
            request,
            'exceler_generate_data.html',
            {
                'example': request.session.get(SESSION_EXAMPLE_KEY),
                'report_ready': bool(request.session.get(SESSION_REPORT_KEY)),
            },
            )

    base_data_path = (
        Path(__file__).resolve().parent / 'scripts' / 'text' / 'randomizer.csv'
    )
    base_data = pd.read_csv(base_data_path)
    month = timezone.localdate().month

    reports = generate_bulk_expenditures(month, base_data)
    example = reports[f'report_{month}'].copy()
    results = result_calculation(reports, month)
    results = final_touches(results)

    # Save the complete results on the session.
    request.session[SESSION_REPORT_KEY] = {
        'columns': list(results.columns),
        'rows': json.loads(results.to_json(orient='records')),
    }

    example_report = {
        'columns': list(example.columns),
        'rows': json.loads(example.to_json(orient='records')),
    }
    request.session[SESSION_EXAMPLE_KEY] = example_report

    # Return only one Json report for visualization on the rendered web page (HTML Template).
    return JsonResponse(example_report)


@require_GET
def download_expenditure_report(request):
    report = request.session.get(SESSION_REPORT_KEY)
    if not report:
        return HttpResponseNotFound('Generate a report before downloading it.')

    results = pd.DataFrame(report['rows'], columns=report['columns'])
    results = results.drop(columns=['group_key'], errors='ignore')
    summary = summary_report(results)
    workbook = excel_styler(results, summary_dataframe=summary)

    return FileResponse(
        workbook,
        as_attachment=True,
        filename='expenditure-report.xlsx',
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
