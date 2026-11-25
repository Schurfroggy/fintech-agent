from fetch_findver_calibration import fetch, sample_cases, tree
if __name__=="__main__":
    files=tree()
    for row in sample_cases()[1]:
        print(row["example_id"], fetch("financial_reports/"+row["report"],files).name,flush=True)
