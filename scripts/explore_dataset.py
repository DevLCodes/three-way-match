"""Step 04.1 demo: the first training case of each scenario, with its files and the reason for its verdict."""

from collections import Counter

from three_way_match.dataset import fetch_case_files, load_cases

cases = load_cases("train")
print(f"{len(cases)} training cases, {len(Counter(c.scenario for c in cases))} scenarios\n")

seen = set()
for case in cases:
    if case.scenario in seen:
        continue
    seen.add(case.scenario)
    files = fetch_case_files(case)
    print(f"{case.case_id}  {case.scenario}  ->  {case.tolerance_verdict}")
    for role, path in files.items():
        print(f"    {role:<18} {path.name:<24} {path.suffix[1:]:<5} {path.stat().st_size:>8,} bytes")
    print(f"    why: {case.primary_discrepancy_note or '-'}\n")
