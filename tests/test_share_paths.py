"""A background save should not record a workstation's file-browser folder."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import studio


@unittest.skipUnless(studio.blender_path(), "本机需要 Blender")
class BackgroundSave(unittest.TestCase):
    def test_editor_path_scrub_preserves_linked_data(self):
        with tempfile.TemporaryDirectory() as folder:
            script=Path(folder,'sample.py')
            out=Path(folder,'example.blend')
            script.write_text("""
import bpy, sys
bpy.ops.wm.read_factory_settings(use_empty=True)
fields=[s.params for screen in bpy.data.screens for area in screen.areas
        for s in area.spaces if s.type=='FILE_BROWSER' and getattr(s,'params',None)]
assert fields, "No file browser in this Blender startup layout"
for p in fields:
    p.directory=b'/StudioPrivateFolder/session/'
    p.directory=b'//tmp/'  # A shorter value can leave bytes from the longer one.
image=bpy.data.images.new('PathProbe', width=8, height=8)
image.use_fake_user=True
image.filepath_raw='//textures/artist_sheet.tga'
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-1],copy=True,compress=False,relative_remap=False)
assert all(p.directory==b'//' for p in fields)
assert image.filepath_raw=='//textures/artist_sheet.tga'
""",encoding='utf-8')
            studio.run(script,out)
            data=out.read_bytes()
            self.assertNotIn(b'/StudioPrivateFolder/session/',data)
            self.assertNotIn(b'PrivateFolder/session/',data)
            self.assertIn(b'//textures/artist_sheet.tga',data)


if __name__=='__main__':
    unittest.main()
