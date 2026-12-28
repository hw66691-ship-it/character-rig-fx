"""Game skeleton recognition, Charbaby provenance and expression-only negatives."""
import json
import sys
import math
import tempfile
import unittest
import struct
from pathlib import Path
from test_audit_glb import sample, pack
import human_check as h


def rig(style):
    # Synthetic single-skin hierarchy with every joint weighted on a triangle.
    doc,parts=sample()
    chains=h.body_plan(style)['chains']
    names=list(dict.fromkeys(n for chain in chains for n in chain))
    lookup={n:i+1 for i,n in enumerate(names)}
    count=len(names)
    doc['nodes']=doc['nodes'][:1]+[dict(name=n) for n in names]
    for chain in chains:
        for a,b in zip(chain,chain[1:]):
            k=doc['nodes'][lookup[a]].setdefault('children',[])
            if lookup[b] not in k: k.append(lookup[b])
    doc['skins'][0]['joints']=list(lookup.values())
    n=3*count
    for i in range(3):
        parts[i]*=count
        doc['accessors'][i]['count']=n
    parts[1]=b''.join(bytes([i,0,0,0])*3 for i in range(count))
    parts[2]=bytes([255,0,0,0])*n
    parts[3]=struct.pack('<'+'H'*n,*range(n))
    doc['accessors'][3]['count']=n
    parts[4]=parts[4][:64]*count
    doc['accessors'][4]['count']=count
    doc['animations'][0]['name']='Reach'
    doc['animations'][0]['channels'][0]['target']['node']=lookup[chains[1][-2]]
    return doc,parts,lookup


class Intake(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.file=Path(self.tmp.name)/'check.glb'

    def test_all_four_profiles(self):
        for style in ('godot','mixamo','mixamo-colon','engine'):
            d,b,_=rig(style)
            self.file.write_bytes(pack(d,b))
            v,draft=h.inspect(self.file,require_motion=True)
            self.assertEqual(v['status'],'pass',v)
            self.assertEqual(v['naming'],style)
            self.assertEqual(v['body_clips'][0]['name'],'Reach')
            self.assertEqual(h.test_contract(self.file,draft)['status'],'pass')

    def test_head_or_morph_alone(self):
        d,b,lookup=rig('engine')
        chan=d['animations'][0]['channels'][0]
        chan['target']['node']=lookup['head']
        self.file.write_bytes(pack(d,b))
        self.assertEqual(h.inspect(self.file)[0]['status'],'warn')
        self.assertEqual(h.inspect(self.file,require_motion=True)[0]['status'],'fail')
        chan['target']=dict(node=0,path='weights')
        d['animations'][0]['name']='Smile'
        d['meshes'][0]['primitives'][0]['targets']=[{'POSITION':0}]
        b[6]=struct.pack('<2f',0,1)
        d['accessors'][6]['type']='SCALAR'
        self.file.write_bytes(pack(d,b))
        v,plan=h.inspect(self.file,require_motion=True)
        self.assertIsNone(plan)
        self.assertEqual(v['other_clips'][0]['name'],'Smile')
        self.assertFalse(v['body_clips'])

    def test_placeholder_or_skipped_verifier(self):
        d,b,_=rig('godot')
        self.file.write_bytes(pack(d,b))
        m=dict(ok=True,mesh_source='synthetic_preview_humanoid')
        x=dict(passed=True,checks=dict(gltf_spec={'ok':True},three={'ok':None},blender_import={'ok':True}))
        v,draft=h.inspect(self.file,manifest=m,checks=x)
        self.assertIsNone(draft)
        self.assertEqual(len(v['errors']),2)
        m['mesh_source']='source-body.npz'
        x['checks']['three']['ok']=True
        self.assertEqual(h.inspect(self.file,manifest=m,checks=x)[0]['status'],'pass')
        x['checks']['three']['ok']='true'
        self.assertEqual(h.inspect(self.file,manifest=m,checks=x)[0]['status'],'fail')

    def test_draft_guard(self):
        doc,b,_=rig('engine')
        bad=Path(self.tmp.name)/'bad.json'
        bad.write_text('{"mesh_source":"synthetic_preview_humanoid"}')
        self.file.write_bytes(pack(doc,b))
        out=self.file.with_suffix('.json')
        draft=out.with_name('candidate.json')
        args=[str(self.file),'--out',str(out),'--draft',str(draft)]
        self.assertEqual(h.main(args+['--manifest',str(bad)]),1)
        self.assertFalse(draft.exists())
        self.assertEqual(h.main(args),2)
        self.assertFalse(draft.exists())

    def test_accessory(self):
        doc,b=sample()
        self.file.write_bytes(pack(doc,b))
        v,draft=h.inspect(self.file)
        self.assertIsNone(draft)
        self.assertEqual(v['status'],'fail')


if __name__=='__main__':
    unittest.main()
