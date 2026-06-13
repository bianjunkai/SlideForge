"""快速打标脚本：只用新的标签体系重新打标，跳过去重"""
import importlib.util, sys, json

sys.path.insert(0, 'scripts')
spec = importlib.util.spec_from_file_location('m', 'scripts/04_dedup_and_tag.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

import psycopg2

conn = psycopg2.connect(host='localhost', port='5432', dbname='ppt_db', user='pptuser', password='pptvector2025')
cur = conn.cursor()

cur.execute('SELECT id, ocr_text FROM ppt_pages WHERE vision_embedding IS NOT NULL AND is_duplicate_of IS NULL')
rows = cur.fetchall()
print(f'Tagging {len(rows)} unique pages with new tag system...')

tagged = 0
total = len(rows)
for i, (rid, ocr) in enumerate(rows):
    if i % 200 == 0:
        print(f'  Progress: {i}/{total}')
    tags = m.tag_from_ocr(ocr or '')
    cur.execute('UPDATE ppt_pages SET ai_tags = %s WHERE id = %s', (json.dumps(tags), rid))
    if tags['topics'] or tags['chart_types']:
        tagged += 1

conn.commit()
cur.close()
conn.close()
print(f'Done: {tagged}/{total} tagged')

state = json.loads(open('output/phase4_state.json').read())
state['tagging_done'] = True
open('output/phase4_state.json', 'w').write(json.dumps(state))
print('State updated.')