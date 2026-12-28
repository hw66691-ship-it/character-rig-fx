"""Exercise the semantic checks on small synthetic glTF files, including broken-but-valid rigs."""
import copy
import json
import math
from pathlib import Path
import random
import struct
import tempfile
import unittest

from test_audit_glb import sample, pack
from delivery import test_contract as verdict, plan_check
from studio import gate, check_preview


class DeliveryTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.file = Path(self.temp.name)/'check.glb'
        self.plan = dict(schema='rig-delivery/1', chains=[['Base','Tip']], weighted=['Tip'],
                         actions={'Swing':dict(seconds=1.5,turn_deg={'Tip':25})})
        self.doc,self.parts = sample()
        self.doc['nodes'][1].update(name='Base')
        self.doc['nodes'][2].update(name='Tip')
        self.doc['animations'][0].update(name='Swing')
        self.doc['animations'][0]['channels'][0]['target']['path']='rotation'
        self.doc['accessors'][6]['type']='VEC4'
        self.rotate(30)

    def rotate(self, angle, sign=1):
        half=math.radians(angle*.5)
        self.parts[6]=struct.pack('<8f',0,0,0,1,0,0,sign*math.sin(half),sign*math.cos(half))

    def check(self, ok=False, text=None):
        self.file.write_bytes(pack(self.doc,self.parts))
        v=verdict(self.file,self.plan)
        self.assertEqual(v['status'] in ('pass','warn'), ok, v)
        if text:
            self.assertIn(text,' '.join(v['errors']))
        return v

    def test_antipodes_and_randomized_minimum(self):
        rng=random.Random(1239)
        for angle in [0,3,24.99,25,25.1,180,240,360]+[rng.random()*359 for _ in range(40)]:
            expected=min(angle,360-angle)
            for sign in (1,-1):
                v=self.check_angle(angle,sign,expected>=25)
                if expected>=25:
                    self.assertAlmostEqual(v['stats']['turn_deg']['Swing']['Tip'],expected,places=4)

    def check_angle(self,a,s,ok):
        self.rotate(a,s)
        return self.check(ok)

    def test_empty_and_misnamed(self):
        self.doc['animations'][0]['name']='Walk'
        self.check(False,'Swing')
        self.doc['animations'][0]['name']='Swing'
        self.doc['animations']*=2
        self.check(False,'Swing')

    def test_broken_ancestry(self):
        self.doc['nodes'][1].pop('children')
        self.doc['scenes'][0]['nodes'].append(2)
        self.check(False,'父链')

    def test_unweighted_tip(self):
        self.parts[2]=bytes([255,0,0,0])*3
        self.check(False,'没有驱动模型')
        self.doc['animations'][0]['channels'].append(dict(sampler=0,target=dict(node=1,path='rotation')))
        self.check(False,'未在目标蒙皮获得权重')

    def test_root_unweighted_but_drives_children(self):
        self.parts[2]=bytes([0,255,0,0])*3
        self.doc['animations'][0]['channels'][0]['target']['node']=1
        self.plan['actions']['Swing']['turn_deg']={'Base':25}
        self.check(True)
        self.plan['weighted']=['Base']
        self.check(False,'未在目标蒙皮获得权重')

    def test_lost_translation_with_valid_angle(self):
        self.plan['actions']['Swing']['move_local']={'Base':.24}
        self.check(False,'局部位移不足')
        self.doc['animations'][0]['channels'].append(dict(sampler=1,target=dict(node=1,path='translation')))
        self.parts.append(struct.pack('<6f',2,0,0,2.25,0,0))
        self.doc['accessors'].append(dict(bufferView=8,componentType=5126,count=2,type='VEC3'))
        self.doc['animations'][0]['samplers'].append(dict(input=5,output=7))
        self.assertEqual(self.check(True)['stats']['move_local']['Swing']['Base'],.25)
        self.parts[8]=struct.pack('<6f',2,0,0,2,0,0)
        self.check(False,'局部位移不足')
        self.plan['actions']['Swing'].pop('turn_deg')
        self.parts[8]=struct.pack('<6f',2,0,0,1.75,0,0)
        self.check(True)

    def test_control_naming_policy(self):
        self.doc['nodes'][1]['name']='MCH-Base'
        self.plan['chains'][0][0]='MCH-Base'
        self.assertEqual(self.check(True)['status'],'warn')
        self.plan['no_controls']=True
        self.check(False,'控制')

    def test_timing_and_budget(self):
        self.plan['actions']['Swing']['seconds']=1.4996
        self.check(True)
        self.plan['actions']['Swing']['tolerance']=.0001
        self.check(False,'时长')
        self.plan['actions']['Swing'].pop('tolerance')
        self.plan['limits']={'bytes':16,'primitives':1}
        self.check(False,'预算')
        self.plan['limits']={'triangles':1,'influences':1}
        self.check(False)

    def test_glow(self):
        key='KHR_materials_emissive_strength'
        self.doc['extensionsUsed']=[key]
        self.doc['materials'][0]['extensions']={key:{'emissiveStrength':2.5}}
        self.check(True)
        self.doc['materials'][0]['extensions'][key]['emissiveStrength']=-.1
        self.check(False)

    def test_reports_remain_immutable(self):
        self.check(True)
        out=self.file.with_suffix('.json')
        self.rotate(2)
        self.file.write_bytes(pack(self.doc,self.parts))
        with self.assertRaises(ValueError):
            gate(self.file,self.plan,out)
        original=out.read_bytes()
        self.assertEqual(json.loads(original)['status'],'fail')
        self.check_angle(60,1,True)
        with self.assertRaises(FileExistsError):
            gate(self.file,self.plan,out)
        self.assertEqual(original,out.read_bytes())

    def test_bad_rules(self):
        for change in [dict(no_control=True),dict(chains=[['Base','Base']]),dict(chains=[]),
                       dict(limits={'primitives':True}),dict(weighted=['Missing']),
                       dict(actions={'Clip':{'turn_deg':{'Tip':float('nan')}}}),
                       dict(actions={'Clip':{'turn_deg':{'Tip':1},'tolerance':.1}})]:
            with self.assertRaises(ValueError):
                plan_check(dict(self.plan,**change))

    def test_pose_pair(self):
        clips={'A':{'duration_s':1},'B':{'duration_s':1},'C':{'duration_s':2}}
        pair=dict(bone='Tip', clips=['A','B'], labels=['张手','握持'], direction=[1,0,0],
                  offset=[0,0,0], span=.15,time=1)
        cfg=dict(schema='character-preview/1',title='Test',posePair=pair)
        check_preview(cfg,self.doc,clips)
        for change in [dict(direction=[0,0,0]),dict(time=1.1),dict(labels=['a']),
                       dict(clips=['A','C']),dict(clips=['A','A']),dict(bone='Ghost'),dict(span=.005)]:
            trial=copy.deepcopy(cfg)
            trial['posePair'].update(change)
            with self.assertRaises(ValueError):
                check_preview(trial,self.doc,clips)


if __name__=='__main__':
    unittest.main()
