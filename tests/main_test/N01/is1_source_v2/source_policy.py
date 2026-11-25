"""Manually reviewed statement coordinates, not hand-entered financial values.

Selection uses the face-statement row hierarchy, annual column, and disclosure
labels. No equation residual, benchmark answer, or injection target selects rows.
Three statements include post-tax investment rows: separate IS1-BRIDGE only.
"""
# ticker: pretax row, tax row, posttax subtotal row, amount-column index,
#         selected posttax XBRL concept (when covered by CompanyFacts).
ROWS = {
 'ABT':(1238,1239,1245,0,'NetIncomeLoss'),
 'GOOGL':(1656,1657,1660,2,'NetIncomeLoss'),
 'AMZN':(1226,1227,1229,2,'NetIncomeLoss'),
 'AMGN':(3338,3340,3342,0,'NetIncomeLoss'),
 'AAPL':(917,918,919,0,'NetIncomeLoss'),
 'BAC':(4330,4331,4332,0,'NetIncomeLoss'),
 'CSCO':(1935,1936,1937,0,'NetIncomeLoss'),
 'COST':(1039,1040,1043,0,'ProfitLoss'),
 'CVX':(2393,2394,2395,0,'ProfitLoss'),
 'CMCSA':(2227,2228,2229,0,'ProfitLoss'),
 'LLY':(1410,1411,1414,0,'NetIncomeLoss'),
 'XOM':(2765,2766,2767,0,'ProfitLoss'),
 'HD':(1342,1343,1344,0,'NetIncomeLoss'),
 'HON':(1779,1780,1781,0,'IncomeLossFromContinuingOperationsIncludingPortionAttributableToNoncontrollingInterest'),
 'INTC':(2053,2054,2055,0,'ProfitLoss'),
 'JPM':(6733,6734,6735,0,'NetIncomeLoss'),
 'JNJ':(1474,1475,1476,0,'IncomeLossFromContinuingOperations'),
 'LOW':(1276,1277,1278,0,'NetIncomeLoss'),
 'MSFT':(1939,1940,1943,0,'NetIncomeLoss'),
 'MCD':(1363,1364,1365,0,'NetIncomeLoss'),
 'MRK':(2290,2291,2292,0,'ProfitLoss'),
 'NKE':(1726,1727,1728,0,'NetIncomeLoss'),
 'ORCL':(2460,2461,2462,0,'NetIncomeLoss'),
 'PFE':(2165,2166,2167,0,'IncomeLossFromContinuingOperationsIncludingPortionAttributableToNoncontrollingInterest'),
 'PG':(1217,1218,1221,0,'ProfitLoss'),
 'PEP':(1595,1596,1597,0,'ProfitLoss'),
 'PM':(1908,1909,1912,0,'ProfitLoss'),
 'CRM':(1916,1917,1918,0,'NetIncomeLoss'),
 'TXN':(704,705,706,0,'NetIncomeLoss'),
 'TMO':(1190,1191,1193,0,'ProfitLoss'),
 'UNH':(1375,1376,1377,0,'ProfitLoss'),
 'UPS':(1995,1996,1997,0,'NetIncomeLoss'),
 'WMT':(1493,1494,1495,0,'ProfitLoss'),
 'DIS':(2913,2914,2917,0,'ProfitLoss'),
}
# Additional source rows use the statement's displayed sign and explicit
# income-versus-expense label. Do not fold these into the reported pretax value.
BRIDGES = {
 'AMZN': [('posttax_equity_income',1228,1)],
 'PM': [('posttax_equity_impairment',1910,-1),('posttax_equity_loss',1911,-1)],
 'TMO': [('posttax_equity_income',1192,1)],
}
PRETAX_CONCEPTS = (
 'IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest',
 'IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments',
)
# Labels in the source annual column differ from the benchmark FY key here.
SOURCE_FISCAL_LABELS = {'HD':'FY2024','CRM':'FY2026'}

PROTOCOL = dict(
 version='IS1-source-v2',kind='post_hoc_source_reconstruction_and_controlled_regression',
 population='all 34 companies in the frozen 60-case N01 sample',
 row_selection='manual annual face-statement hierarchy review; no residual-based selection',
 input_rule='retain all source companies; source conflicts or missing context are review, not excluded',
 original_data='immutable; no FinVerBench labels or injection magnitudes used to build source operands',
 financial_values='parse disclosed table rows; no reverse solving or pretax plug values',
 source_proof='official SEC filing index and statement text excerpts plus exact-accession raw CompanyFacts',
 tax_sign='canonical signed expense from IncomeTaxExpenseBenefit; no sign chosen by equation fit',
 direct_rule='IS1 uses three direct same-scope subtotals',
 extension='IS1-BRIDGE separately uses explicitly disclosed posttax investment adjustments',
 perturbation='each operand separately increased and decreased by max(10 million, 10% absolute value rounded to millions)',
 reference_definition='unmodified source disclosures are consistency controls, not independently certified error-free companies',
 challenge='equal perturbation to pretax and posttax is a deliberate undetectable identity-preserving counterexample',
 invalid_context='one period mismatch and one ownership-scope mismatch per company must require review',
 costs=dict(model_calls=0,tokens=0),E01_started=False,
 interpretation='functional regression only; not a new official FinVerBench score or held-out generalization estimate',
)
