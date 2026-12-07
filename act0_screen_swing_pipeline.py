import os
import math
import bpy
from mathutils import Vector, Quaternion, Euler, Matrix

try:
    from bpy_extras import anim_utils
except ImportError:
    anim_utils = None

FPS = 30
F_MIXAMO_IN = 10
F_MIXAMO_APEX = 25
F_MIXAMO_LAND = 46
F_MIXAMO_END = 57

SHOE_SOLE_OFFSET = 0.041
FIST_FLOOR_OFFSET = 0.038


def clamp(v, lo, hi):
    return max(lo, min(hi, v))

def smoothstep(t):
    t = clamp(t, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)

def ease_in_out_cubic(t):
    t = clamp(t, 0.0, 1.0)
    return 4.0 * t * t * t if t < 0.5 else 1.0 - ((-2.0 * t + 2.0) ** 3) / 2.0

def lerp(a, b, t):
    return a + (b - a) * t

def anat_quat(rx_deg=0.0, ry_deg=0.0, rz_deg=0.0):
    return Euler((math.radians(rx_deg), math.radians(ry_deg), math.radians(rz_deg)), 'XYZ').to_quaternion()

def set_bone_anat_rot(pb, q_anat, prev_quats=None):
    q_rest = pb.bone.matrix_local.to_quaternion()
    q_local = (q_rest.inverted() @ q_anat @ q_rest).normalized()
    if prev_quats is not None and pb.name in prev_quats:
        if q_local.dot(prev_quats[pb.name]) < 0.0:
            q_local = -q_local
    pb.rotation_mode = 'QUATERNION'
    pb.rotation_quaternion = q_local
    if prev_quats is not None:
        prev_quats[pb.name] = q_local.copy()

def set_bone_anat_loc(pb, delta_armature_vec):
    m_rest_inv = pb.bone.matrix_local.to_3x3().inverted()
    pb.location = m_rest_inv @ delta_armature_vec

def get_action_fcurves(id_datablock):
    ad = id_datablock.animation_data
    if not ad or not ad.action:
        return []
    act = ad.action
    if anim_utils is not None and hasattr(anim_utils, "action_get_channelbag_for_slot"):
        slot = getattr(ad, "action_slot", None)
        if slot is not None:
            cb = anim_utils.action_get_channelbag_for_slot(act, slot)
            if cb is not None:
                return list(cb.fcurves)
    if hasattr(act, "fcurves"):
        return list(act.fcurves)
    return []


FINGER_NAMES = ["Index", "Middle", "Ring", "Little"]

def apply_hand_preset(arm_obj, side, preset, blend=1.0, prev_quats=None):
    sign = 1.0 if side == 'R' else -1.0
    presets = {
        'RELAXED': [(18, 22, 15), (22, 26, 18), (28, 32, 22), (34, 38, 25)],
        'GRIP':    [(68, 82, 58), (72, 85, 62), (75, 86, 64), (74, 84, 62)],
        'OPEN':    [(8, 10, 6),   (6, 8, 5),    (10, 12, 8),  (14, 16, 10)],
    }
    curls = presets.get(preset, presets['RELAXED'])
    for idx, fname in enumerate(FINGER_NAMES):
        c1, c2, c3 = curls[idx]
        for seg, deg in enumerate([c1, c2, c3], start=1):
            pb = arm_obj.pose.bones.get(f"J_Bip_{side}_{fname}{seg}")
            if pb:
                set_bone_anat_rot(pb, anat_quat(0.0, sign * deg * blend, 0.0), prev_quats)
    thumb_cfg = {
        'RELAXED': [(10, 12, -15), (0, 14, -8), (0, 12, 0)],
        'GRIP':    [(22, 36, -42), (0, 38, -18), (0, 40, -10)],
        'OPEN':    [(-4, 4, 8),    (0, 2, 4),   (0, 0, 0)],
    }.get(preset, [(10, 12, -15), (0, 14, -8), (0, 12, 0)])
    for seg, (rx, ry, rz) in enumerate(thumb_cfg, start=1):
        pb = arm_obj.pose.bones.get(f"J_Bip_{side}_Thumb{seg}")
        if pb:
            set_bone_anat_rot(pb, anat_quat(rx * blend, sign * ry * blend, sign * rz * blend), prev_quats)


def ensure_mixamo_facing_plus_y(arm_obj):
    """Ensure Act0_Mixamo_FlipLand lands at X=0, Y=0 facing +Y (LeftArm.x < RightArm.x)."""
    scene = bpy.context.scene
    act = bpy.data.actions["Act0_Mixamo_FlipLand"]
    arm_obj.animation_data.action = act
    hips_pb = arm_obj.pose.bones["J_Bip_C_Hips"]
    mw = arm_obj.matrix_world
    m_rest_inv = hips_pb.bone.matrix_local.inverted()

    scene.frame_set(F_MIXAMO_LAND)
    bpy.context.view_layer.update()
    la = mw @ arm_obj.pose.bones['J_Bip_L_UpperArm'].head
    ra = mw @ arm_obj.pose.bones['J_Bip_R_UpperArm'].head
    if la.x > ra.x:
        R_z180 = Matrix.Rotation(math.radians(180.0), 4, 'Z')
        for f in range(1, F_MIXAMO_END + 1):
            scene.frame_set(f)
            bpy.context.view_layer.update()
            M_cur = hips_pb.bone.matrix_local @ hips_pb.matrix_basis
            hips_pb.matrix_basis = m_rest_inv @ (R_z180 @ M_cur)
            hips_pb.keyframe_insert("location", frame=f)
            hips_pb.keyframe_insert("rotation_quaternion", frame=f)

    # Center F_MIXAMO_LAND at X=0, Y=0
    scene.frame_set(F_MIXAMO_LAND)
    bpy.context.view_layer.update()
    land_w = mw @ hips_pb.head
    adj = hips_pb.bone.matrix_local.to_3x3().inverted() @ (
        mw.to_3x3().inverted() @ Vector((-land_w.x, -land_w.y, 0.0))
    )
    for f in range(1, F_MIXAMO_END + 1):
        scene.frame_set(f)
        hips_pb.location += adj
        hips_pb.keyframe_insert("location", frame=f)

    # Read exact entry state at F_MIXAMO_IN
    scene.frame_set(F_MIXAMO_IN)
    bpy.context.view_layer.update()
    in_hips_w = (mw @ hips_pb.head).copy()
    print(f"Mixamo entry F{F_MIXAMO_IN} Hips world:", tuple(round(x, 3) for x in in_hips_w))
    return in_hips_w


def build_fourth_wall_props(in_hips_w):
    scene = bpy.context.scene
    col = bpy.data.collections.get("02_Environment") or scene.collection

    # Screen plane perpendicular to Cam_Master (+Y), just in front of Mixamo entry
    scr_y = in_hips_w.y + 0.45
    scr_z = in_hips_w.z + 0.45

    scr = bpy.data.objects.get("FourthWall_Screen_Plane")
    if scr is None:
        bpy.ops.mesh.primitive_plane_add(size=1.2, location=(0.0, scr_y, scr_z), rotation=(math.radians(90.0), 0.0, 0.0))
        scr = bpy.context.active_object
        scr.name = "FourthWall_Screen_Plane"
        for c in list(scr.users_collection):
            c.objects.unlink(scr)
        col.objects.link(scr)
    scr.location = (0.0, scr_y, scr_z)
    scr.scale = (0.72, 1.28, 1.0)
    scr.hide_render = True

    def make_empty(name, loc):
        em = bpy.data.objects.get(name)
        if em is None:
            em = bpy.data.objects.new(name, None)
            em.empty_display_size = 0.08
            col.objects.link(em)
        em.location = loc
        return em

    grip_l = make_empty("Screen_Grip_L", Vector((-0.32, scr_y, scr_z + 0.38)))
    grip_r = make_empty("Screen_Grip_R", Vector((0.32, scr_y, scr_z + 0.38)))
    pole_l = make_empty("Arm_Pole_L", Vector((-0.45, scr_y - 0.6, scr_z + 0.1)))
    pole_r = make_empty("Arm_Pole_R", Vector((0.45, scr_y - 0.6, scr_z + 0.1)))

    # Breakthrough ripple ring at F44..58
    fx = bpy.data.objects.get("FX_Screen_Breakthrough")
    if fx is None:
        bpy.ops.mesh.primitive_circle_add(
            vertices=48, radius=1.0, fill_type='NGON',
            location=(0.0, scr_y, scr_z), rotation=(math.radians(90.0), 0.0, 0.0)
        )
        fx = bpy.context.active_object
        fx.name = "FX_Screen_Breakthrough"
        for c in list(fx.users_collection):
            c.objects.unlink(fx)
        col.objects.link(fx)
        mat = bpy.data.materials.new("Mat_ScreenBreak")
        mat.use_nodes = True
        nt = mat.node_tree
        nt.nodes.clear()
        out = nt.nodes.new("ShaderNodeOutputMaterial")
        mix = nt.nodes.new("ShaderNodeMixShader")
        transp = nt.nodes.new("ShaderNodeBsdfTransparent")
        emis = nt.nodes.new("ShaderNodeEmission")
        emis.inputs["Color"].default_value = (0.25, 0.85, 1.0, 1.0)
        emis.inputs["Strength"].default_value = 3.5
        tc = nt.nodes.new("ShaderNodeTexCoord")
        ln = nt.nodes.new("ShaderNodeVectorMath")
        ln.operation = 'LENGTH'
        rmp = nt.nodes.new("ShaderNodeValToRGB")
        rmp.color_ramp.elements[0].position = 0.78
        rmp.color_ramp.elements[0].color = (0, 0, 0, 1)
        em = rmp.color_ramp.elements.new(0.90)
        em.color = (1, 1, 1, 1)
        rmp.color_ramp.elements[2].position = 0.99
        rmp.color_ramp.elements[2].color = (0, 0, 0, 1)
        nt.links.new(tc.outputs["Object"], ln.inputs[0])
        nt.links.new(ln.outputs["Value"], rmp.inputs["Fac"])
        nt.links.new(rmp.outputs["Color"], mix.inputs["Fac"])
        nt.links.new(transp.outputs["BSDF"], mix.inputs[1])
        nt.links.new(emis.outputs["Emission"], mix.inputs[2])
        nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])
        fx.data.materials.append(mat)

    fx.location = (0.0, scr_y, scr_z)
    for f in range(1, 116):
        if f < 44 or f > 58:
            fx.scale = (0.001, 0.001, 1.0)
            fx.hide_viewport = True
            fx.hide_render = True
        else:
            u = smoothstep((f - 44) / 14.0)
            s = lerp(0.10, 0.95, u)
            fx.scale = (s, s, 1.0)
            fx.hide_viewport = False
            fx.hide_render = False
        fx.keyframe_insert("scale", frame=f)
        fx.keyframe_insert("hide_viewport", frame=f)
        fx.keyframe_insert("hide_render", frame=f)

    return grip_l, grip_r, pole_l, pole_r, scr


def build_screen_swing_action(arm_obj, in_hips_w, grip_l, grip_r, pole_l, pole_r):
    """Animate Act0_Screen_Swing (F1..58) with 2-bone Arm IK into F_mixamo_in."""
    scene = bpy.context.scene
    act = bpy.data.actions.new(name="Act0_Screen_Swing")
    act.use_fake_user = True
    arm_obj.animation_data.action = act

    for pb in arm_obj.pose.bones:
        for c in list(pb.constraints):
            pb.constraints.remove(c)
        pb.matrix_basis.identity()
        pb.rotation_mode = 'QUATERNION'
        pb.scale = (1.0, 1.0, 1.0)

    # Setup temporary 2-bone Arm IK
    ik_constraints = []
    for side, grip_em, pole_em in [('L', grip_l, pole_l), ('R', grip_r, pole_r)]:
        hand_pb = arm_obj.pose.bones[f"J_Bip_{side}_Hand"]
        ik = hand_pb.constraints.new(type='IK')
        ik.name = "ScreenGrip_IK"
        ik.target = grip_em
        ik.pole_target = pole_em
        ik.chain_count = 2
        ik.influence = 0.0
        ik_constraints.append(ik)

    hips_pb = arm_obj.pose.bones["J_Bip_C_Hips"]
    hips_rest_w = arm_obj.matrix_world @ hips_pb.bone.head_local

    # Pendulum pivot positioned so theta=+50 deg lands right at in_hips_w
    pend_r = 0.45
    theta_end = math.radians(50.0)
    p_bar = in_hips_w - Vector((0.0, pend_r * math.sin(theta_end), -pend_r * math.cos(theta_end)))

    prev_quats = {}
    body_bones = [
        "J_Bip_C_Spine", "J_Bip_C_Chest", "J_Bip_C_UpperChest",
        "J_Bip_C_Neck", "J_Bip_C_Head",
        "J_Bip_L_UpperLeg", "J_Bip_L_LowerLeg", "J_Bip_L_Foot",
        "J_Bip_R_UpperLeg", "J_Bip_R_LowerLeg", "J_Bip_R_Foot",
        "J_Bip_L_Shoulder", "J_Bip_L_UpperArm", "J_Bip_L_LowerArm", "J_Bip_L_Hand",
        "J_Bip_R_Shoulder", "J_Bip_R_UpperArm", "J_Bip_R_LowerArm", "J_Bip_R_Hand",
    ]

    for f in range(1, 59):
        if f <= 26:
            # Beat 1: Alive upside-down hang
            phase = 2.0 * math.pi * ((f - 1) / 26.0)
            theta_deg = 0.8 * math.sin(phase)
            ik_inf = 0.0
            hand_preset = 'RELAXED'
            knee_deg = -120.0
            hip_flex = 8.0
            spine_flex = 4.0
        elif f <= 38:
            # Beat 2: Reach up/out and grab screen edges
            u = smoothstep((f - 26) / 12.0)
            theta_deg = lerp(0.0, -25.0, u)
            ik_inf = u
            hand_preset = 'GRIP'
            knee_deg = -120.0
            hip_flex = lerp(8.0, 18.0, u)
            spine_flex = lerp(4.0, -14.0, u)
        elif f <= 54:
            # Beat 3: Swing forward & through the screen plane
            u = ease_in_out_cubic((f - 38) / 16.0)
            theta_deg = lerp(-25.0, 50.0, u)
            ik_inf = 1.0
            hand_preset = 'GRIP'
            knee_deg = lerp(-120.0, -45.0, smoothstep((f - 46) / 8.0))
            hip_flex = lerp(18.0, 35.0, u)
            spine_flex = lerp(-14.0, 10.0, u)
        else:
            # Beat 4: Screen release (4 frames) into Mixamo launch
            u = smoothstep((f - 54) / 4.0)
            theta_deg = 50.0
            ik_inf = 1.0 - u
            hand_preset = 'OPEN'
            knee_deg = lerp(-45.0, -25.0, u)
            hip_flex = 35.0
            spine_flex = 10.0

        theta = math.radians(theta_deg)
        hips_w = p_bar + Vector((0.0, pend_r * math.sin(theta), -pend_r * math.cos(theta)))
        set_bone_anat_loc(hips_pb, arm_obj.matrix_world.to_3x3().inverted() @ (hips_w - hips_rest_w))
        set_bone_anat_rot(hips_pb, anat_quat(-theta_deg, 180.0, 0.0), prev_quats)

        for k in ["J_Bip_C_Spine", "J_Bip_C_Chest", "J_Bip_C_UpperChest"]:
            set_bone_anat_rot(arm_obj.pose.bones[k], anat_quat(spine_flex, 0.0, 0.0), prev_quats)
        set_bone_anat_rot(arm_obj.pose.bones["J_Bip_C_Neck"], anat_quat(4.0, 0.0, 0.0), prev_quats)
        set_bone_anat_rot(arm_obj.pose.bones["J_Bip_C_Head"], anat_quat(6.0, 0.0, 0.0), prev_quats)

        for s, sgn in [('L', 1.0), ('R', -1.0)]:
            set_bone_anat_rot(arm_obj.pose.bones[f"J_Bip_{s}_UpperLeg"], anat_quat(hip_flex, 0.0, 2.0 * sgn), prev_quats)
            set_bone_anat_rot(arm_obj.pose.bones[f"J_Bip_{s}_LowerLeg"], anat_quat(knee_deg, 0.0, 0.0), prev_quats)
            set_bone_anat_rot(arm_obj.pose.bones[f"J_Bip_{s}_Foot"], anat_quat(-22.0, 0.0, 0.0), prev_quats)
            set_bone_anat_rot(arm_obj.pose.bones[f"J_Bip_{s}_Shoulder"], anat_quat(0.0, -8.0 * sgn, -6.0 * sgn), prev_quats)
            set_bone_anat_rot(arm_obj.pose.bones[f"J_Bip_{s}_UpperArm"], anat_quat(0.0, 78.0 * sgn, 0.0), prev_quats)
            set_bone_anat_rot(arm_obj.pose.bones[f"J_Bip_{s}_LowerArm"], anat_quat(0.0, 0.0, -8.0 * sgn), prev_quats)
            set_bone_anat_rot(arm_obj.pose.bones[f"J_Bip_{s}_Hand"], anat_quat(0.0, 0.0, 0.0), prev_quats)

        apply_hand_preset(arm_obj, 'L', hand_preset, 1.0, prev_quats)
        apply_hand_preset(arm_obj, 'R', hand_preset, 1.0, prev_quats)

        for ik in ik_constraints:
            ik.influence = ik_inf
            ik.keyframe_insert("influence", frame=f)

        hips_pb.keyframe_insert("location", frame=f)
        hips_pb.keyframe_insert("rotation_quaternion", frame=f)
        for bn in body_bones:
            arm_obj.pose.bones[bn].keyframe_insert("rotation_quaternion", frame=f)
        for side in ('L', 'R'):
            for fname in FINGER_NAMES + ["Thumb"]:
                for seg in (1, 2, 3):
                    fpb = arm_obj.pose.bones.get(f"J_Bip_{side}_{fname}{seg}")
                    if fpb:
                        fpb.keyframe_insert("rotation_quaternion", frame=f)

    # Visual-key bake Act0_Screen_Swing so IK is baked and constraints removed
    bpy.ops.object.select_all(action='DESELECT')
    arm_obj.select_set(True)
    bpy.context.view_layer.objects.active = arm_obj
    bpy.ops.object.mode_set(mode='POSE')
    bpy.ops.pose.select_all(action='SELECT')
    bpy.ops.nla.bake(
        frame_start=1, frame_end=58, step=1,
        only_selected=True, visual_keying=True,
        clear_constraints=True, use_current_action=True,
        bake_types={'POSE'},
    )
    bpy.ops.object.mode_set(mode='OBJECT')
    print("Baked Act0_Screen_Swing (F1..58) with visual keying.")
    return act


def merge_nla_and_clamp(arm_obj, act_swing, act_mixamo):
    scene = bpy.context.scene
    ad = arm_obj.animation_data
    ad.action = None
    for tr in list(ad.nla_tracks):
        ad.nla_tracks.remove(tr)

    t1 = ad.nla_tracks.new()
    t1.name = "Track_Screen_Swing"
    s1 = t1.strips.new("ScreenSwing", 1, act_swing)
    s1.extrapolation = 'HOLD_FORWARD'

    # 7-frame cross-fade overlap starting at F52, trimmed to start at F_MIXAMO_IN
    t2 = ad.nla_tracks.new()
    t2.name = "Track_Mixamo_FlipLand"
    s2 = t2.strips.new("MixamoFlipLand", 52, act_mixamo)
    s2.action_frame_start = F_MIXAMO_IN
    s2.action_frame_end = F_MIXAMO_END
    s2.blend_type = 'REPLACE'
    s2.blend_in = 7.0
    s2.extrapolation = 'HOLD_FORWARD'

    # Total merged range: F1 .. 52 + (57-10) = F99, plus hold to F115
    total_end = 115
    scene.frame_start = 1
    scene.frame_end = total_end

    bpy.ops.object.select_all(action='DESELECT')
    arm_obj.select_set(True)
    bpy.context.view_layer.objects.active = arm_obj
    bpy.ops.object.mode_set(mode='POSE')
    bpy.ops.pose.select_all(action='SELECT')
    bpy.ops.nla.bake(
        frame_start=1, frame_end=total_end, step=1,
        only_selected=True, visual_keying=True,
        clear_constraints=True, use_current_action=False,
        bake_types={'POSE'},
    )
    bpy.ops.object.mode_set(mode='OBJECT')

    merged_act = arm_obj.animation_data.action
    merged_act.name = "Act0_Final_Merged"
    merged_act.use_fake_user = True
    for tr in list(ad.nla_tracks):
        ad.nla_tracks.remove(tr)

    # Exact Z=0.000m floor clamping from touchdown (F88..115) + hero look-up hold
    hips_pb = arm_obj.pose.bones["J_Bip_C_Hips"]
    neck_pb = arm_obj.pose.bones["J_Bip_C_Neck"]
    head_pb = arm_obj.pose.bones["J_Bip_C_Head"]
    mw = arm_obj.matrix_world

    for f in range(88, total_end + 1):
        scene.frame_set(f)
        bpy.context.view_layer.update()
        # Smooth hero look-up F96..112
        if f >= 96:
            u = smoothstep((f - 96) / 14.0)
            neck_pb.rotation_quaternion = neck_pb.rotation_quaternion.slerp(anat_quat(12.0, 0.0, 0.0), u * 0.45)
            head_pb.rotation_quaternion = head_pb.rotation_quaternion.slerp(anat_quat(22.0, 0.0, 0.0), u * 0.55)
            neck_pb.keyframe_insert("rotation_quaternion", frame=f)
            head_pb.keyframe_insert("rotation_quaternion", frame=f)

        lows = []
        for cname, off in [("J_Bip_L_ToeBase", SHOE_SOLE_OFFSET), ("J_Bip_R_ToeBase", SHOE_SOLE_OFFSET), ("J_Bip_R_Hand", FIST_FLOOR_OFFSET)]:
            cpb = arm_obj.pose.bones.get(cname)
            if cpb:
                lows.append((mw @ cpb.head).z - off)
        if lows:
            z_fix = -min(lows)
            adj = hips_pb.bone.matrix_local.to_3x3().inverted() @ (mw.to_3x3().inverted() @ Vector((0.0, 0.0, z_fix)))
            hips_pb.location += adj
            hips_pb.keyframe_insert("location", frame=f)

    print("Merged NLA into Act0_Final_Merged (F1..115).")
    return merged_act


def bake_secondary_physics_and_face(arm_obj):
    scene = bpy.context.scene
    start_f, end_f = scene.frame_start, scene.frame_end

    # Critically damped hair & coat spring
    hair_bones = [pb for pb in arm_obj.pose.bones if "HairJ" in pb.name]
    coat_bones = [pb for pb in arm_obj.pose.bones if "CoatSkirt" in pb.name]
    def depth(pb):
        d, p = 0, pb.parent
        while p:
            d += 1
            p = p.parent
        return d
    hair_bones.sort(key=depth)
    coat_bones.sort(key=depth)

    head_pb = arm_obj.pose.bones["J_Bip_C_Head"]
    head_pos = {}
    for f in range(start_f, end_f + 1):
        scene.frame_set(f)
        bpy.context.view_layer.update()
        head_pos[f] = (arm_obj.matrix_world @ head_pb.head).copy()

    dt = 1.0 / FPS
    sub_dt = dt / 3.0
    spring_pull = Vector((0.0, 0.0, -1.0))
    spring_vel = Vector((0.0, 0.0, 0.0))
    prev_quats = {}

    for f in range(start_f, end_f + 1):
        scene.frame_set(f)
        bpy.context.view_layer.update()
        p_prev = head_pos[max(start_f, f - 1)]
        p_curr = head_pos[f]
        p_next = head_pos[min(end_f, f + 1)]
        v_head = (p_next - p_prev) / (2.0 * dt)
        a_head = (p_next - 2.0 * p_curr + p_prev) / (dt * dt)
        if a_head.length > 30.0:
            a_head = a_head.normalized() * 30.0

        target_pull = Vector((0.0, 0.0, -9.81)) - v_head * 1.15 - a_head * 0.25
        target_pull = target_pull.normalized() if target_pull.length > 1e-4 else Vector((0.0, 0.0, -1.0))

        for _ in range(3):
            force = (target_pull - spring_pull) * 28.0 - spring_vel * 8.5
            spring_vel += force * sub_dt
            spring_pull += spring_vel * sub_dt
            if spring_pull.length > 1e-4:
                spring_pull.normalize()

        for pb in hair_bones:
            is_root = (pb.parent and pb.parent.name == "J_Bip_C_Head")
            is_mid = (not is_root and pb.parent and pb.parent.parent and pb.parent.parent.name == "J_Bip_C_Head")
            max_deg, gain = (22.0, 0.65) if is_root else ((11.0, 0.45) if is_mid else (6.0, 0.30))
            m_p = arm_obj.matrix_world @ (pb.parent.matrix if pb.parent else Matrix.Identity(4))
            rest_dir = (m_p.to_3x3() @ Vector((0.0, 0.0, -1.0))).normalized()
            angle = math.acos(clamp(rest_dir.dot(spring_pull), -1.0, 1.0))
            ca = min(angle * gain, math.radians(max_deg))
            ax = rest_dir.cross(spring_pull)
            if ca > 1e-4 and ax.length > 1e-5:
                qd = Quaternion(ax.normalized(), ca)
                qb = (arm_obj.matrix_world @ pb.matrix).to_quaternion()
                ql = (qb.inverted() @ qd @ qb).normalized()
            else:
                ql = Quaternion((1, 0, 0, 0))
            if pb.name in prev_quats and ql.dot(prev_quats[pb.name]) < 0.0:
                ql = -ql
            pb.rotation_mode = 'QUATERNION'
            pb.rotation_quaternion = ql
            prev_quats[pb.name] = ql.copy()
            pb.keyframe_insert("rotation_quaternion", frame=f)

        grav = Vector((0.0, 0.0, -1.0))
        for pb in coat_bones:
            m_p = arm_obj.matrix_world @ (pb.parent.matrix if pb.parent else Matrix.Identity(4))
            rest_dir = (m_p.to_3x3() @ Vector((0.0, 0.0, -1.0))).normalized()
            angle = math.acos(clamp(rest_dir.dot(grav), -1.0, 1.0))
            ca = min(angle * 0.45, math.radians(28.0))
            ax = rest_dir.cross(grav)
            if ca > 1e-4 and ax.length > 1e-5:
                qd = Quaternion(ax.normalized(), ca)
                qb = (arm_obj.matrix_world @ pb.matrix).to_quaternion()
                ql = (qb.inverted() @ qd @ qb).normalized()
            else:
                ql = Quaternion((1, 0, 0, 0))
            if pb.name in prev_quats and ql.dot(prev_quats[pb.name]) < 0.0:
                ql = -ql
            pb.rotation_mode = 'QUATERNION'
            pb.rotation_quaternion = ql
            prev_quats[pb.name] = ql.copy()
            pb.keyframe_insert("rotation_quaternion", frame=f)

    # Facial expressions
    face_obj = next((o for o in bpy.data.objects if o.type == 'MESH' and o.name.startswith('Face')), None)
    if face_obj and face_obj.data.shape_keys:
        kb = face_obj.data.shape_keys.key_blocks
        def sk(name, val, fr):
            if name in kb:
                kb[name].value = val
                kb[name].keyframe_insert("value", frame=fr)
        for s in ["Fcl_EYE_Close", "Fcl_ALL_Joy", "Fcl_ALL_Fun", "Fcl_BRW_Angry"]:
            sk(s, 0.0, 1)
        sk("Fcl_ALL_Joy", 0.35, 1)
        sk("Fcl_ALL_Joy", 0.35, 26)
        sk("Fcl_ALL_Joy", 0.0, 34)
        for bf in [14, 108]:
            sk("Fcl_EYE_Close", 0.0, bf - 2)
            sk("Fcl_EYE_Close", 1.0, bf)
            sk("Fcl_EYE_Close", 0.0, bf + 3)
        sk("Fcl_BRW_Angry", 0.45, 36)
        sk("Fcl_BRW_Angry", 0.55, 88)
        sk("Fcl_BRW_Angry", 0.15, 110)
        sk("Fcl_EYE_Close", 0.0, 87)
        sk("Fcl_EYE_Close", 0.50, 89)
        sk("Fcl_EYE_Close", 0.0, 92)
        sk("Fcl_ALL_Fun", 0.0, 96)
        sk("Fcl_ALL_Fun", 0.55, 110)


def setup_cinema_camera(arm_obj, scr):
    scene = bpy.context.scene
    scene.render.resolution_x = 1920
    scene.render.resolution_y = 1080
    scene.render.fps = FPS

    cam = bpy.data.objects["Cam_Master"]
    cam.constraints.clear()
    cam.data.sensor_fit = 'VERTICAL'
    cam.data.sensor_height = 24.0
    cam.data.clip_start = 0.05
    cam.rotation_mode = 'XYZ'

    hips_pb = arm_obj.pose.bones["J_Bip_C_Hips"]
    head_pb = arm_obj.pose.bones["J_Bip_C_Head"]
    dt = 1.0 / FPS
    omega = 1.0 / 0.08
    tgt_pos = Vector((0.0, scr.location.y, scr.location.z))
    tgt_vel = Vector((0.0, 0.0, 0.0))

    for f in range(scene.frame_start, scene.frame_end + 1):
        scene.frame_set(f)
        bpy.context.view_layer.update()
        hw = arm_obj.matrix_world @ hips_pb.head
        hdw = arm_obj.matrix_world @ head_pb.head

        if f <= 38:
            # Close right behind FourthWall_Screen_Plane so hands visibly grip screen edges
            cam_loc = Vector((0.0, scr.location.y + 1.85, scr.location.z - 0.10))
            desired_tgt = Vector((0.0, hw.y, (hw.z + hdw.z) * 0.5))
            lens = 26.0
        elif f <= 68:
            # Dolly back-and-down as she swings through screen into flip apex
            u = ease_in_out_cubic((f - 38) / 30.0)
            cam_loc = Vector((0.0, lerp(scr.location.y + 1.85, 2.85, u), lerp(scr.location.z - 0.10, 0.75, u)))
            desired_tgt = Vector((0.0, hw.y, hw.z - 0.18))
            lens = lerp(26.0, 24.0, u)
        elif f < 88:
            # Whip-tilt downward to catch landing
            u = ease_in_out_cubic((f - 68) / 20.0)
            cam_loc = Vector((0.0, lerp(2.85, 2.45, u), lerp(0.75, 0.65, u)))
            desired_tgt = Vector((0.0, hw.y, lerp(hw.z - 0.18, 0.66, u)))
            lens = lerp(24.0, 30.0, u)
        else:
            # Impact jolt + hero framing inside 9:16 safe zone
            u_r = smoothstep((f - 88) / 14.0)
            jolt = -0.045 if f == 88 else (-0.02 if f == 89 else (0.015 if f == 90 else 0.0))
            cam_loc = Vector((0.05 * u_r, lerp(2.45, 2.30, u_r), 0.65 + jolt))
            desired_tgt = Vector((0.0, hw.y, lerp(0.66, 0.72, u_r)))
            lens = lerp(30.0, 36.0, u_r)

        if f == 1:
            tgt_pos = desired_tgt.copy()
        else:
            acc = (desired_tgt - tgt_pos) * (omega * omega) - tgt_vel * (2.0 * omega)
            tgt_vel += acc * dt
            tgt_pos += tgt_vel * dt

        rot_q = (tgt_pos - cam_loc).normalized().to_track_quat('-Z', 'Y')
        cam.location = cam_loc
        cam.rotation_euler = rot_q.to_euler('XYZ')
        cam.data.lens = lens
        cam.keyframe_insert("location", frame=f)
        cam.keyframe_insert("rotation_euler", frame=f)
        cam.data.keyframe_insert("lens", frame=f)


def run_all():
    arm_obj = bpy.data.objects["Armature"]
    in_hips_w = ensure_mixamo_facing_plus_y(arm_obj)
    grip_l, grip_r, pole_l, pole_r, scr = build_fourth_wall_props(in_hips_w)
    act_swing = build_screen_swing_action(arm_obj, in_hips_w, grip_l, grip_r, pole_l, pole_r)
    act_mixamo = bpy.data.actions["Act0_Mixamo_FlipLand"]
    merged_act = merge_nla_and_clamp(arm_obj, act_swing, act_mixamo)
    bake_secondary_physics_and_face(arm_obj)
    setup_cinema_camera(arm_obj, scr)

    for id_db in (arm_obj, bpy.data.objects["Cam_Master"], bpy.data.objects["Cam_Master"].data):
        for fc in get_action_fcurves(id_db):
            for kp in fc.keyframe_points:
                kp.interpolation = 'BEZIER'
                kp.handle_left_type = 'AUTO_CLAMPED'
                kp.handle_right_type = 'AUTO_CLAMPED'

    bpy.context.scene.frame_set(36)
    bpy.context.view_layer.update()
    print("SUCCESS: Full Screen-Swing + Mixamo Backflip merged (F1..115).")

if __name__ == "__main__":
    run_all()
