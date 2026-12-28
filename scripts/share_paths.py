"""Keep the background Blender file browser from saving the workstation's home folder.

Loaded only by studio.py in a disposable process. This concerns the editor's
navigation history only. Do not remap libraries, linked images or asset paths.
"""
import bpy
from bpy.app.handlers import persistent


@persistent
def clear_browser_history(*_args):
    for screen in bpy.data.screens:
        for area in screen.areas:
            for space in area.spaces:
                if space.type != 'FILE_BROWSER':
                    continue
                params = getattr(space, 'params', None)
                if params and hasattr(params, 'directory'):
                    # Blender can persist bytes past the NUL in this fixed-size
                    # field. Clear the previous path before shortening the value.
                    capacity = params.bl_rna.properties['directory'].length_max
                    n = max(len(params.directory), capacity - 1)
                    if n > 2:
                        params.directory = b'//' + b'_' * (n - 2)
                    params.directory = b'//'


if bpy.app.background:
    bpy.app.handlers.save_pre.append(clear_browser_history)
