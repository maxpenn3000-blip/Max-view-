"""Cross-market intelligence and confirmation engine (Milestone 5).

Pure and independent of any primary signal generator: it receives market series
and returns agreement / disagreement / missing-data assessments. It may not import
the TA signal modules' outputs as confirmation sources, nor execution or risk.
"""
