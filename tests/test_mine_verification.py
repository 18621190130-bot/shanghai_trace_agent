import unittest
from copy import deepcopy
from research.lab_domain import task,evidence,add_mention
from research.mine_verification import AutoVerifier,initialize_mine,Experiences
from tests.test_lab_pipeline import Maps,row

class World(Maps):
    def search(self,name):
        r=row();r.update(name=name,poi_id=name,entry={'lat':31.2,'lng':121.4+len(name)*.001,'coordinate_system':'GCJ02'});r['location']=r['entry'];return [r]
    def walk(self,a,b):return {**super().walk(a,b),'roads':['武康路','安福路']}
class Agent:
    def structured(self,*args):return Experiences(items=[])
class VerificationTests(unittest.TestCase):
    def test_joint_segments(self):
        s=task();names=['起点','武康路','安福路','终点']
        for i,name in enumerate(names):
            e=evidence(s,name);n=add_mention(s,name,'segment' if i in (1,2) else 'point',e,name);s['original'].append({'node_id':n['node_id'],'extra_stay_minutes':20})
        initialize_mine(s,Agent());result=AutoVerifier(World()).run(s)
        self.assertEqual([s['nodes'][x['node_id']]['name'] for x in s['original']],names)
        self.assertTrue(result['validation']['passed']);self.assertTrue(all(x['extra_stay_minutes']==0 for x in s['original']))
        self.assertEqual(len(s['roles']),4)
        self.assertEqual(s['nodes'][s['original'][1]['node_id']]['spatial']['scope'],'context_derived_local_walk')
    def test_ambiguity_never_auto_verified(self):
        s=task();e=evidence(s,'店铺');n=add_mention(s,'店铺','point',e,'店铺');m=World();r=m.search('店铺')[0];n['candidates']=[r,deepcopy(r)]
        self.assertFalse(AutoVerifier(m).point(s,n));self.assertEqual(n['status'],'ambiguous')
    def test_missing_junction_partial(self):
        m=World();m.search=lambda name:[];s=task();e=evidence(s,'武康路');n=add_mention(s,'武康路','segment',e,'武康路');s['original']=[{'node_id':n['node_id'],'extra_stay_minutes':0}]
        initialize_mine(s,Agent());self.assertFalse(AutoVerifier(m).run(s)['validation']['passed'])

    def test_photo_reference_and_branch_suffix_normalization(self):
        from research.mine_verification import canonical,same_place
        self.assertEqual(canonical('genzero（P16）'),canonical('GENZERO'))
        self.assertTrue(same_place('Project 91（P7）',{'name':'Project 91(五原路店)'}))
        self.assertFalse(same_place('BM',{'name':'brandy melville(安福路店)'}))
        self.assertFalse(same_place('13DE',{'name':'13DE MARZO CAFÉ(上海安福路店)'}))
