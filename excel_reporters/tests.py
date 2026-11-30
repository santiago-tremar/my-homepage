from io import BytesIO
from datetime import date
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import numpy as np
import pandas as pd
from openpyxl import load_workbook
from django.test import TestCase
from django.urls import reverse

from excel_reporters.scripts import utils


class ReportUtilitiesTests(TestCase):
    def setUp(self):
        self.base_data = pd.DataFrame(
            {
                "account": [
                    "100-000-000",
                    "100-001-000",
                    "100-002-000",
                    "200-000-000",
                    "200-001-000",
                ],
                "name": [
                    "OPERATING EXPENDITURES",
                    "Payroll",
                    "Supplies",
                    "CAPITAL EXPENDITURES",
                    "Equipment",
                ],
                "annual": [np.nan, 1200, 600, np.nan, 2400],
                "monthly": [np.nan, 100, 50, np.nan, 200],
            }
        )
        self.individual_reports = {
            "report_1": self.base_data.assign(
                exercised_this_month=[np.nan, 80, 40, np.nan, 180]
            ),
            "report_2": self.base_data.assign(
                exercised_this_month=[np.nan, 90, 60, np.nan, 120]
            ),
        }

    def make_result(self):
        reports = {
            name: report.copy(deep=True)
            for name, report in self.individual_reports.items()
        }
        return utils.result_calculation(reports, month=2)

    def test_generate_single_expenditures_adds_deterministic_monthly_amounts(self):
        random_values = np.array([0.1, 0.25, 0.75, 0.2, 0.5])
        rng = Mock()
        rng.uniform.return_value = random_values

        with patch.object(utils.np.random, "default_rng", return_value=rng):
            result = utils.generate_single_expenditures(self.base_data.copy())

        expected = (
            pd.to_numeric(self.base_data["monthly"], errors="coerce")
            * random_values
        ).rename("exercised_this_month")
        pd.testing.assert_series_equal(result["exercised_this_month"], expected)

    def test_generate_bulk_expenditures_returns_independent_monthly_reports(self):
        random_values = [
            np.array([0.1, 0.2, 0.3, 0.4, 0.5]),
            np.array([0.5, 0.4, 0.3, 0.2, 0.1]),
        ]
        rngs = [Mock(), Mock()]
        for rng, values in zip(rngs, random_values):
            rng.uniform.return_value = values

        with patch.object(
            utils.np.random, "default_rng", side_effect=rngs
        ) as default_rng:
            reports = utils.generate_bulk_expenditures(2, self.base_data)

        self.assertEqual(list(reports), ["report_1", "report_2"])
        self.assertIsNot(reports["report_1"], reports["report_2"])
        self.assertEqual(default_rng.call_count, 2)
        self.assertNotIn("exercised_this_month", self.base_data.columns)
        for index, name in enumerate(reports):
            expected = (
                self.base_data["monthly"] * random_values[index]
            ).rename("exercised_this_month")
            pd.testing.assert_series_equal(
                reports[name]["exercised_this_month"], expected
            )

    def test_result_calculation_computes_current_month_and_ytd_values(self):
        result = self.make_result()
        payroll = result.loc[result["Account Code"] == "100-001-000"].iloc[0]
        supplies = result.loc[result["Account Code"] == "100-002-000"].iloc[0]

        self.assertEqual(payroll["Current-Month Actual Expenditures"], 90)
        self.assertAlmostEqual(payroll["Current-Month Budget Utilization (%)"], 0.9)
        self.assertEqual(payroll["YTD Actual Expenditures"], 170)
        self.assertEqual(payroll["Remaining Annual Budget"], 1030)
        self.assertAlmostEqual(
            payroll["YTD Expenditures as % of Annual Budget"], 170 / 1200
        )

        self.assertAlmostEqual(supplies["Current-Month Budget Utilization (%)"], 1.2)
        self.assertEqual(supplies["YTD Actual Expenditures"], 100)

    def test_final_touches_adds_category_subtotals(self):
        final_report = utils.final_touches(self.make_result())
        subtotals = final_report.loc[
            final_report["Account Description"] == "SUBTOTAL"
        ]

        self.assertEqual(len(subtotals), 2)
        operating_subtotal = subtotals.iloc[0]
        self.assertEqual(operating_subtotal["Approved Annual Budget"], 1800)
        self.assertEqual(operating_subtotal["YTD Actual Expenditures"], 270)
        self.assertAlmostEqual(
            operating_subtotal["YTD Expenditures as % of Annual Budget"], 0.15
        )

    def test_summary_report_groups_accounts_and_adds_grand_total(self):
        summary = utils.summary_report(self.make_result())
        payroll = summary.loc[summary["Account Description"] == "Payroll"].iloc[0]
        grand_total = summary.loc[
            summary["Account Description"] == "GRAND TOTAL"
        ].iloc[0]

        self.assertEqual(payroll["YTD Actual Expenditures"], 170)
        self.assertAlmostEqual(
            payroll["YTD Expenditures as % of Annual Budget"], 170 / 1200
        )
        self.assertEqual(payroll["Remaining Annual Budget"], 1030)
        self.assertEqual(grand_total["Approved Annual Budget"], 4200)
        self.assertEqual(grand_total["YTD Actual Expenditures"], 570)

    def test_summary_report_excludes_subtotals_and_account_code_headers(self):
        report = pd.DataFrame(
            [
                {
                    "Account Code": "100-000-000",
                    "Account Description": "OPERATING EXPENDITURES",
                    "Approved Annual Budget": np.nan,
                    "Monthly Budget Allocation": np.nan,
                    "Current-Month Actual Expenditures": np.nan,
                    "Current-Month Budget Utilization (%)": np.nan,
                    "YTD Actual Expenditures": np.nan,
                    "Remaining Annual Budget": np.nan,
                    "YTD Expenditures as % of Annual Budget": np.nan,
                },
                {
                    "Account Code": "100-001-000",
                    "Account Description": "Payroll",
                    "Approved Annual Budget": 1000,
                    "Monthly Budget Allocation": 100,
                    "Current-Month Actual Expenditures": 25,
                    "Current-Month Budget Utilization (%)": 0.25,
                    "YTD Actual Expenditures": 25,
                    "Remaining Annual Budget": 975,
                    "YTD Expenditures as % of Annual Budget": 0.025,
                },
                {
                    "Account Code": "",
                    "Account Description": "SUBTOTAL",
                    "Approved Annual Budget": 1000,
                    "Monthly Budget Allocation": 100,
                    "Current-Month Actual Expenditures": 25,
                    "Current-Month Budget Utilization (%)": 0.25,
                    "YTD Actual Expenditures": 25,
                    "Remaining Annual Budget": 975,
                    "YTD Expenditures as % of Annual Budget": 0.025,
                },
                {
                    "Account Code": "200-000-000",
                    "Account Description": "CAPITAL EXPENDITURES",
                    "Approved Annual Budget": np.nan,
                    "Monthly Budget Allocation": np.nan,
                    "Current-Month Actual Expenditures": np.nan,
                    "Current-Month Budget Utilization (%)": np.nan,
                    "YTD Actual Expenditures": np.nan,
                    "Remaining Annual Budget": np.nan,
                    "YTD Expenditures as % of Annual Budget": np.nan,
                },
                {
                    "Account Code": "200-001-000",
                    "Account Description": "Equipment",
                    "Approved Annual Budget": 500,
                    "Monthly Budget Allocation": 50,
                    "Current-Month Actual Expenditures": 10,
                    "Current-Month Budget Utilization (%)": 0.2,
                    "YTD Actual Expenditures": 10,
                    "Remaining Annual Budget": 490,
                    "YTD Expenditures as % of Annual Budget": 0.02,
                },
            ]
        )

        summary = utils.summary_report(report)

        self.assertEqual(
            set(summary["Account Description"]),
            {"Payroll", "Equipment", "GRAND TOTAL"},
        )
        grand_total = summary.loc[
            summary["Account Description"] == "GRAND TOTAL"
        ].iloc[0]
        self.assertEqual(grand_total["Approved Annual Budget"], 1500)
        self.assertEqual(grand_total["YTD Actual Expenditures"], 35)

    def test_excel_styler_formats_report_columns_using_standard_names(self):
        report = pd.DataFrame(
            {
                "Account Code": ["100-000-000", "100-001-000"],
                "Account Description": ["OPERATING EXPENDITURES", "Payroll"],
                "Approved Annual Budget": [np.nan, 1200],
                "Monthly Budget Allocation": [np.nan, 100],
                "Current-Month Actual Expenditures": [np.nan, 80],
                "Current-Month Budget Utilization (%)": [np.nan, 0.8],
                "YTD Actual Expenditures": [np.nan, 80],
                "Remaining Annual Budget": [np.nan, 1120],
                "YTD Expenditures as % of Annual Budget": [np.nan, 80 / 1200],
            }
        )
        summary = pd.DataFrame(
            {
                "Account Description": ["Payroll", "GRAND TOTAL"],
                "Approved Annual Budget": [1200, 1200],
                "YTD Actual Expenditures": [80, 80],
                "YTD Expenditures as % of Annual Budget": [80 / 1200, 80 / 1200],
                "Remaining Annual Budget": [1120, 1120],
            }
        )

        with TemporaryDirectory() as directory:
            path = f"{directory}/report.xlsx"
            utils.excel_styler(report, path, summary)
            workbook = load_workbook(path)

        detail_sheet = workbook["Sheet1"]
        self.assertEqual(detail_sheet["C3"].number_format, "$#,##0.00")
        self.assertEqual(detail_sheet["F3"].number_format, "0.0%")
        self.assertEqual(detail_sheet["A2"].fill.fgColor.rgb, "00FFF88B")
        self.assertEqual(detail_sheet["A2"].border.top.style, "thick")
        self.assertEqual(detail_sheet["A2"].border.bottom.style, "thick")
        self.assertIsNone(detail_sheet["A2"].border.left)
        self.assertIsNone(detail_sheet["A2"].border.right)
        self.assertGreaterEqual(
            detail_sheet.column_dimensions["B"].width,
            len("OPERATING EXPENDITURES") + 2,
        )
        self.assertTrue(detail_sheet["F1"].alignment.wrap_text)
        self.assertEqual(
            detail_sheet.column_dimensions["F"].width,
            len("80.0%") * 2,
        )
        self.assertEqual(workbook["Sheet2"]["B2"].number_format, "$#,##0.00")
        self.assertEqual(workbook["Sheet2"]["A3"].fill.fgColor.rgb, "00FFF88B")

    def test_excel_styler_returns_a_workbook_buffer_without_save_path(self):
        report = self.make_result()

        output = utils.excel_styler(report)

        workbook = load_workbook(output)
        self.assertEqual(workbook["Sheet1"]["A1"].value, "Account Code")
        self.assertEqual(workbook["Sheet1"]["C1"].value, "Approved Annual Budget")


class ExpendituresViewTests(TestCase):
    def test_get_displays_saved_example_instead_of_complete_results(self):
        example = {"columns": ["Example"], "rows": [{"Example": "sample"}]}
        session = self.client.session
        session["last_expenditure_example"] = example
        session["last_expenditure_report"] = {
            "columns": ["Complete result"],
            "rows": [{"Complete result": "not for display"}],
        }
        session.save()

        response = self.client.get(reverse("generate-data"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["example"], example)

    @patch("excel_reporters.views.timezone.localdate", return_value=date(2026, 1, 1))
    @patch("excel_reporters.views.final_touches")
    @patch("excel_reporters.views.result_calculation")
    @patch("excel_reporters.views.generate_bulk_expenditures")
    def test_post_returns_and_saves_example_separately_from_complete_results(
        self,
        generate_reports,
        calculate_results,
        finalize_results,
        _localdate,
    ):
        example_frame = pd.DataFrame({"Example": ["sample"]})
        results_frame = pd.DataFrame({"Complete result": ["not for display"]})
        generate_reports.return_value = {"report_1": example_frame}
        calculate_results.return_value = results_frame
        finalize_results.return_value = results_frame

        response = self.client.post(reverse("generate-data"))

        example = {"columns": ["Example"], "rows": [{"Example": "sample"}]}
        self.assertEqual(response.json(), example)
        self.assertEqual(self.client.session["last_expenditure_example"], example)
        self.assertEqual(
            self.client.session["last_expenditure_report"],
            {"columns": ["Complete result"], "rows": [{"Complete result": "not for display"}]},
        )

    def test_download_returns_styled_workbook_attachment(self):
        session = self.client.session
        session["last_expenditure_report"] = {
            "columns": [
                "Account Code",
                "Account Description",
                "Approved Annual Budget",
                "Monthly Budget Allocation",
                "Current-Month Actual Expenditures",
                "Current-Month Budget Utilization (%)",
                "YTD Actual Expenditures",
                "Remaining Annual Budget",
                "YTD Expenditures as % of Annual Budget",
            ],
            "rows": [
                {
                    "Account Code": "100-001-000",
                    "Account Description": "Payroll",
                    "Approved Annual Budget": 1200,
                    "Monthly Budget Allocation": 100,
                    "Current-Month Actual Expenditures": 80,
                    "Current-Month Budget Utilization (%)": 0.8,
                    "YTD Actual Expenditures": 80,
                    "Remaining Annual Budget": 1120,
                    "YTD Expenditures as % of Annual Budget": 80 / 1200,
                }
            ],
        }
        session.save()

        response = self.client.get(reverse("download-expenditure-report"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response["Content-Type"],
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        self.assertIn("attachment; filename=", response["Content-Disposition"])
        workbook = load_workbook(BytesIO(b"".join(response.streaming_content)))
        self.assertEqual(workbook.sheetnames, ["Sheet1", "Sheet2"])
        self.assertEqual(workbook["Sheet1"]["A1"].value, "Account Code")
        self.assertEqual(workbook["Sheet2"]["A1"].value, "Account Description")

    def test_download_requires_a_generated_report(self):
        response = self.client.get(reverse("download-expenditure-report"))

        self.assertEqual(response.status_code, 404)
