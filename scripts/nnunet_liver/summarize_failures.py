"""Write paired metrics and size-stratified region coverage without discarding annotations."""
import json
from pathlib import Path
import statistics

root=Path(__file__).resolve().parents[2]/"reports/nnunet_liver"
data=json.loads((root/"fold0_failure_analysis.json").read_text())
assert len(data)==26
summary={}
for model in ("deployed","nnunet"):
    rows=[r[model] for r in data.values()]
    summary[model]=dict(matched=sum(r["matched"] for r in rows),
        missed=sum(r["missed"] for r in rows),false_positives=sum(r["false_positives"] for r in rows),
        mean_tumor_positive_dice=statistics.mean(r["dice"] for r in rows if r["reference_regions"]))
regions=[p for row in data.values() for p in row["regions"]]
strata={}
for name,selected in [
    ("all_regions",regions),
    ("annotation_fragments_up_to_two_voxels",[p for p in regions if p["voxels"]<=2]),
    ("regions_over_two_voxels",[p for p in regions if p["voxels"]>2]),
    ("regions_at_least_1ml",[p for p in regions if p["ml"]>=1]),
    ("regions_under_1ml",[p for p in regions if p["ml"]<1])]:
    strata[name]=dict(count=len(selected),**{
        model+"_with_any_overlap":sum(p[model+"_overlap"]>0 for p in selected)
        for model in ("deployed","nnunet")})
result=dict(cases=26,comparison=summary,coverage=strata,
    interpretation="Any overlap and one-to-one matching are distinct. No region was removed from primary scoring.",
    zero_overlap_nontrivial=[dict(case=k,**p) for k,r in data.items() for p in r["regions"]
                            if p["voxels"]>2 and not p["nnunet_overlap"]])
(root/"fold0_paired_summary.json").write_text(json.dumps(result,indent=2))
print(json.dumps(summary,indent=2))
