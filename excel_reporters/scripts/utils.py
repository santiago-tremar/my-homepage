from io import BytesIO
from numbers import Number

import pandas as pd
import numpy as np


## This entire app is based on one of my side-projects, available here: 
# https://github.com/santiago-tremar/custom-budget-report-generator

def generate_single_expenditures(base_data):
    """ Generate the data to be turned into Excel report. """

    # Ensure CSV data is read as numbers by Pandas.
    monthly = pd.to_numeric(base_data['monthly'], errors='coerce')
    # Initialize NumPy's Random Number Generator.
    rng = np.random.default_rng()

    # Generate a month's expenditure as a random percentage from the budgeted amounts.
    ## Allow some overspending.
    base_data['exercised_this_month'] = rng.uniform(low=0, high=1.3, size=len(monthly)) * monthly

    return base_data

# month = datetime.now().month

def generate_bulk_expenditures(month, base_data):
    """ Create any number of expenditure reports from January to the current month of the year. """
    # 'month' argument is the current month as an integer.

    # Create a dictionary for every month up to now.
    results = {
        f'report_{ i + 1 }': generate_single_expenditures(base_data.copy()) # Avoid reusing and overwriting dataframes. 
        for i in range(month)
    }

    return results


def result_calculation(individual_report_dictionary, month):
    """ Calulate Resulting Report's Data. """
    # Create single DataFrame with all year's data.
    accumulated_report = pd.concat(individual_report_dictionary)

    # Extract only the current month's data.
    working_df = individual_report_dictionary[f'report_{(month)}']
    # Change the columns' names.
    working_df.columns = [
        'Account Code',
        'Account Description',
        'Approved Annual Budget',
        'Monthly Budget Allocation',
        'Current-Month Actual Expenditures'
    ]

    # Build report.
    working_df['Current-Month Budget Utilization (%)'] = working_df['Current-Month Actual Expenditures'] / working_df['Monthly Budget Allocation']
    # Because the feed files have predictable accounts that match on every "month", the following setup is optimal. 
    # In a real product, it would have to actively scan the account numbers and sum the monthly expenditures by them.
    working_df['YTD Actual Expenditures'] = accumulated_report.groupby(level=1)['exercised_this_month'].sum()
    working_df['Remaining Annual Budget'] = (
        working_df['Approved Annual Budget'] - working_df['YTD Actual Expenditures']
    )
    working_df['YTD Expenditures as % of Annual Budget'] = working_df['YTD Actual Expenditures'] / working_df['Approved Annual Budget']

    # Clear rows with Account category name.
    other_columns = working_df.columns.difference(['Account Code','Account Description'])
    cond1 = working_df['Account Code'].astype(str).str.endswith('000-000')
    working_df.loc[cond1, other_columns] = np.nan

    return working_df


def final_touches(results):
    """ Add TOTALS rows to base report, grouped by account Number. """
    # 1. Identify the category header rows
    is_header = results['Account Code'].astype(str).str.endswith('000-000')

    # 2. Create a group key that increments at each header
    # This assigns the same group number to the header and all accounts following it
    results['group_key'] = is_header.cumsum()

    def add_totals(group):
            # Separate the header from the data rows
            header = group.iloc[[0]]
            data = group.iloc[1:]
    
            if len(data) == 0:
                return header  # If there are no accounts, just return the header
        
            # Calculate the totals for numeric columns
            totals = data.select_dtypes(include=[np.number]).sum()
    
            # Create the Totals row
            totals_row = pd.DataFrame([totals])
    
            # Combine header, data, and the new totals row
            return pd.concat([header, data, totals_row], ignore_index=True)

    # 3. Apply the function to each group and drop the temporary key
    final_result = results.groupby('group_key', group_keys=False).apply(add_totals)
   #final_result = final_result.drop(columns=['group_key'])
    final_result['YTD Expenditures as % of Annual Budget'] = final_result['YTD Actual Expenditures'] / final_result['Approved Annual Budget']
    final_result['Current-Month Budget Utilization (%)'] = final_result['Current-Month Actual Expenditures'] / final_result['Monthly Budget Allocation']
    empty_accounts = (
        final_result['Account Code'].isna()
        | final_result['Account Code'].astype(str).str.strip().eq('')
    )
    final_result.loc[empty_accounts, 'Account Description'] = 'SUBTOTAL'
    return final_result

def summary_report(results):
    """ Create secondary report, grouped by account description. """
    subtotal_rows = results['Account Description'].eq('SUBTOTAL')
    header_rows = results['Account Code'].astype(str).str.endswith(
        '000-000',
        na=False,
    )
    results = results.loc[~(subtotal_rows | header_rows)]

    # Drop columns that are not needed.
    working_result = results.drop(columns=[
        'Account Code',
        'Current-Month Actual Expenditures',
        'Monthly Budget Allocation',
        'YTD Expenditures as % of Annual Budget',
        'Remaining Annual Budget',
        'Current-Month Budget Utilization (%)'])
    working_result = working_result.groupby(
        'Account Description',
        as_index=False,
    ).sum(numeric_only=True)

    working_result['YTD Expenditures as % of Annual Budget'] = working_result['YTD Actual Expenditures'] / working_result['Approved Annual Budget']
    working_result['Remaining Annual Budget'] = working_result['Approved Annual Budget'] - working_result['YTD Actual Expenditures']

    grandtotal = {column: np.nan for column in working_result.columns}
    grandtotal['Account Description'] = 'GRAND TOTAL'
    grandtotal['Approved Annual Budget'] = working_result['Approved Annual Budget'].sum()
    grandtotal['YTD Actual Expenditures'] = working_result['YTD Actual Expenditures'].sum()
    grandtotal['YTD Expenditures as % of Annual Budget'] = grandtotal['YTD Actual Expenditures'] / grandtotal['Approved Annual Budget']
    grandtotal['Remaining Annual Budget'] = working_result['Remaining Annual Budget'].sum()
    working_result = pd.concat(
        [working_result, pd.DataFrame([grandtotal])],
        ignore_index=True,
    )

    return working_result

def excel_styler(dataframe, save_path=None, summary_dataframe=None):
    from openpyxl import load_workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    report_dataframes = [dataframe]
    if summary_dataframe is not None:
        report_dataframes.append(summary_dataframe)
    if any(
        not {'Account Code', 'Account Description'}.intersection(report.columns)
        for report in report_dataframes
    ):
        raise ValueError(
            "Each dataframe must contain an 'Account Code' or 'Account Description' column."
        )

    money_columns = [
        'Approved Annual Budget',
        'Monthly Budget Allocation',
        'Current-Month Actual Expenditures',
        'YTD Actual Expenditures',
        'Remaining Annual Budget',
    ]
    workbook_buffer = BytesIO()
    with pd.ExcelWriter(workbook_buffer, engine='openpyxl') as writer:
        dataframe.to_excel(writer, sheet_name='Sheet1', index=False)
        if summary_dataframe is not None:
            summary_dataframe.to_excel(writer, sheet_name='Sheet2', index=False)

    workbook_buffer.seek(0)
    workbook = load_workbook(workbook_buffer)

    header_font = Font(name='Calibri', size=11, bold=True, color='FFFFFF')
    header_fill = PatternFill(fill_type='solid', fgColor='1F4E78')
    regular_font = Font(name='Calibri', size=11)
    highlighted_font = Font(
        name='Calibri',
        size=13,
        bold=True,
        italic=True,
        color='000000',
    )
    highlighted_fill = PatternFill(fill_type='solid', fgColor='FFF88B')
    highlighted_border = Border(
        top=Side(style='thick', color='000000'),
        bottom=Side(style='thick', color='000000'),
    )
    centered = Alignment(horizontal='center', vertical='center', wrap_text=True)

    def content_length(cell):
        value = cell.value
        if value is None:
            return 0
        if isinstance(value, Number) and cell.number_format == '$#,##0.00':
            return len(f'${value:,.2f}')
        if isinstance(value, Number) and cell.number_format == '0.0%':
            return len(f'{value:.1%}')
        return len(str(value))

    for worksheet in workbook.worksheets:
        worksheet.freeze_panes = 'A2'
        column_positions = {
            cell.value: cell.column
            for cell in worksheet[1]
        }
        for cell in worksheet[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = centered

        for column in money_columns:
            if column in column_positions:
                column_index = column_positions[column]
                for row in range(2, worksheet.max_row + 1):
                    worksheet.cell(row=row, column=column_index).number_format = '$#,##0.00'

        for column in (
            'Current-Month Budget Utilization (%)',
            'YTD Expenditures as % of Annual Budget',
        ):
            if column in column_positions:
                column_index = column_positions[column]
                for row in range(2, worksheet.max_row + 1):
                    worksheet.cell(row=row, column=column_index).number_format = '0.0%'

        key_column = (
            'Account Code'
            if 'Account Code' in column_positions
            else 'Account Description'
        )
        key_column_index = column_positions.get(key_column)
        for row in range(2, worksheet.max_row + 1):
            key_value = (
                worksheet.cell(row=row, column=key_column_index).value
                if key_column_index is not None
                else None
            )
            key = '' if key_value is None else str(key_value).strip()
            if key_column == 'Account Code':
                highlight_row = not key or key.endswith('000-000')
            else:
                highlight_row = key in {'SUBTOTAL', 'GRAND TOTAL'}

            for column in range(1, worksheet.max_column + 1):
                cell = worksheet.cell(row=row, column=column)
                cell.font = highlighted_font if highlight_row else regular_font
                if highlight_row:
                    cell.fill = highlighted_fill
                    cell.border = highlighted_border

        for column_cells in worksheet.columns:
            numeric_lengths = [
                content_length(cell)
                for cell in column_cells[1:]
                if isinstance(cell.value, Number)
            ]
            if numeric_lengths:
                width = max(numeric_lengths) * 2
            else:
                max_length = max(
                    (content_length(cell) for cell in column_cells[1:]),
                    default=0,
                )
                width = max(max_length + 2, 10)
            worksheet.column_dimensions[column_cells[0].column_letter].width = width

    output = BytesIO()
    workbook.save(output)
    output.seek(0)

    if save_path is not None:
        with open(save_path, 'wb') as destination:
            destination.write(output.getbuffer())

    return output