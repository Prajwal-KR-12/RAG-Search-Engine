import argparse
import json
from app.evaluation import evaluate

parser = argparse.ArgumentParser()
parser.add_argument("--split",choices=["development","heldout"],default="development")
parser.add_argument("--rerank",action="store_true")
args = parser.parse_args()
report = evaluate(args.split,args.rerank)
print(json.dumps({"split":report["split"],"rerank":args.rerank,"modes":{k:{a:b for a,b in v.items() if a!="cases"} for k,v in report["modes"].items()}},indent=2))
