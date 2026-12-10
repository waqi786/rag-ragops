"""Validate synthetic evaluation counts, answers, and source PDF pages."""
import argparse, json, sys
from collections import Counter
from pathlib import Path
from pypdf import PdfReader
ROOT=Path(__file__).resolve().parents[1]
QUESTIONS=ROOT/"eval"/"questions.json"
SAMPLE=ROOT/"data"/"sample"
def main():
 parser=argparse.ArgumentParser(); parser.add_argument("--strict",action="store_true"); args=parser.parse_args()
 data=json.loads(QUESTIONS.read_text(encoding="utf-8")); questions=data["questions"]; counts=Counter(q["category"] for q in questions); problems=[]
 for category,minimum in data["minimum_counts"].items():
  if counts[category]<minimum: problems.append(f"{category}: {counts[category]} < required {minimum}")
 if len(questions)<sum(data["minimum_counts"].values()): problems.append(f"total questions {len(questions)} below required minimum")
 ids=[q["id"] for q in questions]
 if len(ids)!=len(set(ids)): problems.append("duplicate question IDs")
 missing_answers=[q["id"] for q in questions if not q.get("reference_answer","").strip()]
 missing_sources=[]; bad_sources=[]
 for q in questions:
  refs=q.get("reference_sources") or []
  if not refs: missing_sources.append(q["id"]); continue
  for ref in refs:
   doc=ref.get("document"); page=ref.get("page"); path=SAMPLE/(doc or "")
   if not path.is_file(): bad_sources.append(f"{q['id']}: missing {doc}"); continue
   try: pages=len(PdfReader(str(path)).pages)
   except Exception as exc: bad_sources.append(f"{q['id']}: unreadable {doc} ({type(exc).__name__})"); continue
   if not isinstance(page,int) or page<1 or page>pages: bad_sources.append(f"{q['id']}: invalid page {page} for {doc} ({pages} pages)")
 print(f"questions: {len(questions)}  categories: {dict(counts)}")
 print(f"reference answers: {len(questions)-len(missing_answers)}/{len(questions)}; questions with page citations: {len(questions)-len(missing_sources)}/{len(questions)}")
 for label,items in (("missing answers",missing_answers),("missing source citations",missing_sources),("invalid source citations",bad_sources)):
  if items: print(label+": "+", ".join(items))
 for problem in problems: print("PROBLEM: "+problem)
 if problems or (args.strict and (missing_answers or missing_sources or bad_sources)): return 1
 return 0
if __name__=="__main__": sys.exit(main())
