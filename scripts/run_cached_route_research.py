"""Run one bounded single-agent evaluation from acquired evidence, no social reads."""
import os
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from research.agent import Store,Runner
from research.cached_sources import CachedSources
from research.tools import initial_state

def main():
    if not os.getenv('AMAP_WEB_SERVICE_KEY') and os.getenv('AMAP_API_KEY'):
        os.environ['AMAP_WEB_SERVICE_KEY']=os.environ['AMAP_API_KEY']
    folder=ROOT/'data/private/research'
    store=Store(folder/'runs.sqlite3')
    source=CachedSources([folder/'justone_trial_20261207',folder/'justone_food_20261207'])
    runner=Runner(store,source=source)
    request={'prompt':'武康路附近散步一下午，240分钟。使用已取得的JustOneAPI缓存，绝不是本次新搜索。提取两平台各一条原路线，整合一条以武康大楼、武康路、安福路为核心的紧凑路线。小红书餐饮正文bijou可作为可选美食，必须匹配地图分店并评估绕行；抖音餐饮文字无店名，不可编造。尽量保留少量清晰地点，不把全部街道并集成路线。必要时用地图返回候选消歧。完成后明确营业、价格、季节未确认。','minutes':240,'date':None,'source_urls':[]}
    import uuid
    rid=uuid.uuid4().hex
    print('run_id='+rid,flush=True)
    state=initial_state(request);state['source_mode']='justoneapi_cached_replay'
    runner.lock.acquire();runner.run(rid,state)
    result=store.get(rid)
    print('status='+result['status'],flush=True)
    print('routes='+str(len(result['state']['routes']))+' foods='+str(len(result['state']['foods'])),flush=True)

if __name__=='__main__':main()
