import tempfile,time,json,contextlib
from pathlib import Path
from asl_allmon.audio import AudioService
results=[]
for count in [10,100,1000]:
 with tempfile.TemporaryDirectory() as tmp:
  s=AudioService(Path(tmp)/'state',Path(tmp)/'cache',list(range(10000,10000+count)),None);s.initialize()
  calls=[0];old=s._db
  @contextlib.contextmanager
  def counted():
   calls[0]+=1
   with old() as db:yield db
  s._db=counted;t=time.perf_counter();s._due_schedules()
  if hasattr(s,'_claim_jobs'):s._claim_jobs()
  else:
   for n in s.nodes:s._claim_job(n)
  results.append({'nodes':count,'db_connections':calls[0],'idle_tick_ms':round((time.perf_counter()-t)*1000,3)})
print(json.dumps(results,indent=2))
