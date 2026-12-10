import json
from pathlib import Path
root=Path(__file__).resolve().parents[1]
refs=json.loads((root/'eval/reference_answers.json').read_text(encoding='utf-8-sig'))
p=root/'eval/questions.json'; data=json.loads(p.read_text(encoding='utf-8'))
assert len(data['questions'])==50 and set(refs)=={q['id'] for q in data['questions']}
for q in data['questions']:
 r=refs[q['id']]; q['reference_answer']=r['answer']; q['reference_sources']=[{'document':d,'page':n} for d,n in r['sources']]
data['dataset']={'name':'RAGOps Synthetic Insurance Policy QA Corpus','type':'synthetic','generated_on':'2026-12-09','documents':list(json.loads((root/'eval/reference_answers.json').read_text(encoding='utf-8-sig')).keys())[:0]+['synthetic_motor_policy.pdf','synthetic_home_policy.pdf','synthetic_travel_policy.pdf','synthetic_dataset_scope.pdf'],'notice':'All policy terms and amounts are fictional teaching examples, not real UBL policy wordings.'}
p.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(f'Wrote {len(data["questions"])} cited synthetic references.')
