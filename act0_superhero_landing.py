import bpy
import math
from mathutils import Vector, Quaternion, Euler, Matrix

# Blender 5.0+ Slotted Action / Channelbag support (falls back cleanly on 4.x)
try:
    from bpy_extras import anim_utils
except ImportError:
    anim_utils = None

# ==============================================================================
# CONFIGURATION
# ==============================================================================
FPS = 30
FRAME_START = 1
FRAME_DISMOUNT = 58        # Keep VRoid_KneeHang frames 1..58, start anticipation at 59
FRAME_UNHOOK = 68          # Knees release pole
FRAME_APEX = 82            # Tightest mid-air tuck + twist midpoint
FRAME_IMPACT = 102         # 3-point superhero landing contact with Z=0.0
FRAME_END = 120

USE_EXTRA_ANIME_FLIP = False   # False = realistic Back-Half (180° pitch + 180° twist)
                               # True  = superhero 1.5 somersault (540° pitch + 180° twist)

GRAVITY = 9.81
SHOE_SOLE_OFFSET = 0.041       # Measured from GLB: ToeBase Y=0.0408m, Shoes min Y=0.000m
FIST_FLOOR_OFFSET = 0.038      # Knuckle clearance so right fist rests flush on Z=0.0
ARMATURE_NAME = "Armature"
FACE_MESH_NAME = "Face"


# ==============================================================================
# 1. MATH & BLENDER 5.2 UTILITIES
# ==============================================================================
def clamp(v, lo, hi):
    return max(lo, min(hi, v))

def smoothstep(t):
    t = clamp(t, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)

def ease_in_quad(t):
    t = clamp(t, 0.0, 1.0)
    return t * t

def ease_out_cubic(t):
    t = clamp(t, 0.0, 1.0)
    return 1.0 - (1.0 - t) ** 3

def ease_in_out_cubic(t):
    t = clamp(t, 0.0, 1.0)
    return 4 * t * t * t if t < 0.5 else 1 - ((-2 * t + 2) ** 3) / 2

def lerp(a, b, t):
    return a + (b - a) * t

def lerp_vec(v1, v2, t):
    return v1.lerp(v2, clamp(t, 0.0, 1.0))

def anat_quat(rx_deg=0.0, ry_deg=0.0, rz_deg=0.0):
    """
    Anatomical rotation in JULI-E's exact Blender Rest Frame:
      +X = Character Right  (+X pitch: legs swing forward, torso leans back)
      +Y = Character Forward (+Y roll: right arm/fingers curl downward toward -Z)
      +Z = Character Up      (+Z yaw: turns left)
    """
    return Euler((math.radians(rx_deg), math.radians(ry_deg), math.radians(rz_deg)), 'XYZ').to_quaternion()

def set_bone_anat_rot(arm_obj, pb, q_anat, prev_quats=None):
    """
    Applies an anatomical rotation q_anat cleanly regardless of VRoid/glTF bone roll:
      Q_local = Q_rest^-1 * Q_anat * Q_rest
    Also enforces quaternion dot-product continuity so bones never flip 360° between frames.
    """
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
    """Translates a disconnected bone (e.g., Hips) by a delta vector in Armature space."""
    m_rest_inv = pb.bone.matrix_local.to_3x3().inverted()
    pb.location = m_rest_inv @ delta_armature_vec

def get_action_fcurves(id_datablock):
    """Blender 5.2 Channelbag-safe F-curve accessor with Blender 4.x fallback."""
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


# ==============================================================================
# 2. HAND & FACIAL EXPRESSION HELPERS (CALIBRATED TO THIS GLB)
# ==============================================================================
FINGER_NAMES = ["Index", "Middle", "Ring", "Little"]

def apply_hand_preset(arm_obj, side, preset, blend=1.0, prev_quats=None):
    """
    side: 'L' or 'R'
    preset: 'RELAXED', 'FIST', 'SPREAD_BALANCE', 'TUCK_GRAB'
    Right fingers (+X) curl palmward (-Z) via +Y rotation;
    Left fingers (-X) curl palmward (-Z) via -Y rotation.
    """
    sign = 1.0 if side == 'R' else -1.0

    presets = {
        'RELAXED':        [(18, 22, 15), (22, 26, 18), (28, 32, 22), (34, 38, 25)],
        'FIST':           [(82, 95, 72), (86, 98, 76), (88, 98, 76), (86, 95, 72)],
        'TUCK_GRAB':      [(55, 68, 45), (58, 70, 48), (62, 72, 50), (65, 75, 52)],
        'SPREAD_BALANCE': [(6, 8, 5),    (5, 8, 5),    (8, 10, 6),   (12, 14, 8)],
    }
    curls = presets.get(preset, presets['RELAXED'])

    for idx, fname in enumerate(FINGER_NAMES):
        c1, c2, c3 = curls[idx]
        splay = 0.0
        if preset == 'SPREAD_BALANCE':
            splay = (idx - 1.5) * 6.0 * sign
        for seg, deg in enumerate([c1, c2, c3], start=1):
            bname = f"J_Bip_{side}_{fname}{seg}"
            pb = arm_obj.pose.bones.get(bname)
            if not pb:
                continue
            q_target = anat_quat(0.0, sign * deg * blend, (splay if seg == 1 else 0.0) * blend)
            set_bone_anat_rot(arm_obj, pb, q_target, prev_quats)

    thumb_cfg = {
        'RELAXED':        [(10, 12, -15), (0, 14, -8),  (0, 12, 0)],
        'FIST':           [(28, 42, -55), (0, 48, -25), (0, 52, -15)],
        'TUCK_GRAB':      [(18, 28, -35), (0, 30, -15), (0, 28, -5)],
        'SPREAD_BALANCE': [(-8, -10, 15), (0, -5, 10),  (0, 0, 0)],
    }.get(preset, [(10, 12, -15), (0, 14, -8), (0, 12, 0)])

    for seg, (rx, ry, rz) in enumerate(thumb_cfg, start=1):
        pb = arm_obj.pose.bones.get(f"J_Bip_{side}_Thumb{seg}")
        if pb:
            q_t = anat_quat(rx * blend, sign * ry * blend, sign * rz * blend)
            set_bone_anat_rot(arm_obj, pb, q_t, prev_quats)

def keyframe_face_expressions(face_obj):
    """Animates JULI-E's exact GLB facial morph targets across the flip & landing."""
    if not face_obj or not face_obj.data.shape_keys:
        return
    kb = face_obj.data.shape_keys.key_blocks

    def set_sk(name, val, frame):
        if name in kb:
            kb[name].value = val
            kb[name].keyframe_insert(data_path="value", frame=frame)

    for sk in ["Fcl_EYE_Close", "Fcl_ALL_Joy", "Fcl_ALL_Fun", "Fcl_ALL_Surprised",
               "Fcl_BRW_Angry", "Fcl_MTH_Fun", "Fcl_MTH_Close"]:
        set_sk(sk, 0.0, FRAME_START)

    for blink_f in [24, 54, 110]:
        set_sk("Fcl_EYE_Close", 0.0, blink_f - 2)
        set_sk("Fcl_EYE_Close", 1.0, blink_f)
        set_sk("Fcl_EYE_Close", 0.0, blink_f + 3)

    set_sk("Fcl_ALL_Joy", 0.35, 1)
    set_sk("Fcl_ALL_Joy", 0.35, 56)
    set_sk("Fcl_ALL_Joy", 0.0, 66)

    set_sk("Fcl_BRW_Angry", 0.0, 62)
    set_sk("Fcl_BRW_Angry", 0.45, 70)
    set_sk("Fcl_BRW_Angry", 0.65, FRAME_IMPACT)
    set_sk("Fcl_BRW_Angry", 0.25, 114)
    set_sk("Fcl_BRW_Angry", 0.0, 120)

    set_sk("Fcl_EYE_Close", 0.0, FRAME_IMPACT - 1)
    set_sk("Fcl_EYE_Close", 0.55, FRAME_IMPACT + 1)
    set_sk("Fcl_EYE_Close", 0.0, FRAME_IMPACT + 5)

    set_sk("Fcl_ALL_Fun", 0.0, 108)
    set_sk("Fcl_ALL_Fun", 0.55, 116)
    set_sk("Fcl_ALL_Fun", 0.60, 120)


# ==============================================================================
# 3. ANATOMICAL KEY POSE LIBRARY (ALL IN CLEAN REST-RELATIVE DEGREES)
# ==============================================================================
def get_key_poses():
    return {
        "anticipation": {
            "J_Bip_C_Spine":       (-18, 0, 0),
            "J_Bip_C_Chest":       (-16, 0, 0),
            "J_Bip_C_UpperChest":  (-12, 0, 0),
            "J_Bip_C_Neck":        (-10, 0, 0),
            "J_Bip_C_Head":        (-12, 0, 0),
            "J_Bip_L_UpperLeg":    (22, 0, 4),
            "J_Bip_L_LowerLeg":    (-122, 0, 0),
            "J_Bip_L_Foot":        (-30, 0, 0),
            "J_Bip_R_UpperLeg":    (22, 0, -4),
            "J_Bip_R_LowerLeg":    (-122, 0, 0),
            "J_Bip_R_Foot":        (-30, 0, 0),
            "J_Bip_L_Shoulder":    (0, 8, -8),
            "J_Bip_L_UpperArm":    (-15, -45, -28),
            "J_Bip_L_LowerArm":    (0, 0, -68),
            "J_Bip_L_Hand":        (0, -10, 0),
            "J_Bip_R_Shoulder":    (0, -8, 8),
            "J_Bip_R_UpperArm":    (-15, 45, 28),
            "J_Bip_R_LowerArm":    (0, 0, 68),
            "J_Bip_R_Hand":        (0, 10, 0),
        },
        "unhook_launch": {
            "J_Bip_C_Spine":       (12, 0, 0),
            "J_Bip_C_Chest":       (14, 0, 0),
            "J_Bip_C_UpperChest":  (10, 0, 0),
            "J_Bip_C_Neck":        (8, 0, 0),
            "J_Bip_C_Head":        (12, 0, 0),
            "J_Bip_L_UpperLeg":    (18, 0, 6),
            "J_Bip_L_LowerLeg":    (-28, 0, 0),
            "J_Bip_L_Foot":        (-35, 0, 0),
            "J_Bip_R_UpperLeg":    (26, 0, -6),
            "J_Bip_R_LowerLeg":    (-35, 0, 0),
            "J_Bip_R_Foot":        (-35, 0, 0),
            "J_Bip_L_Shoulder":    (0, -12, 10),
            "J_Bip_L_UpperArm":    (20, 40, 22),
            "J_Bip_L_LowerArm":    (0, 0, -35),
            "J_Bip_L_Hand":        (0, 0, 0),
            "J_Bip_R_Shoulder":    (0, 12, -10),
            "J_Bip_R_UpperArm":    (20, -40, -22),
            "J_Bip_R_LowerArm":    (0, 0, 35),
            "J_Bip_R_Hand":        (0, 0, 0),
        },
        "tuck_apex": {
            "J_Bip_C_Spine":       (-24, 0, 4),
            "J_Bip_C_Chest":       (-26, 0, 6),
            "J_Bip_C_UpperChest":  (-20, 0, 6),
            "J_Bip_C_Neck":        (-14, 0, 0),
            "J_Bip_C_Head":        (-18, 0, 0),
            "J_Bip_L_UpperLeg":    (112, 0, 10),
            "J_Bip_L_LowerLeg":    (-128, 0, 0),
            "J_Bip_L_Foot":        (-32, 0, 0),
            "J_Bip_R_UpperLeg":    (106, 0, -10),
            "J_Bip_R_LowerLeg":    (-124, 0, 0),
            "J_Bip_R_Foot":        (-32, 0, 0),
            "J_Bip_L_Shoulder":    (0, -8, -14),
            "J_Bip_L_UpperArm":    (18, -52, -58),
            "J_Bip_L_LowerArm":    (-20, 0, -95),
            "J_Bip_L_Hand":        (0, -12, -15),
            "J_Bip_R_Shoulder":    (0, 8, 14),
            "J_Bip_R_UpperArm":    (18, 52, 58),
            "J_Bip_R_LowerArm":    (-20, 0, 95),
            "J_Bip_R_Hand":        (0, 12, 15),
        },
        "open_spot": {
            "J_Bip_C_Spine":       (-14, 0, -6),
            "J_Bip_C_Chest":       (-12, 0, -8),
            "J_Bip_C_UpperChest":  (-8, 0, -6),
            "J_Bip_C_Neck":        (-12, 0, 6),
            "J_Bip_C_Head":        (-18, 0, 8),
            "J_Bip_L_UpperLeg":    (58, 0, 12),
            "J_Bip_L_LowerLeg":    (-45, 0, 0),
            "J_Bip_L_Foot":        (-12, 0, 0),
            "J_Bip_R_UpperLeg":    (22, 0, -14),
            "J_Bip_R_LowerLeg":    (-78, 0, 0),
            "J_Bip_R_Foot":        (-25, 0, 0),
            "J_Bip_L_Shoulder":    (0, -6, 12),
            "J_Bip_L_UpperArm":    (12, -28, 32),
            "J_Bip_L_LowerArm":    (0, 0, -35),
            "J_Bip_L_Hand":        (0, 15, 0),
            "J_Bip_R_Shoulder":    (0, 8, 10),
            "J_Bip_R_UpperArm":    (-15, 22, 48),
            "J_Bip_R_LowerArm":    (0, 0, 65),
            "J_Bip_R_Hand":        (0, 10, 0),
        },
        "landing_impact": {
            "J_Bip_C_Spine":       (-28, -4, -10),
            "J_Bip_C_Chest":       (-24, -4, -12),
            "J_Bip_C_UpperChest":  (-16, -2, -8),
            "J_Bip_C_Neck":        (-14, 0, 10),
            "J_Bip_C_Head":        (-24, 0, 14),
            "J_Bip_L_UpperLeg":    (102, 8, 22),
            "J_Bip_L_LowerLeg":    (-106, 0, 0),
            "J_Bip_L_Foot":        (12, -4, -6),
            "J_Bip_R_UpperLeg":    (14, -10, -24),
            "J_Bip_R_LowerLeg":    (-112, 0, 0),
            "J_Bip_R_Foot":        (35, 0, 0),
            "J_Bip_L_Shoulder":    (0, -8, 18),
            "J_Bip_L_UpperArm":    (14, -36, 46),
            "J_Bip_L_LowerArm":    (0, 0, -22),
            "J_Bip_L_Hand":        (-12, 18, -10),
            "J_Bip_R_Shoulder":    (0, 14, 16),
            "J_Bip_R_UpperArm":    (-18, 62, 34),
            "J_Bip_R_LowerArm":    (0, 0, 14),
            "J_Bip_R_Hand":        (0, -18, 0),
        },
        "hero_lookup": {
            "J_Bip_C_Spine":       (-22, -3, -8),
            "J_Bip_C_Chest":       (-18, -3, -10),
            "J_Bip_C_UpperChest":  (-12, -2, -6),
            "J_Bip_C_Neck":        (14, 0, 8),
            "J_Bip_C_Head":        (26, -4, 14),
            "J_Bip_L_UpperLeg":    (98, 8, 22),
            "J_Bip_L_LowerLeg":    (-102, 0, 0),
            "J_Bip_L_Foot":        (10, -4, -6),
            "J_Bip_R_UpperLeg":    (16, -10, -24),
            "J_Bip_R_LowerLeg":    (-110, 0, 0),
            "J_Bip_R_Foot":        (32, 0, 0),
            "J_Bip_L_Shoulder":    (0, -6, 16),
            "J_Bip_L_UpperArm":    (12, -40, 42),
            "J_Bip_L_LowerArm":    (0, 0, -28),
            "J_Bip_L_Hand":        (-10, 15, -8),
            "J_Bip_R_Shoulder":    (0, 12, 14),
            "J_Bip_R_UpperArm":    (-14, 60, 32),
            "J_Bip_R_LowerArm":    (0, 0, 16),
            "J_Bip_R_Hand":        (0, -16, 0),
        },
    }

def blend_pose_dicts(pA, pB, t):
    out = {}
    keys = set(pA.keys()) | set(pB.keys())
    for k in keys:
        a = pA.get(k, (0.0, 0.0, 0.0))
        b = pB.get(k, (0.0, 0.0, 0.0))
        out[k] = (lerp(a[0], b[0], t), lerp(a[1], b[1], t), lerp(a[2], b[2], t))
    return out


# ==============================================================================
# 4. SAFE SPIKE-FREE HAIR & COAT SKIRT SECONDARY PHYSICS
# ==============================================================================
def bake_safe_secondary_physics(arm_obj, start_f, end_f):
    scene = bpy.context.scene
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

    head_pb = arm_obj.pose.bones.get("J_Bip_C_Head")
    head_pos = {}
    for f in range(start_f, end_f + 1):
        scene.frame_set(f)
        bpy.context.view_layer.update()
        head_pos[f] = (arm_obj.matrix_world @ head_pb.head).copy() if head_pb else Vector((0, 0, 1.5))

    dt = 1.0 / FPS
    smoothed_pull = Vector((0.0, 0.0, -1.0))
    prev_quats = {}

    for f in range(start_f, end_f + 1):
        scene.frame_set(f)
        bpy.context.view_layer.update()

        p_prev = head_pos[max(start_f, f - 1)]
        p_curr = head_pos[f]
        p_next = head_pos[min(end_f, f + 1)]
        accel = (p_next - 2.0 * p_curr + p_prev) / (dt * dt)
        if accel.length > 35.0:
            accel = accel.normalized() * 35.0

        raw_pull = Vector((0.0, 0.0, -9.81)) - accel * 0.35
        if raw_pull.length > 1e-4:
            raw_pull.normalize()
        else:
            raw_pull = Vector((0.0, 0.0, -1.0))

        smoothed_pull = smoothed_pull.lerp(raw_pull, 0.28).normalized()

        for pb in hair_bones:
            is_root_hair = (pb.parent is not None and pb.parent.name == "J_Bip_C_Head")
            max_deg = 26.0 if is_root_hair else 13.0
            stiffness = 0.55 if is_root_hair else 0.35

            m_parent_world = arm_obj.matrix_world @ (pb.parent.matrix if pb.parent else Matrix.Identity(4))
            rest_dir_world = (m_parent_world.to_3x3() @ Vector((0.0, 0.0, -1.0))).normalized()

            dot = clamp(rest_dir_world.dot(smoothed_pull), -1.0, 1.0)
            angle = math.acos(dot)
            clamped_angle = min(angle * stiffness, math.radians(max_deg))

            if clamped_angle > 1e-4:
                axis_world = rest_dir_world.cross(smoothed_pull)
                if axis_world.length > 1e-5:
                    axis_world.normalize()
                    q_world_delta = Quaternion(axis_world, clamped_angle)
                    m_bone_world_rot = (arm_obj.matrix_world @ pb.matrix).to_quaternion()
                    q_local = (m_bone_world_rot.inverted() @ q_world_delta @ m_bone_world_rot).normalized()
                else:
                    q_local = Quaternion((1, 0, 0, 0))
            else:
                q_local = Quaternion((1, 0, 0, 0))

            if pb.name in prev_quats and q_local.dot(prev_quats[pb.name]) < 0.0:
                q_local = -q_local
            pb.rotation_mode = 'QUATERNION'
            pb.rotation_quaternion = q_local
            prev_quats[pb.name] = q_local.copy()
            pb.keyframe_insert(data_path="rotation_quaternion", frame=f)

        for pb in coat_bones:
            m_parent_world = arm_obj.matrix_world @ (pb.parent.matrix if pb.parent else Matrix.Identity(4))
            rest_dir_world = (m_parent_world.to_3x3() @ Vector((0.0, 0.0, -1.0))).normalized()
            grav = Vector((0.0, 0.0, -1.0))
            angle = math.acos(clamp(rest_dir_world.dot(grav), -1.0, 1.0))
            clamped_angle = min(angle * 0.45, math.radians(30.0))
            axis_world = rest_dir_world.cross(grav)
            if clamped_angle > 1e-4 and axis_world.length > 1e-5:
                q_world_delta = Quaternion(axis_world.normalized(), clamped_angle)
                m_bone_rot = (arm_obj.matrix_world @ pb.matrix).to_quaternion()
                q_local = (m_bone_rot.inverted() @ q_world_delta @ m_bone_rot).normalized()
            else:
                q_local = Quaternion((1, 0, 0, 0))
            if pb.name in prev_quats and q_local.dot(prev_quats[pb.name]) < 0.0:
                q_local = -q_local
            pb.rotation_mode = 'QUATERNION'
            pb.rotation_quaternion = q_local
            prev_quats[pb.name] = q_local.copy()
            pb.keyframe_insert(data_path="rotation_quaternion", frame=f)


# ==============================================================================
# 5. RESPONSIVE CROSS-DEVICE CAMERA (16:9 MASTER + 9:16 MOBILE SAFE ZONE)
# ==============================================================================
def setup_responsive_camera(arm_obj, bar_z):
    scene = bpy.context.scene
    scene.render.resolution_x = 1920
    scene.render.resolution_y = 1080
    scene.render.fps = FPS

    cam_obj = bpy.data.objects.get("Cam_Master")
    if cam_obj is None:
        cam_data = bpy.data.cameras.new("Cam_Master")
        cam_obj = bpy.data.objects.new("Cam_Master", cam_data)
        scene.collection.objects.link(cam_obj)
    scene.camera = cam_obj

    cam_obj.data.sensor_fit = 'VERTICAL'
    cam_obj.data.sensor_height = 24.0
    cam_obj.data.clip_start = 0.05

    target = bpy.data.objects.get("Cam_Target_Empty")
    if target is None:
        target = bpy.data.objects.new("Cam_Target_Empty", None)
        target.empty_display_size = 0.15
        scene.collection.objects.link(target)

    cam_obj.constraints.clear()
    track = cam_obj.constraints.new(type='TRACK_TO')
    track.target = target
    track.track_axis = 'TRACK_NEGATIVE_Z'
    track.up_axis = 'UP_Y'

    hips_pb = arm_obj.pose.bones["J_Bip_C_Hips"]
    for f in range(FRAME_START, FRAME_END + 1):
        scene.frame_set(f)
        bpy.context.view_layer.update()
        hips_w = arm_obj.matrix_world @ hips_pb.head

        if f <= FRAME_DISMOUNT:
            cam_loc = Vector((0.0, 2.35, max(1.15, hips_w.z - 0.25)))
            tgt_loc = Vector((0.0, 0.0, max(0.95, hips_w.z - 0.35)))
            lens = 28.0
        elif f < FRAME_IMPACT:
            u = ease_in_out_cubic((f - FRAME_DISMOUNT) / (FRAME_IMPACT - FRAME_DISMOUNT))
            cam_loc = Vector((
                lerp(0.0, 0.25, u),
                lerp(2.35, 2.55, u),
                lerp(max(1.15, hips_w.z - 0.25), 0.72, u)
            ))
            tgt_loc = Vector((0.0, 0.0, lerp(max(0.95, hips_w.z - 0.35), 0.58, u)))
            lens = lerp(28.0, 35.0, u)
        else:
            u = ease_out_cubic((f - FRAME_IMPACT) / max(1, FRAME_END - FRAME_IMPACT))
            shake_z = -0.055 if f in (FRAME_IMPACT, FRAME_IMPACT + 1) else (0.02 if f == FRAME_IMPACT + 2 else 0.0)
            cam_loc = Vector((
                lerp(0.25, 0.12, u),
                lerp(2.55, 2.05, u),
                0.72 - 0.10 * u + shake_z
            ))
            tgt_loc = Vector((0.0, 0.0, lerp(0.58, 0.68, u)))
            lens = lerp(35.0, 42.0, u)

        cam_obj.location = cam_loc
        target.location = tgt_loc
        cam_obj.data.lens = lens
        cam_obj.keyframe_insert(data_path="location", frame=f)
        target.keyframe_insert(data_path="location", frame=f)
        cam_obj.data.keyframe_insert(data_path="lens", frame=f)


# ==============================================================================
# 6. MAIN ANIMATION SOLVER (FRAME-BY-FRAME)
# ==============================================================================
def build_superhero_landing():
    scene = bpy.context.scene
    scene.render.fps = FPS
    scene.frame_start = FRAME_START
    scene.frame_end = FRAME_END

    scene.render.use_simplify = True
    scene.render.simplify_subdivision = 0
    scene.render.use_persistent_data = False

    arm_obj = bpy.data.objects.get(ARMATURE_NAME)
    if not arm_obj or arm_obj.type != 'ARMATURE':
        raise RuntimeError(f"Armature '{ARMATURE_NAME}' not found. Import your GLB first.")

    face_obj = bpy.data.objects.get(FACE_MESH_NAME) or next(
        (o for o in bpy.data.objects if o.type == 'MESH' and o.name.startswith('Face')), None
    )
    hips_pb = arm_obj.pose.bones["J_Bip_C_Hips"]
    root_pb = arm_obj.pose.bones.get("Root")

    for pb in arm_obj.pose.bones:
        pb.scale = (1.0, 1.0, 1.0)
        pb.rotation_mode = 'QUATERNION'

    scene.frame_set(FRAME_DISMOUNT)
    bpy.context.view_layer.update()

    start_hips_world = (arm_obj.matrix_world @ hips_pb.head).copy()
    launch_z = max(start_hips_world.z, 2.15)
    launch_y = start_hips_world.y
    launch_x = start_hips_world.x

    start_bone_quats = {pb.name: pb.rotation_quaternion.copy() for pb in arm_obj.pose.bones}
    start_hips_loc = hips_pb.location.copy()

    head_pb = arm_obj.pose.bones["J_Bip_C_Head"]
    is_currently_inverted = (arm_obj.matrix_world @ head_pb.head).z < start_hips_world.z
    print(f"[Audit] Frame {FRAME_DISMOUNT} Hips Z={start_hips_world.z:.3f}m | Inverted={is_currently_inverted}")

    poses = get_key_poses()
    body_bone_names = list(poses["landing_impact"].keys())

    land_hips_z = 0.46
    air_time = (FRAME_IMPACT - FRAME_UNHOOK) / FPS
    vz0 = (land_hips_z - launch_z + 0.5 * GRAVITY * (air_time ** 2)) / air_time

    total_pitch_deg = 540.0 if USE_EXTRA_ANIME_FLIP else 180.0
    total_twist_deg = 180.0

    prev_quats = {k: v.copy() for k, v in start_bone_quats.items()}
    impact_z_correction = 0.0

    for f in range(FRAME_DISMOUNT, FRAME_END + 1):
        if root_pb:
            root_pb.location = Vector((0, 0, 0))
            root_pb.rotation_quaternion = Quaternion((1, 0, 0, 0))

        if f <= FRAME_UNHOOK:
            u = smoothstep((f - FRAME_DISMOUNT) / max(1, FRAME_UNHOOK - FRAME_DISMOUNT))
            swing_y = launch_y - 0.08 * math.sin(u * math.pi)
            swing_z = launch_z + 0.05 * math.sin(u * math.pi)
            hips_target_world = Vector((launch_x, swing_y, swing_z))

            q_hips_anat = anat_quat(-12.0 * math.sin(u * math.pi), 180.0, 0.0)
            limb_pose = blend_pose_dicts(poses["anticipation"], poses["unhook_launch"], ease_in_quad(u))
            hand_l, hand_r = 'RELAXED', 'RELAXED'

        elif f <= FRAME_IMPACT:
            t_air = (f - FRAME_UNHOOK) / FPS
            u_air = (f - FRAME_UNHOOK) / max(1, FRAME_IMPACT - FRAME_UNHOOK)

            cur_z = launch_z + vz0 * t_air - 0.5 * GRAVITY * (t_air ** 2)
            cur_y = launch_y + 0.35 * ease_out_cubic(u_air)
            hips_target_world = Vector((launch_x, cur_y, max(land_hips_z, cur_z)))

            pitch_u = ease_in_out_cubic(u_air)
            twist_u = smoothstep((u_air - 0.22) / 0.58)

            q_start_inv = anat_quat(0.0, 180.0, 0.0)
            q_flip = anat_quat(total_pitch_deg * pitch_u, 0.0, 0.0)
            q_twist = anat_quat(0.0, 0.0, total_twist_deg * twist_u)
            q_land_lean = anat_quat(-14.0 * smoothstep((u_air - 0.75) / 0.25), 0.0, 0.0)
            q_hips_anat = (q_start_inv @ q_flip @ q_twist @ q_land_lean).normalized()

            if f <= FRAME_APEX:
                u_seg = smoothstep((f - FRAME_UNHOOK) / max(1, FRAME_APEX - FRAME_UNHOOK))
                limb_pose = blend_pose_dicts(poses["unhook_launch"], poses["tuck_apex"], u_seg)
                hand_l, hand_r = 'TUCK_GRAB', 'TUCK_GRAB'
            elif f <= FRAME_IMPACT - 4:
                u_seg = smoothstep((f - FRAME_APEX) / max(1, (FRAME_IMPACT - 4) - FRAME_APEX))
                limb_pose = blend_pose_dicts(poses["tuck_apex"], poses["open_spot"], u_seg)
                hand_l, hand_r = 'SPREAD_BALANCE', 'FIST'
            else:
                u_seg = ease_in_quad((f - (FRAME_IMPACT - 4)) / 4.0)
                limb_pose = blend_pose_dicts(poses["open_spot"], poses["landing_impact"], u_seg)
                hand_l, hand_r = 'SPREAD_BALANCE', 'FIST'

        else:
            dt_land = f - FRAME_IMPACT
            if dt_land <= 4:
                u_c = ease_out_cubic(dt_land / 4.0)
                dip_z = -0.065 * u_c
                limb_pose = poses["landing_impact"]
            else:
                u_r = smoothstep((dt_land - 4) / max(1, (FRAME_END - FRAME_IMPACT) - 4))
                dip_z = lerp(-0.065, -0.035, u_r)
                limb_pose = blend_pose_dicts(poses["landing_impact"], poses["hero_lookup"], u_r)

            hips_target_world = Vector((launch_x, launch_y + 0.35, land_hips_z + dip_z))
            q_hips_anat = anat_quat(-14.0, 0.0, 0.0)
            hand_l, hand_r = 'SPREAD_BALANCE', 'FIST'

        blend_from_glb = clamp((f - FRAME_DISMOUNT) / 6.0, 0.0, 1.0)

        hips_rest_world = arm_obj.matrix_world @ hips_pb.bone.head_local
        hips_delta_world = hips_target_world - hips_rest_world
        set_bone_anat_loc(hips_pb, arm_obj.matrix_world.to_3x3().inverted() @ hips_delta_world)
        if blend_from_glb < 1.0:
            hips_pb.location = start_hips_loc.lerp(hips_pb.location, smoothstep(blend_from_glb))

        set_bone_anat_rot(arm_obj, hips_pb, q_hips_anat, prev_quats)
        if blend_from_glb < 1.0:
            q_s = start_bone_quats[hips_pb.name]
            q_t = hips_pb.rotation_quaternion
            if q_s.dot(q_t) < 0.0:
                q_t = -q_t
            hips_pb.rotation_quaternion = q_s.slerp(q_t, smoothstep(blend_from_glb))
            prev_quats[hips_pb.name] = hips_pb.rotation_quaternion.copy()

        for bname in body_bone_names:
            pb = arm_obj.pose.bones.get(bname)
            if not pb:
                continue
            rx, ry, rz = limb_pose[bname]
            set_bone_anat_rot(arm_obj, pb, anat_quat(rx, ry, rz), prev_quats)
            if blend_from_glb < 1.0 and bname in start_bone_quats:
                q_s = start_bone_quats[bname]
                q_t = pb.rotation_quaternion
                if q_s.dot(q_t) < 0.0:
                    q_t = -q_t
                pb.rotation_quaternion = q_s.slerp(q_t, smoothstep(blend_from_glb))
                prev_quats[bname] = pb.rotation_quaternion.copy()

        apply_hand_preset(arm_obj, 'L', hand_l, blend=smoothstep(blend_from_glb), prev_quats=prev_quats)
        apply_hand_preset(arm_obj, 'R', hand_r, blend=smoothstep(blend_from_glb), prev_quats=prev_quats)

        if f >= FRAME_IMPACT:
            bpy.context.view_layer.update()
            contact_z_candidates = []
            for cname, offset in [
                ("J_Bip_L_ToeBase", SHOE_SOLE_OFFSET),
                ("J_Bip_R_ToeBase", SHOE_SOLE_OFFSET),
                ("J_Bip_R_Hand",    FIST_FLOOR_OFFSET),
            ]:
                cpb = arm_obj.pose.bones.get(cname)
                if cpb:
                    wz = (arm_obj.matrix_world @ cpb.head).z - offset
                    contact_z_candidates.append(wz)
            if contact_z_candidates:
                lowest_z = min(contact_z_candidates)
                if f == FRAME_IMPACT:
                    impact_z_correction = -lowest_z
                z_fix = -lowest_z
                adj_world = Vector((0.0, 0.0, z_fix))
                hips_pb.location += hips_pb.bone.matrix_local.to_3x3().inverted() @ (
                    arm_obj.matrix_world.to_3x3().inverted() @ adj_world
                )

        hips_pb.keyframe_insert(data_path="location", frame=f)
        hips_pb.keyframe_insert(data_path="rotation_quaternion", frame=f)
        for bname in body_bone_names:
            pb = arm_obj.pose.bones.get(bname)
            if pb:
                pb.keyframe_insert(data_path="rotation_quaternion", frame=f)
        for side in ('L', 'R'):
            for fname in FINGER_NAMES + ["Thumb"]:
                for seg in (1, 2, 3):
                    fpb = arm_obj.pose.bones.get(f"J_Bip_{side}_{fname}{seg}")
                    if fpb:
                        fpb.keyframe_insert(data_path="rotation_quaternion", frame=f)

    keyframe_face_expressions(face_obj)
    bake_safe_secondary_physics(arm_obj, FRAME_DISMOUNT, FRAME_END)
    setup_responsive_camera(arm_obj, launch_z)

    for fc in get_action_fcurves(arm_obj):
        for kp in fc.keyframe_points:
            kp.interpolation = 'BEZIER'
            kp.handle_left_type = 'AUTO_CLAMPED'
            kp.handle_right_type = 'AUTO_CLAMPED'

    scene.frame_set(FRAME_IMPACT)
    bpy.context.view_layer.update()
    print("SUCCESS: Act 0 Back-Half Flip & 3-Point Superhero Landing built (Frames 58-120).")

if __name__ == "__main__":
    build_superhero_landing()
