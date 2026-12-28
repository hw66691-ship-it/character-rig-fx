"""Bake the sample Ember rig's Idle, EmberRush and Guard in Blender 5.2.

    blender -b --factory-startup --disable-autoexec --python-exit-code 1 \
      -P scripts/animate_ember.py -- --input rigged.blend --out motion.blend

No handlers, runtime IK constraints, external Python packages or outcome-specific
clips. Distances are metres in Blender space. The subject faces -Y, up is +Z.
The choreography tables use the original seconds, remapped to the cue sheet.
"""
import argparse
import json
import os
import sys
from math import asin, atan2, cos, degrees, pi, radians, sin, sqrt, tau
from pathlib import Path
from uuid import uuid4

import bpy
from mathutils import Quaternion, Vector

X, Y, Z = (Vector(v) for v in ((1, 0, 0), (0, 1, 0), (0, 0, 1)))
TARGET = Vector((0, -1.46, .934))
BEATS = (.46, .82)
SIDES = (('R', -1), ('L', 1))

# Time, centre of mass XYZ, hip yaw, rib cage yaw, forward lean, side bend,
# gaze. The hips move first. The eyes stay with the opponent through the cuts.
BODY = (
    (0,   -.009, -.015, .581,   7,  11,   7,  -1,   0),
    (.12,  .019,  .014, .553,  -6, -16,  12,   3,  -4),
    (.22,  .058,  .031, .503, -18, -39,  15,   6,  -9),
    (.30,  .032, -.016, .500, -15, -50,  13,   2,  -8),
    (.36, -.024, -.117, .527,   5, -31,  15,  -6,  -4),
    (.42, -.067, -.220, .518,  22,   9,  21,  -7,   1),
    (.46, -.070, -.259, .516,  28,  34,  20,  -3,   5),
    (.54, -.062, -.292, .482,  26,  55,  23,   7,   9),
    (.60, -.064, -.311, .497,  23,  53,  19,   9,   7),
    (.68, -.046, -.347, .557,  13,  45,  12,   7,   3),
    (.74,  .003, -.374, .566,  -2,  34,  14,   2,   2),
    (.82,  .028, -.383, .519, -18,   6,  20,  -6,  -3),
    (.90,  .002, -.373, .493, -25, -27,  22,  -9,  -8),
    (.98, -.048, -.350, .509, -15, -32,  18,  -6,  -5),
    (1.08,-.054, -.270, .546,   9,  -8,  12,   3,  -1),
    (1.18, .021, -.128, .545,  16,  20,   6,   2,   3),
    (1.27, .034, -.024, .561,  11,  16,  10,   0,   2),
    (1.36,-.009, -.015, .581,   7,  11,   7,  -1,   0),
)
# Time, shoulder-to-wrist bearing, elevation and reach, then blade bearing,
# elevation and roll. A planted right foot releases a high forehand. The hand
# then chambers on the left and reverses the cutting plane for the return.
SWORD = (
    (0,   -34, -34, .360,  -42,  -9, 140),
    (.14, -65,  -8, .346,  -71,  12, 154),
    (.24, -86,  17, .341, -105,  32, 175),
    (.30, -93,  28, .338, -123,  46, 196),
    (.36, -70,  26, .368,  -97,  40, 217),
    (.42, -24,  17, .415,  -46,  20, 235),
    (.46,   6,   9, .389,    8,   2, 249),
    (.50,  31,  -6, .422,   53, -13, 251),
    (.56,  48, -21, .406,   84, -19, 255),
    (.60,  51, -18, .391,   96,  -7, 260),
    (.66,  63,  -1, .362,  107,  16, 252),
    (.72,  48,  18, .368,   78,  34, 200),
    (.78,  32,  14, .389,   41,  15, 154),
    (.82,  25,   7, .395,   -4,  -3, 116),
    (.88, -33, -14, .420,  -66, -17, 109),
    (.94, -66, -22, .446, -107, -15, 126),
    (.98, -69, -22, .420, -110, -21, 135),
    (1.10,-41, -31, .405,  -68, -25, 140),
    (1.23,-20, -34, .358,  -19,   7, 122),
    (1.36,-34, -34, .360,  -42,  -9, 140),
)
# The unarmed hand counters the cut, then clears the returning blade.
FREE = (
    (0,    4, -24, .30), (.20, -23, -14, .34), (.30, -15, -13, .37),
    (.42, 53, -21, .31), (.51, 99, -25, .36), (.61, 109, -21, .39),
    (.72, 88, -25, .32), (.81, 41, -28, .28), (.94, -15, -18, .34),
    (1.10,12, -27, .31), (1.24, 21, -28, .30), (1.36, 4, -24, .30),
)

def ease(u):
    v = min(1., max(0., u))
    return v*v*(3 - 2*v)

def sample(table, t):
    """Shape-preserving Hermite interpolation through every choreography key."""
    if t <= table[0][0]:
        return table[0][1:]
    if t >= table[-1][0]:
        return table[-1][1:]
    i = next(j for j in range(len(table)-1) if t <= table[j+1][0])
    a, b = table[i], table[i+1]
    dt = b[0]-a[0]
    u = (t-a[0])/dt
    def tangent(j, k):
        if j == 0 or j == len(table)-1:
            return 0.
        l, m, r = table[j-1:j+2]
        x = (m[k]-l[k])/(m[0]-l[0])
        y = (r[k]-m[k])/(r[0]-m[0])
        return 2*x*y/(x+y) if x*y > 0 else 0.
    return tuple(a[k]+(b[k]-a[k])*ease(u) + dt*u*(1-u)*(
        (1-u)*tangent(i,k)-u*tangent(i+1,k)) for k in range(1, len(a)))

def rot(axis, angle):
    return Quaternion(axis, radians(angle))

def aim(yaw, pitch):
    return rot(Z, yaw) @ rot(X, -pitch)

def frame_vector(yaw, pitch, length):
    return aim(yaw, pitch) @ (-Y*length)

def limb(start, end, pole, first, last):
    """Analytic two-link IK. No stretch and no singular straight knees."""
    direction = end-start
    distance = direction.length
    u = direction.normalized()
    side = (pole - u*pole.dot(u)).normalized()
    if distance < abs(first-last)+1e-5 or distance > first+last-1e-5 or side.length < .99:
        raise ValueError(f'IK target outside usable reach at {tuple(end)}')
    mid = (first*first-last*last+distance*distance)/(2*distance)
    return start + u*mid + side*sqrt(max(0, first*first-mid*mid))

def stance(side, t):
    """Only swing feet translate. Zero angular and vertical velocity on landing."""
    if side == 'R':
        start = Vector((-.191, -.089, .116))
        planted = Vector((-.205, -.536, .116))
        lift, land, back, reset, toe = .22, .42, 1.12, 1.30, -9
    else:
        start = Vector((.175, .060, .116))
        planted = Vector((.204, -.333, .116))
        lift, land, back, reset, toe = .52, .74, .96, 1.12, 11
    forward = t < back
    u = min(1., max(0., (t-lift)/(land-lift) if forward else (t-back)/(reset-back)))
    weight = ease(u) if forward else 1-ease(u)
    lift_amount = sin(pi*u)**2
    pos = start.lerp(planted, weight)
    pos.z += (.112 if forward else .098)*lift_amount
    angle = toe + (6 if side == 'R' else 4)*weight
    pitch = (1 if forward else -1)*26*lift_amount*cos(pi*u)
    return pos, rot(Z,angle) @ rot(X,pitch)

def cue_clock(path):
    data = json.loads(path.read_text(encoding='utf-8'))
    if data['schema'] != 'attack-cues/1' or data['timeUnit'] != 's':
        raise ValueError('Expected attack-cues/1, measured in seconds')
    shots = {entry['id']: entry for entry in data['cues']}
    if len(shots) != len(data['cues']):
        raise ValueError('Duplicate cue id')
    cuts = [shots['slash'], shots['second']]
    first, second = data['contacts']
    times = (0., cuts[0]['start'], first, cuts[0]['end'],
             cuts[1]['start'], second, cuts[1]['end'], data['duration'])
    if any(type(t) not in (int,float) for t in times):
        raise ValueError('Cue times must be numbers')
    if not all(x < y for x,y in zip(times, times[1:])) or not .6 <= times[-1] <= 5.0:
        raise ValueError('Two ordered blade intervals with a contact inside each are required')
    source = (0., .30, .46, .57, .66, .82, 1.01, 1.36)
    def clock(t):
        i = next((i for i in range(7) if t <= times[i+1]), 6)
        return source[i] + (source[i+1]-source[i])*(t-times[i])/(times[i+1]-times[i])
    return data['duration'], [first,second], clock

class Performance:
    """Solve absolute bone rotations first, then change to rest-local space."""

    def __init__(self, rig):
        bones = rig.data.bones
        self.rest = {b.name: b.head_local.copy() for b in bones}
        self.parent = {b.name: b.parent.name if b.parent else None for b in bones}
        self.axes = {b.name: b.matrix_local.to_quaternion() for b in bones}
        # Fail before baking if an unrelated character accidentally reaches this script.
        expected = {'root':None, 'pelvis':'root', 'spine':'pelvis', 'chest':'spine',
                    'neck':'chest', 'head':'neck', 'blade_base':'hand.R', 'blade_tip':'hand.R'}
        for side, _ in SIDES:
            for names in (('pelvis','thigh','shin','foot'), ('chest','clavicle','upper_arm','forearm','hand')):
                chain = [names[0]] + [name+'.'+side for name in names[1:]]
                expected.update(zip(chain[1:], chain[:-1]))
        for name,parent in expected.items():
            if name not in self.parent or self.parent[name] != parent:
                raise ValueError(f'Expected Ember bone {name} parented to {parent}')
        r = self.rest
        axis = (r['blade_tip'] - r['blade_base']).normalized()
        self.blade_rest_inverse = aim(degrees(atan2(axis.x, -axis.y)), degrees(asin(axis.z))).inverted()
        self.palm = bones['hand.R'].tail_local-r['hand.R']
        self.to_mid = (r['blade_base'] + r['blade_tip'])*.5 - r['hand.R']
        self.contact_offsets = {}
        # Small, smooth shoulder-to-wrist corrections place the edge on the same
        # mark in both swings. We never pin the blade to the victim, even on hit.
        for beat in BEATS:
            _, _, centre = self.solve('EmberRush', beat)
            self.contact_offsets[beat] = TARGET-centre

    def solve(self, clip, t):
        attacking = clip == 'EmberRush'
        guarding = clip == 'Guard'
        at = t if attacking else 0.
        phase = tau*t/(2.4 if clip == 'Idle' else 1.36)
        breath = 0. if attacking else 1-cos(phase)
        weight = 0. if attacking else sin(phase)
        pulse = ease(at/.18)*ease((1.36-at)/.23)
        x,y,z,hip,yaw,lean,bank,look = sample(BODY,at)
        wrist, lift, extension, bearing, elevation, roll = sample(SWORD,at)
        free = sample(FREE,at)
        if guarding:
            # Absorb each contact through the knees and shoulder girdle.
            recoil = sum(ease((t-beat+.02)/.07)*ease((beat+.25-t)/.20) for beat in BEATS)
            x,y,z = -.013, -.04 + .065*recoil, .53 - .051*recoil + .004*breath
            hip,yaw,lean,bank,look = 16, 23-13*recoil, 17-9*recoil, -3, -3*recoil
            wrist, lift, extension = -12, -10, .333-.055*recoil
            bearing, elevation, roll = 64+6*recoil, 42+7*recoil+weight, 294
            free = (-25, -17+14*recoil, .309)
        elif not attacking:
            x += weight*.009
            z += .005*breath
            yaw += weight*2
            lean -= breath
            lift += 2*breath
            bearing += 2*weight
            elevation += breath*2.5
            free = (4-weight*2, -24-2*weight, .30)

        r, d = self.rest, {'root': Quaternion()}
        d['pelvis'] = rot(Z,hip) @ rot(Y,bank*.27) @ rot(X,lean*.24)
        d['spine'] = rot(Z,hip*.4+yaw*.6) @ rot(Y,bank*.64) @ rot(X,lean*.72)
        d['chest'] = rot(Z,yaw) @ rot(Y,bank) @ rot(X,lean)
        d['neck'] = rot(Z,yaw*.42+look*.58) @ rot(Y,bank*.6) @ rot(X,lean*.45)
        d['head'] = rot(Z,look) @ rot(Y,bank*.32) @ rot(X,lean*.28+weight)
        pelvis = Vector((x,y,z))
        ankles = {}
        # The trajectory is subordinate to the planted feet. Limit pelvis height
        # to both legs' reach, with a little knee flexion left for clean reversals.
        for side, sign in SIDES:
            leg, shin, foot = (name+'.'+side for name in ('thigh','shin','foot'))
            ankles[side], d[foot] = stance(side, at)
            offset = d['pelvis'] @ (r[leg]-r['pelvis'])
            reach = ((r[leg]-r[shin]).length + (r[shin]-r[foot]).length)*.977
            dz2 = reach*reach - (pelvis+offset-ankles[side]).xy.length_squared
            if dz2 <= 0:
                raise ValueError(f'Foot {side} too far at {at:.3f}')
            pelvis.z = min(pelvis.z, ankles[side].z + sqrt(dz2)-offset.z)

        def child(name, parent_position):
            parent = self.parent[name]
            return parent_position + d[parent] @ (r[name]-r[parent])

        def bend(chain, start, end, pole, soft=False):
            a, b, c = chain
            before, after = r[b]-r[a], r[c]-r[b]
            if soft:
                axis = (end-start).normalized()
                palm = d[c] @ self.palm
                # The grip suggests the elbow's preferred plane. Blend it with
                # an outward pole to avoid crossing the torso on reversal.
                turn = degrees(atan2(axis.dot(pole.cross(-palm)),
                                     -pole.dot(palm)+pole.dot(axis)*palm.dot(axis)))
                pole = rot(axis,turn*.57) @ pole
            joint = limb(start, end, pole, before.length, after.length)
            d[a] = before.rotation_difference(joint-start)
            d[b] = after.rotation_difference(end-joint)
            if soft:
                # Parallel-transport the grip up the limb. Split the axial
                # rotation between shoulder, elbow and glove instead of
                # twisting a single wrist or collapsing the sleeve.
                d[b] = (d[c] @ after).rotation_difference(end-joint) @ d[c]
                d[a] = (d[b] @ before).rotation_difference(joint-start) @ d[b]
                relative = d[self.parent[a]].inverted() @ d[a]
                axial = Vector(relative[1:]).dot(before.normalized())
                # Keep this high guard and its recovery on one turn of the helix.
                turn = (degrees(2*atan2(axial,relative.w))+60)%360-60
                d[a] = d[a] @ rot(before,-.5*turn)
                d[b] = d[b] @ rot(after,-.16*turn)

        chest = child('chest', child('spine', pelvis))
        for side, sign in SIDES:
            leg = ['thigh.'+side, 'shin.'+side, 'foot.'+side]
            bend(leg, child(leg[0],pelvis), ankles[side], Vector((sign*.28,-1,.03)))
            clav, arm, fore, hand = (n+'.'+side for n in ('clavicle','upper_arm','forearm','hand'))
            d[clav] = d['chest'] @ rot(Y, -sign*max(0,lift)*.28 if side=='R' else 0)
            shoulder = child(arm, child(clav,chest))
            if side == 'R':
                d[hand] = aim(bearing,elevation) @ rot(Y,-roll) @ self.blade_rest_inverse
                end = shoulder + frame_vector(wrist,lift,extension)
                for beat, delta in self.contact_offsets.items():
                    end += delta*ease(1-abs(at-beat)/.11)
                centre = end + d[hand] @ self.to_mid
            else:
                end = shoulder + frame_vector(*free)
            bend((arm,fore,hand), shoulder, end, Vector((sign*.46,.35,-1)), side=='R')
            if side == 'L':
                d[hand] = d[fore]
            ear = 'ear.'+side
            if ear in r:
                drag = sample(BODY,at-.055)[4]-yaw
                fold = 5*weight - pulse*(12+13*sin(at*21+sign*.37))
                d[ear] = d['head'] @ rot(X,fold) @ rot(Y,sign*2*weight+drag*.25*pulse)

        # Delayed world-space arcs hold the silhouette through each reversal.
        for i in range(1,6):
            name = f'tail.{i:02d}'
            if name not in r:
                continue
            delayed = sample(BODY,at-.032*i)
            sway = sin(phase-.43*i) - sin(-.43*i)
            yaw_lag = (delayed[3]-7)*pulse
            swing = yaw_lag + (3+i*1.5)*sway - 10*pulse
            arch = 10+22*pulse+2.5*breath+2*sway
            d[name] = rot(Z,swing) @ rot(Y,-arch*.76) @ rot(X,arch)
        for i in range(1,4):
            name = f'scarf.{i:02d}'
            if name not in r:
                continue
            delayed = sample(BODY,at-.043*i)
            yaw_lag = yaw+(delayed[4]-yaw)*pulse
            wave = pulse*sin(at*17-i*.67)
            d[name] = rot(Z,yaw_lag) @ rot(Y,13*wave+3*weight) @ rot(X,12+26*pulse+9*wave+2*breath)
        return pelvis, d, centre

    def channels(self, clip, t):
        pelvis, world, _ = self.solve(clip,t)
        result = {('pelvis','location'): self.axes['pelvis'].inverted() @ (pelvis-self.rest['pelvis'])}
        for name, rotation in world.items():
            if name == 'root':
                continue
            basis = self.axes[name]
            parent = world[self.parent[name]]
            local = basis.inverted() @ parent.inverted() @ rotation @ basis
            result[name, 'rotation_quaternion'] = local.normalized()
        return result

def bake(rig, solver, clip, frames, fps, clock):
    values = {}
    for frame in range(frames+1):
        seconds = frame/fps
        t = clock(seconds) if clip!='Idle' else seconds
        for channel, value in solver.channels(clip,t).items():
            keys = values.setdefault(channel, [])
            if channel[1] == 'rotation_quaternion' and keys and keys[-1].dot(value) < 0:
                value.negate()
            keys.append(value)

    action = bpy.data.actions.new(clip)
    slot = action.slots.new('OBJECT', rig.name)
    layer = action.layers.new('Motion')
    bag = layer.strips.new(type='KEYFRAME').channelbag(slot, ensure=True)
    for (name,channel), keys in values.items():
        bone = rig.pose.bones[name]
        bone.rotation_mode = 'QUATERNION'
        for axis in range(len(keys[0])):
            curve = bag.fcurves.new(bone.path_from_id(channel), index=axis, group_name=name)
            curve.keyframe_points.add(len(keys))
            curve.keyframe_points.foreach_set('co', [v for frame,key in enumerate(keys) for v in (frame,key[axis])])
            for point in curve.keyframe_points:
                point.interpolation = 'LINEAR'
            curve.update()
    track = rig.animation_data_create().nla_tracks.new()
    track.name = clip
    strip = track.strips.new(clip, 0, action)
    strip.action_slot = slot
    strip.blend_type = 'REPLACE'
    strip.extrapolation = 'NOTHING'
    track.mute = clip != 'EmberRush'

def save_new(path):
    """Save to a private sibling, then publish atomically without overwriting."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name('.'+uuid4().hex+'.blend')
    try:
        result = bpy.ops.wm.save_as_mainfile(filepath=str(tmp), copy=True, compress=True, relative_remap=True)
        if 'FINISHED' not in result:
            raise OSError(f'Could not save {path}')
        os.link(tmp,path)
    finally:
        tmp.unlink(missing_ok=True)

def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--fps', type=int, choices=(50,100), default=50)
    parser.add_argument('--cues', type=Path, default=Path(__file__).resolve().parents[1]/'assets'/'attack.cues.json')
    args = parser.parse_args(argv)
    src, dest = args.input.resolve(strict=True), args.out.absolute()
    if os.path.lexists(dest):
        raise FileExistsError(dest)
    if src.suffix.lower()!='.blend' or dest.suffix.lower()!='.blend':
        raise ValueError('Use .blend files for input and output')
    duration, beats, clock = cue_clock(args.cues)
    fps = args.fps
    if any(abs(t*fps-round(t*fps))>1e-6 for t in [duration,*beats]):
        raise ValueError('Duration and contacts must fall on whole frames at this FPS')
    bpy.ops.wm.open_mainfile(filepath=str(src), load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    rigs = [obj for obj in scene.objects if obj.type=='ARMATURE']
    if len(rigs)!=1:
        raise ValueError('Expected one armature in the source scene')
    rig = rigs[0]
    if not rig.matrix_world.is_identity:
        raise ValueError('Apply the armature transform before baking')
    if rig.animation_data and (rig.animation_data.action or rig.animation_data.nla_tracks):
        raise ValueError('Expected an unanimated source armature')
    clips = {'Idle':2.4, 'Guard':duration, 'EmberRush':duration}
    if any(clip in bpy.data.actions for clip in clips):
        raise ValueError('Source file already has a matching action')
    solver = Performance(rig)
    scene.render.fps, scene.render.fps_base = fps, 1.
    scene.frame_start, scene.frame_end = 0, round(fps*duration)
    for clip, seconds in clips.items():
        bake(rig,solver,clip,round(fps*seconds),fps,clock)
    report = {'fps':fps, 'clips':clips, 'target':list(TARGET), 'contacts':[]}
    for t in beats:
        scene.frame_set(round(t*fps))
        bpy.context.view_layer.update()
        base, tip = [rig.matrix_world @ rig.pose.bones[k].head for k in ('blade_base','blade_tip')]
        error = ((base+tip)*.5-TARGET).length
        if error > .0001:
            raise RuntimeError(f'Contact error {error:.6f} m at {t}s')
        report['contacts'].append({'time':t, 'blade_base':list(base), 'blade_tip':list(tip), 'error':error})
    scene.frame_set(0)
    save_new(dest)
    print('EMBER_MOTION',json.dumps(report,ensure_ascii=False))

if __name__ == '__main__':
    main(sys.argv[sys.argv.index('--')+1:])
