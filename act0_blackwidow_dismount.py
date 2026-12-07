import os
import math
import bpy
from mathutils import Vector, Quaternion, Euler, Matrix

try:
    from bpy_extras import anim_utils
except ImportError:
    anim_utils = None

# ==============================================================================
# CONFIGURATION (PROMPT 1 TIMING: 120 FRAMES @ 30 FPS)
# ==============================================================================
FPS = 30
FRAME_START = 1
FRAME_HANG_END = 26        # Alive upside-down hang
FRAME_SWING_BACK = 35      # Back-load (-24 deg)
FRAME_RELEASE = 46         # Forward power surge (+45 deg) -> bar release
FRAME_APEX = 58            # Mid-air flip apex
FRAME_OPEN_START = 68      # Open out into quadratic gravity plunge
FRAME_IMPACT = 83          # Heavy 3-point impact at Z = 0.000m
FRAME_COMPRESS_END = 88    # Max shock compression (-0.07m)
FRAME_REBOUND_END = 96     # Elastic rebound (+0.035m)
FRAME_END = 120

EXTRA_FULL_FLIP = False    # False: 180 deg pitch + 180 deg twist (Back-Half)
GRAVITY = 12.5             # Stylized superhero gravity (m/s^2)
SHOE_SOLE_OFFSET = 0.041
FIST_FLOOR_OFFSET = 0.038
BAR_HEIGHT_Z = 2.55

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


# ==============================================================================
# 2. HAND PRESETS & FACIAL ACTING
# ==============================================================================
FINGER_NAMES = ["Index", "Middle", "Ring", "Little"]

def apply_hand_preset(arm_obj, side, preset, blend=1.0, prev_quats=None):
    sign = 1.0 if side == 'R' else -1.0
    presets = {
        'RELAXED':        [(18, 22, 15), (22, 26, 18), (28, 32, 22), (34, 38, 25)],
        'FIST':           [(82, 95, 72), (86, 98, 76), (88, 98, 76), (86, 95, 72)],
        'TUCK_GRAB':      [(55, 68, 45), (58, 70, 48), (62, 72, 50), (65, 75, 52)],
        'SPREAD_BALANCE': [(12, 16, 10), (14, 18, 12), (18, 22, 14), (22, 26, 16)],
    }
    curls = presets.get(preset, presets['RELAXED'])

    for idx, fname in enumerate(FINGER_NAMES):
        c1, c2, c3 = curls[idx]
        splay = (idx - 1.5) * 3.5 * sign if preset == 'SPREAD_BALANCE' else 0.0
        for seg, deg in enumerate([c1, c2, c3], start=1):
            pb = arm_obj.pose.bones.get(f"J_Bip_{side}_{fname}{seg}")
            if pb:
                q_t = anat_quat(0.0, sign * deg * blend, (splay if seg == 1 else 0.0) * blend)
                set_bone_anat_rot(pb, q_t, prev_quats)

    thumb_cfg = {
        'RELAXED':        [(10, 12, -15), (0, 14, -8),  (0, 12, 0)],
        'FIST':           [(28, 42, -55), (0, 48, -25), (0, 52, -15)],
        'TUCK_GRAB':      [(18, 28, -35), (0, 30, -15), (0, 28, -5)],
        'SPREAD_BALANCE': [(4, 8, -10),   (0, 8, -4),   (0, 6, 0)],
    }.get(preset, [(10, 12, -15), (0, 14, -8), (0, 12, 0)])

    for seg, (rx, ry, rz) in enumerate(thumb_cfg, start=1):
        pb = arm_obj.pose.bones.get(f"J_Bip_{side}_Thumb{seg}")
        if pb:
            q_t = anat_quat(rx * blend, sign * ry * blend, sign * rz * blend)
            set_bone_anat_rot(pb, q_t, prev_quats)

def keyframe_face_expressions(face_obj):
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

    # Natural blink at F14 & F114
    for blink_f in [14, 114]:
        set_sk("Fcl_EYE_Close", 0.0, blink_f - 2)
        set_sk("Fcl_EYE_Close", 1.0, blink_f)
        set_sk("Fcl_EYE_Close", 0.0, blink_f + 3)

    # Playful smile while hanging (F1..26)
    set_sk("Fcl_ALL_Joy", 0.35, 1)
    set_sk("Fcl_ALL_Joy", 0.35, FRAME_HANG_END)
    set_sk("Fcl_ALL_Joy", 0.0, FRAME_SWING_BACK)

    # Focused determination during swing, flip & impact
    set_sk("Fcl_BRW_Angry", 0.0, FRAME_SWING_BACK)
    set_sk("Fcl_BRW_Angry", 0.45, FRAME_RELEASE)
    set_sk("Fcl_BRW_Angry", 0.65, FRAME_IMPACT)
    set_sk("Fcl_BRW_Angry", 0.20, 112)

    # 2-frame impact eye wince at F83..85
    set_sk("Fcl_EYE_Close", 0.0, FRAME_IMPACT - 1)
    set_sk("Fcl_EYE_Close", 0.50, FRAME_IMPACT + 1)
    set_sk("Fcl_EYE_Close", 0.0, FRAME_IMPACT + 4)

    # Confident hero smirk during overlapping look-up (F96..120)
    set_sk("Fcl_ALL_Fun", 0.0, 96)
    set_sk("Fcl_ALL_Fun", 0.55, 112)
    set_sk("Fcl_ALL_Fun", 0.55, FRAME_END)


# ==============================================================================
# 3. ANATOMICAL KEY POSE LIBRARY
# ==============================================================================
def get_key_poses():
    return {
        "hang_idle": {
            "J_Bip_C_Spine":       (4, 0, 0),
            "J_Bip_C_Chest":       (4, 0, 0),
            "J_Bip_C_UpperChest":  (3, 0, 0),
            "J_Bip_C_Neck":        (5, 0, 0),
            "J_Bip_C_Head":        (6, 0, 0),
            "J_Bip_L_UpperLeg":    (8, 0, 2),
            "J_Bip_L_LowerLeg":    (-120, 0, 0),
            "J_Bip_L_Foot":        (-20, 0, 0),
            "J_Bip_R_UpperLeg":    (8, 0, -2),
            "J_Bip_R_LowerLeg":    (-120, 0, 0),
            "J_Bip_R_Foot":        (-20, 0, 0),
            "J_Bip_L_Shoulder":    (0, -10, -8),
            "J_Bip_L_UpperArm":    (4, 80, -4),
            "J_Bip_L_LowerArm":    (0, 0, -8),
            "J_Bip_L_Hand":        (0, 0, 0),
            "J_Bip_R_Shoulder":    (0, 10, 8),
            "J_Bip_R_UpperArm":    (-4, -80, 4),
            "J_Bip_R_LowerArm":    (0, 0, 6),
            "J_Bip_R_Hand":        (0, 0, 0),
        },
        "swing_back": {
            "J_Bip_C_Spine":       (-18, 0, 0),
            "J_Bip_C_Chest":       (-16, 0, 0),
            "J_Bip_C_UpperChest":  (-12, 0, 0),
            "J_Bip_C_Neck":        (-10, 0, 0),
            "J_Bip_C_Head":        (-12, 0, 0),
            "J_Bip_L_UpperLeg":    (22, 0, 3),
            "J_Bip_L_LowerLeg":    (-122, 0, 0),
            "J_Bip_L_Foot":        (-28, 0, 0),
            "J_Bip_R_UpperLeg":    (22, 0, -3),
            "J_Bip_R_LowerLeg":    (-122, 0, 0),
            "J_Bip_R_Foot":        (-28, 0, 0),
            "J_Bip_L_Shoulder":    (0, 8, -8),
            "J_Bip_L_UpperArm":    (-18, 72, -16),
            "J_Bip_L_LowerArm":    (0, 0, -52),
            "J_Bip_L_Hand":        (0, -10, 0),
            "J_Bip_R_Shoulder":    (0, -8, 8),
            "J_Bip_R_UpperArm":    (-18, -72, 16),
            "J_Bip_R_LowerArm":    (0, 0, 52),
            "J_Bip_R_Hand":        (0, 10, 0),
        },
        "swing_surge": {
            "J_Bip_C_Spine":       (12, 0, 0),
            "J_Bip_C_Chest":       (14, 0, 0),
            "J_Bip_C_UpperChest":  (10, 0, 0),
            "J_Bip_C_Neck":        (6, 0, 0),
            "J_Bip_C_Head":        (8, 0, 0),
            "J_Bip_L_UpperLeg":    (12, 0, 4),
            "J_Bip_L_LowerLeg":    (-118, 0, 0),
            "J_Bip_L_Foot":        (-32, 0, 0),
            "J_Bip_R_UpperLeg":    (12, 0, -4),
            "J_Bip_R_LowerLeg":    (-118, 0, 0),
            "J_Bip_R_Foot":        (-32, 0, 0),
            "J_Bip_L_Shoulder":    (0, -10, 10),
            "J_Bip_L_UpperArm":    (24, 58, 22),
            "J_Bip_L_LowerArm":    (0, 0, -24),
            "J_Bip_L_Hand":        (0, 0, 0),
            "J_Bip_R_Shoulder":    (0, 10, -10),
            "J_Bip_R_UpperArm":    (24, -58, -22),
            "J_Bip_R_LowerArm":    (0, 0, 24),
            "J_Bip_R_Hand":        (0, 0, 0),
        },
        "unhook_launch": {
            "J_Bip_C_Spine":       (14, 0, 0),
            "J_Bip_C_Chest":       (15, 0, 0),
            "J_Bip_C_UpperChest":  (10, 0, 0),
            "J_Bip_C_Neck":        (8, 0, 0),
            "J_Bip_C_Head":        (10, 0, 0),
            "J_Bip_L_UpperLeg":    (24, 0, 6),
            "J_Bip_L_LowerLeg":    (-22, 0, 0),
            "J_Bip_L_Foot":        (-35, 0, 0),
            "J_Bip_R_UpperLeg":    (28, 0, -6),
            "J_Bip_R_LowerLeg":    (-25, 0, 0),
            "J_Bip_R_Foot":        (-35, 0, 0),
            "J_Bip_L_Shoulder":    (0, -12, 10),
            "J_Bip_L_UpperArm":    (22, 42, 24),
            "J_Bip_L_LowerArm":    (0, 0, -35),
            "J_Bip_L_Hand":        (0, 0, 0),
            "J_Bip_R_Shoulder":    (0, 12, -10),
            "J_Bip_R_UpperArm":    (22, -42, -24),
            "J_Bip_R_LowerArm":    (0, 0, 35),
            "J_Bip_R_Hand":        (0, 0, 0),
        },
        "tuck_apex": {
            "J_Bip_C_Spine":       (-24, 0, 4),
            "J_Bip_C_Chest":       (-26, 0, 6),
            "J_Bip_C_UpperChest":  (-20, 0, 6),
            "J_Bip_C_Neck":        (-12, 0, 0),
            "J_Bip_C_Head":        (-15, 0, 0),
            "J_Bip_L_UpperLeg":    (112, 0, 10),
            "J_Bip_L_LowerLeg":    (-126, 0, 0),
            "J_Bip_L_Foot":        (-32, 0, 0),
            "J_Bip_R_UpperLeg":    (108, 0, -10),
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
        # Athletic aerodynamic drop (NOT a floating seated chair!)
        "aerodynamic_drop": {
            "J_Bip_C_Spine":       (-8, 0, -4),
            "J_Bip_C_Chest":       (-6, 0, -6),
            "J_Bip_C_UpperChest":  (-4, 0, -4),
            "J_Bip_C_Neck":        (-10, 0, 4),
            "J_Bip_C_Head":        (-14, 0, 6),
            "J_Bip_L_UpperLeg":    (36, 0, 12),    # Left leg extended downward-forward to catch
            "J_Bip_L_LowerLeg":    (-24, 0, 0),
            "J_Bip_L_Foot":        (-15, 0, 0),
            "J_Bip_R_UpperLeg":    (-8, 0, -12),   # Right leg trailing/chambered back
            "J_Bip_R_LowerLeg":    (-68, 0, 0),
            "J_Bip_R_Foot":        (-20, 0, 0),
            "J_Bip_L_Shoulder":    (0, -12, 20),
            "J_Bip_L_UpperArm":    (-24, -36, 54), # Left arm swept back for balance
            "J_Bip_L_LowerArm":    (0, 0, -30),
            "J_Bip_L_Hand":        (0, 12, 0),
            "J_Bip_R_Shoulder":    (0, 10, 12),
            "J_Bip_R_UpperArm":    (-16, 48, 24),  # Right fist chambered near chest driving downward
            "J_Bip_R_LowerArm":    (0, 0, 72),
            "J_Bip_R_Hand":        (0, -10, 0),
        },
        # Heavy 3-Point Impact (Collar-safe head >= -18 deg, R fist in front of R knee, L arm high/back)
        "blackwidow_impact": {
            "J_Bip_C_Spine":       (-20, -4, -8),
            "J_Bip_C_Chest":       (-16, -4, -10),
            "J_Bip_C_UpperChest":  (-12, -2, -6),
            "J_Bip_C_Neck":        (-8, 0, 8),
            "J_Bip_C_Head":        (-16, 0, 12),   # Clamped >= -18 deg so hair/neck never clips collar
            "J_Bip_L_UpperLeg":    (98, 8, 22),
            "J_Bip_L_LowerLeg":    (-104, 0, 0),
            "J_Bip_L_Foot":        (14, -4, -6),
            "J_Bip_R_UpperLeg":    (12, -10, -22),
            "J_Bip_R_LowerLeg":    (-112, 0, 0),
            "J_Bip_R_Foot":        (35, 0, 0),
            # Left Arm: Black Widow counterbalance (45-55 deg behind torso, elbow bent high)
            "J_Bip_L_Shoulder":    (0, -16, 24),
            "J_Bip_L_UpperArm":    (-36, -24, 68),
            "J_Bip_L_LowerArm":    (0, 0, -52),
            "J_Bip_L_Hand":        (-10, 14, -10),
            # Right Arm: inward-forward & straight down in front of R knee onto Z=0.0
            "J_Bip_R_Shoulder":    (0, 18, 22),
            "J_Bip_R_UpperArm":    (-52, 26, 8),
            "J_Bip_R_LowerArm":    (0, 0, 6),
            "J_Bip_R_Hand":        (0, -18, 0),
        },
        "hero_lookup": {
            "J_Bip_C_Spine":       (-14, -3, -6),
            "J_Bip_C_Chest":       (-10, -3, -8),
            "J_Bip_C_UpperChest":  (-6, -2, -4),
            "J_Bip_C_Neck":        (20, 0, 6),
            "J_Bip_C_Head":        (34, -4, 10),
            "J_Bip_L_UpperLeg":    (96, 8, 22),
            "J_Bip_L_LowerLeg":    (-100, 0, 0),
            "J_Bip_L_Foot":        (12, -4, -6),
            "J_Bip_R_UpperLeg":    (14, -10, -22),
            "J_Bip_R_LowerLeg":    (-110, 0, 0),
            "J_Bip_R_Foot":        (32, 0, 0),
            "J_Bip_L_Shoulder":    (0, -16, 22),
            "J_Bip_L_UpperArm":    (-34, -22, 66),
            "J_Bip_L_LowerArm":    (0, 0, -50),
            "J_Bip_L_Hand":        (-8, 12, -8),
            "J_Bip_R_Shoulder":    (0, 16, 20),
            "J_Bip_R_UpperArm":    (-50, 26, 8),
            "J_Bip_R_LowerArm":    (0, 0, 8),
            "J_Bip_R_Hand":        (0, -16, 0),
        },
    }

def blend_pose_dicts(pA, pB, t):
    out = {}
    for k in set(pA.keys()) | set(pB.keys()):
        a = pA.get(k, (0.0, 0.0, 0.0))
        b = pB.get(k, (0.0, 0.0, 0.0))
        out[k] = (lerp(a[0], b[0], t), lerp(a[1], b[1], t), lerp(a[2], b[2], t))
    return out


# ==============================================================================
# 4. 2ND-ORDER CRITICALLY DAMPED HAIR SPRING & COAT PHYSICS
# ==============================================================================
def bake_damped_hair_and_coat(arm_obj, start_f, end_f):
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
    sub_steps = 3
    sub_dt = dt / sub_steps
    stiffness_k = 28.0
    damping_c = 8.5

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
        if target_pull.length > 1e-4:
            target_pull.normalize()
        else:
            target_pull = Vector((0.0, 0.0, -1.0))

        # 2nd-order critically damped spring integrator (3 sub-steps per frame)
        for _ in range(sub_steps):
            force = (target_pull - spring_pull) * stiffness_k - spring_vel * damping_c
            spring_vel += force * sub_dt
            spring_pull += spring_vel * sub_dt
            if spring_pull.length > 1e-4:
                spring_pull.normalize()

        for pb in hair_bones:
            is_root = (pb.parent is not None and pb.parent.name == "J_Bip_C_Head")
            is_mid = (not is_root and pb.parent is not None and pb.parent.parent is not None and pb.parent.parent.name == "J_Bip_C_Head")
            if is_root:
                max_deg, gain = 22.0, 0.65
            elif is_mid:
                max_deg, gain = 11.0, 0.45
            else:
                max_deg, gain = 6.0, 0.30

            m_parent_w = arm_obj.matrix_world @ (pb.parent.matrix if pb.parent else Matrix.Identity(4))
            rest_dir_w = (m_parent_w.to_3x3() @ Vector((0.0, 0.0, -1.0))).normalized()
            angle = math.acos(clamp(rest_dir_w.dot(spring_pull), -1.0, 1.0))
            clamped_angle = min(angle * gain, math.radians(max_deg))

            axis_w = rest_dir_w.cross(spring_pull)
            if clamped_angle > 1e-4 and axis_w.length > 1e-5:
                q_delta_w = Quaternion(axis_w.normalized(), clamped_angle)
                q_bone_w = (arm_obj.matrix_world @ pb.matrix).to_quaternion()
                q_local = (q_bone_w.inverted() @ q_delta_w @ q_bone_w).normalized()
            else:
                q_local = Quaternion((1, 0, 0, 0))

            if pb.name in prev_quats and q_local.dot(prev_quats[pb.name]) < 0.0:
                q_local = -q_local
            pb.rotation_mode = 'QUATERNION'
            pb.rotation_quaternion = q_local
            prev_quats[pb.name] = q_local.copy()
            pb.keyframe_insert(data_path="rotation_quaternion", frame=f)

        grav = Vector((0.0, 0.0, -1.0))
        for pb in coat_bones:
            m_parent_w = arm_obj.matrix_world @ (pb.parent.matrix if pb.parent else Matrix.Identity(4))
            rest_dir_w = (m_parent_w.to_3x3() @ Vector((0.0, 0.0, -1.0))).normalized()
            angle = math.acos(clamp(rest_dir_w.dot(grav), -1.0, 1.0))
            clamped_angle = min(angle * 0.45, math.radians(30.0))
            axis_w = rest_dir_w.cross(grav)
            if clamped_angle > 1e-4 and axis_w.length > 1e-5:
                q_delta_w = Quaternion(axis_w.normalized(), clamped_angle)
                q_bone_w = (arm_obj.matrix_world @ pb.matrix).to_quaternion()
                q_local = (q_bone_w.inverted() @ q_delta_w @ q_bone_w).normalized()
            else:
                q_local = Quaternion((1, 0, 0, 0))
            if pb.name in prev_quats and q_local.dot(prev_quats[pb.name]) < 0.0:
                q_local = -q_local
            pb.rotation_mode = 'QUATERNION'
            pb.rotation_quaternion = q_local
            prev_quats[pb.name] = q_local.copy()
            pb.keyframe_insert(data_path="rotation_quaternion", frame=f)


# ==============================================================================
# 5. GATE 1 ENVIRONMENT HELPERS (FLOOR GRID + OVERHEAD BAR)
# ==============================================================================
def ensure_gate1_guides():
    env_col = bpy.data.collections.get("02_Environment")
    if env_col is None:
        env_col = bpy.data.collections.new("02_Environment")
        bpy.context.scene.collection.children.link(env_col)

    # Dark floor grid at Z = 0.0
    if "Env_FloorGrid" not in bpy.data.objects:
        bpy.ops.mesh.primitive_plane_add(size=8.0, location=(0.0, 0.0, 0.0))
        floor = bpy.context.active_object
        floor.name = "Env_FloorGrid"
        for c in list(floor.users_collection):
            c.objects.unlink(floor)
        env_col.objects.link(floor)
        mat = bpy.data.materials.new("Mat_CyberGrid")
        mat.use_nodes = True
        nt = mat.node_tree
        nt.nodes.clear()
        out = nt.nodes.new("ShaderNodeOutputMaterial")
        bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
        bsdf.inputs["Base Color"].default_value = (0.04, 0.05, 0.07, 1.0)
        bsdf.inputs["Roughness"].default_value = 0.6
        tex = nt.nodes.new("ShaderNodeTexChecker")
        tex.inputs["Scale"].default_value = 16.0
        tex.inputs["Color1"].default_value = (0.03, 0.04, 0.06, 1.0)
        tex.inputs["Color2"].default_value = (0.07, 0.14, 0.18, 1.0)
        nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
        nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
        floor.data.materials.append(mat)

    # Thin horizontal bar at P_bar (Z = BAR_HEIGHT_Z)
    if "Env_KneeBar" not in bpy.data.objects:
        bpy.ops.mesh.primitive_cylinder_add(
            radius=0.02, depth=1.6,
            location=(0.0, 0.0, BAR_HEIGHT_Z),
            rotation=(0.0, math.radians(90.0), 0.0),
        )
        bar = bpy.context.active_object
        bar.name = "Env_KneeBar"
        for c in list(bar.users_collection):
            c.objects.unlink(bar)
        env_col.objects.link(bar)
        mat_b = bpy.data.materials.new("Mat_KneeBar")
        mat_b.use_nodes = True
        bsdf = next(n for n in mat_b.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
        bsdf.inputs["Base Color"].default_value = (0.35, 0.38, 0.45, 1.0)
        bsdf.inputs["Metallic"].default_value = 0.85
        bsdf.inputs["Roughness"].default_value = 0.25
        bar.data.materials.append(mat_b)


def setup_shockwave_ring(arm_obj):
    """Flat procedural emissive shockwave ring at Z=0.002m centered on R fist (F83..98)."""
    env_col = bpy.data.collections.get("02_Environment")
    bpy.context.scene.frame_set(FRAME_IMPACT)
    bpy.context.view_layer.update()
    r_hand = arm_obj.pose.bones.get("J_Bip_R_Hand")
    fist_xy = (arm_obj.matrix_world @ r_hand.head) if r_hand else Vector((0.0, 0.35, 0.0))

    ring = bpy.data.objects.get("Env_ShockwaveRing")
    if ring is None:
        bpy.ops.mesh.primitive_circle_add(vertices=64, radius=1.0, fill_type='NGON', location=(fist_xy.x, fist_xy.y, 0.002))
        ring = bpy.context.active_object
        ring.name = "Env_ShockwaveRing"
        for c in list(ring.users_collection):
            c.objects.unlink(ring)
        if env_col:
            env_col.objects.link(ring)
        # Solidify or hollow ring via node shader
        mat = bpy.data.materials.new("Mat_Shockwave")
        mat.use_nodes = True
        mat.blend_method = 'BLEND' if hasattr(mat, 'blend_method') else 'OPAQUE'
        nt = mat.node_tree
        nt.nodes.clear()
        out = nt.nodes.new("ShaderNodeOutputMaterial")
        mix = nt.nodes.new("ShaderNodeMixShader")
        transp = nt.nodes.new("ShaderNodeBsdfTransparent")
        emis = nt.nodes.new("ShaderNodeEmission")
        emis.inputs["Color"].default_value = (0.15, 0.85, 1.0, 1.0)
        emis.inputs["Strength"].default_value = 4.0
        tex_coord = nt.nodes.new("ShaderNodeTexCoord")
        grad = nt.nodes.new("ShaderNodeVectorMath")
        grad.operation = 'LENGTH'
        ramp = nt.nodes.new("ShaderNodeValToRGB")
        ramp.color_ramp.elements[0].position = 0.72
        ramp.color_ramp.elements[0].color = (0, 0, 0, 1)
        e_mid = ramp.color_ramp.elements.new(0.88)
        e_mid.color = (1, 1, 1, 1)
        ramp.color_ramp.elements[2].position = 0.98
        ramp.color_ramp.elements[2].color = (0, 0, 0, 1)
        nt.links.new(tex_coord.outputs["Object"], grad.inputs[0])
        nt.links.new(grad.outputs["Value"], ramp.inputs["Fac"])
        nt.links.new(ramp.outputs["Color"], mix.inputs["Fac"])
        nt.links.new(transp.outputs["BSDF"], mix.inputs[1])
        nt.links.new(emis.outputs["Emission"], mix.inputs[2])
        nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])
        ring.data.materials.append(mat)

    ring.location = (fist_xy.x, fist_xy.y, 0.002)
    for f in range(FRAME_START, FRAME_END + 1):
        if f < FRAME_IMPACT or f > 98:
            ring.scale = (0.001, 0.001, 1.0)
            ring.hide_viewport = True
            ring.hide_render = True
        else:
            u = ease_out_cubic((f - FRAME_IMPACT) / 15.0)
            s = lerp(0.12, 1.45, u)
            ring.scale = (s, s, 1.0)
            ring.hide_viewport = False
            ring.hide_render = False
        ring.keyframe_insert(data_path="scale", frame=f)
        ring.keyframe_insert(data_path="hide_viewport", frame=f)
        ring.keyframe_insert(data_path="hide_render", frame=f)


def setup_spring_damped_camera(arm_obj):
    """Spring-damped cinema camera without rigid TRACK_TO constraint."""
    scene = bpy.context.scene
    scene.render.resolution_x = 1920
    scene.render.resolution_y = 1080
    scene.render.fps = FPS

    cam_obj = bpy.data.objects.get("Cam_Master")
    if cam_obj is None:
        cam_obj = bpy.data.objects.new("Cam_Master", bpy.data.cameras.new("Cam_Master"))
        scene.collection.objects.link(cam_obj)
    scene.camera = cam_obj
    cam_obj.constraints.clear()

    cam_obj.data.sensor_fit = 'VERTICAL'
    cam_obj.data.sensor_height = 24.0
    cam_obj.data.clip_start = 0.05
    cam_obj.rotation_mode = 'XYZ'

    target = bpy.data.objects.get("Cam_Target_Empty")
    if target is None:
        target = bpy.data.objects.new("Cam_Target_Empty", None)
        target.empty_display_size = 0.15
        scene.collection.objects.link(target)

    hips_pb = arm_obj.pose.bones["J_Bip_C_Hips"]
    head_pb = arm_obj.pose.bones["J_Bip_C_Head"]

    # Critically damped look-target state (lag ~ 0.18s during flight)
    dt = 1.0 / FPS
    tgt_pos = Vector((0.0, 0.0, 1.85))
    tgt_vel = Vector((0.0, 0.0, 0.0))
    omega = 1.0 / 0.09  # ~0.18s settling

    for f in range(FRAME_START, FRAME_END + 1):
        scene.frame_set(f)
        bpy.context.view_layer.update()
        hips_w = arm_obj.matrix_world @ hips_pb.head
        head_w = arm_obj.matrix_world @ head_pb.head

        if f <= FRAME_HANG_END:
            # Intimate hang framing: 30mm, knees at/above top border, face in upper-center
            cam_loc = Vector((0.0, 1.95, head_w.z + 0.05))
            desired_tgt = Vector((0.0, hips_w.y, head_w.z + 0.08))
            lens = 30.0
            dutch_deg = 0.0

        elif f <= FRAME_RELEASE:
            # Low-angle bridge swing: Z=0.65, Y=2.65, 24mm looking up
            u = ease_in_out_cubic((f - FRAME_HANG_END) / max(1, FRAME_RELEASE - FRAME_HANG_END))
            cam_loc = Vector((0.0, lerp(1.95, 2.65, u), lerp(head_w.z + 0.05, 0.65, u)))
            desired_tgt = Vector((0.0, hips_w.y, lerp(head_w.z + 0.08, hips_w.z - 0.15, u)))
            lens = lerp(30.0, 24.0, u)
            dutch_deg = 0.0

        elif f <= FRAME_OPEN_START:
            # Apex breathing room: target lags slightly below apex
            cam_loc = Vector((0.0, 2.65, 0.65))
            desired_tgt = Vector((0.0, hips_w.y, hips_w.z - 0.25))
            lens = 24.0
            dutch_deg = 0.0

        elif f < FRAME_IMPACT:
            # Gravity whip-tilt downward (24mm -> 28mm)
            u = ease_in_out_cubic((f - FRAME_OPEN_START) / max(1, FRAME_IMPACT - FRAME_OPEN_START))
            cam_loc = Vector((0.0, lerp(2.65, 2.15, u), lerp(0.65, 0.62, u)))
            desired_tgt = Vector((0.0, hips_w.y, lerp(hips_w.z - 0.25, 0.62, u)))
            lens = lerp(24.0, 28.0, u)
            dutch_deg = 0.0

        else:
            # Full-silhouette impact punch-in (Y=2.15, Z=0.62, 28->38mm) + micro-dolly (38->42mm)
            u_r = smoothstep((f - FRAME_IMPACT) / 11.0)
            u_m = smoothstep((f - 94) / 26.0) if f >= 94 else 0.0
            # 3-frame critically damped jolt at F83..87
            if f == FRAME_IMPACT:
                jolt_z = -0.045
            elif f == FRAME_IMPACT + 1:
                jolt_z = -0.020
            elif f == FRAME_IMPACT + 2:
                jolt_z = 0.015
            elif f == FRAME_IMPACT + 3:
                jolt_z = 0.005
            else:
                jolt_z = 0.0

            dutch_deg = 1.2 * (1.0 - smoothstep((f - FRAME_IMPACT) / 11.0))
            cam_loc = Vector((
                0.06 * u_r,
                2.45 - 0.12 * u_m,
                0.68 + jolt_z
            ))
            desired_tgt = Vector((0.0, hips_w.y, 0.72 + 0.04 * u_m))
            lens = lerp(28.0, 32.0, u_r) + 2.0 * u_m

        # Critically damped spring step for look-target
        if f == FRAME_START:
            tgt_pos = desired_tgt.copy()
            tgt_vel = Vector((0.0, 0.0, 0.0))
        else:
            acc = (desired_tgt - tgt_pos) * (omega * omega) - tgt_vel * (2.0 * omega)
            tgt_vel += acc * dt
            tgt_pos += tgt_vel * dt

        direction = (tgt_pos - cam_loc).normalized()
        rot_q = direction.to_track_quat('-Z', 'Y')
        if abs(dutch_deg) > 1e-4:
            rot_q = rot_q @ Quaternion((0.0, 0.0, 1.0), math.radians(dutch_deg))

        cam_obj.location = cam_loc
        cam_obj.rotation_euler = rot_q.to_euler('XYZ')
        cam_obj.data.lens = lens
        target.location = tgt_pos

        cam_obj.keyframe_insert(data_path="location", frame=f)
        cam_obj.keyframe_insert(data_path="rotation_euler", frame=f)
        cam_obj.data.keyframe_insert(data_path="lens", frame=f)
        target.keyframe_insert(data_path="location", frame=f)


# ==============================================================================
# 6. MAIN SOLVER (PROMPT 1)
# ==============================================================================
def build_blackwidow_dismount():
    scene = bpy.context.scene
    scene.render.fps = FPS
    scene.frame_start = FRAME_START
    scene.frame_end = FRAME_END

    scene.render.use_simplify = True
    scene.render.simplify_subdivision = 0
    scene.render.use_persistent_data = False

    arm_obj = bpy.data.objects.get(ARMATURE_NAME)
    if not arm_obj or arm_obj.type != 'ARMATURE':
        raise RuntimeError(f"Armature '{ARMATURE_NAME}' not found.")

    face_obj = bpy.data.objects.get(FACE_MESH_NAME) or next(
        (o for o in bpy.data.objects if o.type == 'MESH' and o.name.startswith('Face')), None
    )
    hips_pb = arm_obj.pose.bones["J_Bip_C_Hips"]
    root_pb = arm_obj.pose.bones.get("Root")

    if not arm_obj.animation_data:
        arm_obj.animation_data_create()
    act = arm_obj.animation_data.action or bpy.data.actions.new(name="VRoid_BlackWidow_Dismount")
    act.use_fake_user = True
    arm_obj.animation_data.action = act

    for pb in arm_obj.pose.bones:
        pb.scale = (1.0, 1.0, 1.0)
        pb.rotation_mode = 'QUATERNION'

    poses = get_key_poses()
    body_bone_names = list(poses["blackwidow_impact"].keys())
    prev_quats = {}

    hips_rest_w = arm_obj.matrix_world @ hips_pb.bone.head_local
    p_bar = Vector((0.0, 0.0, BAR_HEIGHT_Z))
    pendulum_r = 0.42

    # Phase 1 (F1..26): Alive Upside-Down Hang
    for f in range(FRAME_START, FRAME_HANG_END + 1):
        if root_pb:
            root_pb.location = Vector((0, 0, 0))
            root_pb.rotation_quaternion = Quaternion((1, 0, 0, 0))

        phase = 2.0 * math.pi * ((f - 1) / 26.0)
        sway_deg = 0.8 * math.sin(phase)
        breath = 1.5 * math.sin(phase * 1.5)
        head_tilt = 5.0 * math.sin(clamp((f - 10) / 12.0, 0.0, 1.0) * math.pi)
        theta = math.radians(sway_deg)

        hips_w = p_bar + Vector((0.0, pendulum_r * math.sin(theta), -pendulum_r * math.cos(theta)))
        set_bone_anat_loc(hips_pb, arm_obj.matrix_world.to_3x3().inverted() @ (hips_w - hips_rest_w))
        set_bone_anat_rot(hips_pb, anat_quat(-sway_deg, 180.0, 0.0), prev_quats)

        for bname in body_bone_names:
            pb = arm_obj.pose.bones.get(bname)
            if pb:
                rx, ry, rz = poses["hang_idle"][bname]
                if bname == "J_Bip_C_Chest":
                    rx += breath
                elif bname == "J_Bip_C_Head":
                    rz += head_tilt
                set_bone_anat_rot(pb, anat_quat(rx, ry, rz), prev_quats)
        apply_hand_preset(arm_obj, 'L', 'RELAXED', 1.0, prev_quats)
        apply_hand_preset(arm_obj, 'R', 'RELAXED', 1.0, prev_quats)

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

    # Release kinematics at theta = +45 deg
    theta_rel = math.radians(45.0)
    hips_rel_w = p_bar + Vector((0.0, pendulum_r * math.sin(theta_rel), -pendulum_r * math.cos(theta_rel)))
    land_hips_z = 0.44
    air_time = (FRAME_IMPACT - FRAME_RELEASE) / FPS
    # Solve vz0 for true gravity g = 12.5 m/s^2
    vz0 = (land_hips_z - hips_rel_w.z + 0.5 * GRAVITY * (air_time ** 2)) / air_time

    total_pitch_deg = 540.0 if EXTRA_FULL_FLIP else 180.0
    total_twist_deg = 180.0

    # Phases 2..6 (F27..120)
    for f in range(FRAME_HANG_END + 1, FRAME_END + 1):
        if root_pb:
            root_pb.location = Vector((0, 0, 0))
            root_pb.rotation_quaternion = Quaternion((1, 0, 0, 0))

        if f <= FRAME_SWING_BACK:
            u = ease_in_out_cubic((f - FRAME_HANG_END) / max(1, FRAME_SWING_BACK - FRAME_HANG_END))
            theta_deg = lerp(0.0, -24.0, u)
            theta = math.radians(theta_deg)
            hips_w = p_bar + Vector((0.0, pendulum_r * math.sin(theta), -pendulum_r * math.cos(theta)))
            q_hips = anat_quat(-theta_deg, 180.0, 0.0)
            limb_pose = blend_pose_dicts(poses["hang_idle"], poses["swing_back"], u)
            hand_l, hand_r = 'RELAXED', 'RELAXED'

        elif f <= FRAME_RELEASE:
            u = ease_in_out_cubic((f - FRAME_SWING_BACK) / max(1, FRAME_RELEASE - FRAME_SWING_BACK))
            # Arms lead the whip by 2 frames
            u_arm = ease_in_out_cubic(clamp((f + 2 - FRAME_SWING_BACK) / max(1, FRAME_RELEASE - FRAME_SWING_BACK), 0.0, 1.0))
            theta_deg = lerp(-24.0, 45.0, u)
            theta = math.radians(theta_deg)
            hips_w = p_bar + Vector((0.0, pendulum_r * math.sin(theta), -pendulum_r * math.cos(theta)))
            q_hips = anat_quat(-theta_deg, 180.0, 0.0)
            limb_pose = blend_pose_dicts(poses["swing_back"], poses["swing_surge"], u)
            arm_pose = blend_pose_dicts(poses["swing_back"], poses["swing_surge"], u_arm)
            for ak in limb_pose:
                if "Arm" in ak or "Shoulder" in ak or "Hand" in ak:
                    limb_pose[ak] = arm_pose[ak]
            hand_l, hand_r = 'RELAXED', 'RELAXED'

        elif f < FRAME_IMPACT:
            t_air = (f - FRAME_RELEASE) / FPS
            u_air = (f - FRAME_RELEASE) / max(1, FRAME_IMPACT - FRAME_RELEASE)
            cur_z = hips_rel_w.z + vz0 * t_air - 0.5 * GRAVITY * (t_air ** 2)
            cur_y = hips_rel_w.y + 0.36 * ease_out_cubic(u_air)
            hips_w = Vector((0.0, cur_y, max(land_hips_z, cur_z)))

            # Angular speed peaks at F56..62 during tight tuck, slows as limbs open F66..68
            u_rot = clamp((f - FRAME_RELEASE) / max(1, FRAME_OPEN_START - FRAME_RELEASE), 0.0, 1.0)
            pitch_u = ease_in_out_cubic(u_rot)
            twist_u = smoothstep((u_rot - 0.15) / 0.65)
            q_start = anat_quat(-45.0, 180.0, 0.0)
            q_flip = anat_quat((total_pitch_deg + 45.0) * pitch_u, 0.0, 0.0)
            q_twist = anat_quat(0.0, 0.0, total_twist_deg * twist_u)
            q_lean = anat_quat(-14.0 * smoothstep((u_air - 0.60) / 0.40), 0.0, 0.0)
            q_hips = (q_start @ q_flip @ q_twist @ q_lean).normalized()

            if f <= FRAME_APEX:
                u_s = smoothstep((f - FRAME_RELEASE) / max(1, FRAME_APEX - FRAME_RELEASE))
                limb_pose = blend_pose_dicts(poses["unhook_launch"], poses["tuck_apex"], u_s)
                hand_l, hand_r = 'TUCK_GRAB', 'TUCK_GRAB'
            elif f <= FRAME_OPEN_START:
                u_s = smoothstep((f - FRAME_APEX) / max(1, FRAME_OPEN_START - FRAME_APEX))
                limb_pose = blend_pose_dicts(poses["tuck_apex"], poses["aerodynamic_drop"], u_s)
                hand_l, hand_r = 'RELAXED', 'FIST'
            else:
                u_s = ease_in_quad((f - FRAME_OPEN_START) / max(1, FRAME_IMPACT - FRAME_OPEN_START))
                limb_pose = blend_pose_dicts(poses["aerodynamic_drop"], poses["blackwidow_impact"], u_s)
                hand_l, hand_r = 'RELAXED', 'FIST'

        else:
            if f <= FRAME_COMPRESS_END:
                u_c = ease_out_cubic((f - FRAME_IMPACT) / max(1, FRAME_COMPRESS_END - FRAME_IMPACT))
                dip_z = -0.070 * u_c
                limb_pose = poses["blackwidow_impact"]
            elif f <= FRAME_REBOUND_END:
                u_r = smoothstep((f - FRAME_COMPRESS_END) / max(1, FRAME_REBOUND_END - FRAME_COMPRESS_END))
                dip_z = lerp(-0.070, -0.035, u_r)
                limb_pose = poses["blackwidow_impact"]
            else:
                dip_z = -0.035
                limb_pose = dict(poses["blackwidow_impact"])

            # Overlapping Hero Look-Up (F94..112): Chest F94..104 -> Neck F97..108 -> Head F100..112
            if f >= 94:
                u_ch = ease_in_out_cubic((f - 94) / 10.0)
                u_nk = ease_in_out_cubic((f - 97) / 11.0)
                u_hd = ease_in_out_cubic((f - 100) / 12.0)
                for k in ["J_Bip_C_Spine", "J_Bip_C_Chest", "J_Bip_C_UpperChest"]:
                    a, b = poses["blackwidow_impact"][k], poses["hero_lookup"][k]
                    limb_pose[k] = (lerp(a[0], b[0], u_ch), lerp(a[1], b[1], u_ch), lerp(a[2], b[2], u_ch))
                a_n, b_n = poses["blackwidow_impact"]["J_Bip_C_Neck"], poses["hero_lookup"]["J_Bip_C_Neck"]
                limb_pose["J_Bip_C_Neck"] = (lerp(a_n[0], b_n[0], u_nk), lerp(a_n[1], b_n[1], u_nk), lerp(a_n[2], b_n[2], u_nk))
                a_h, b_h = poses["blackwidow_impact"]["J_Bip_C_Head"], poses["hero_lookup"]["J_Bip_C_Head"]
                limb_pose["J_Bip_C_Head"] = (lerp(a_h[0], b_h[0], u_hd), lerp(a_h[1], b_h[1], u_hd), lerp(a_h[2], b_h[2], u_hd))
                for k in ["J_Bip_L_UpperLeg", "J_Bip_L_LowerLeg", "J_Bip_L_Foot",
                          "J_Bip_R_UpperLeg", "J_Bip_R_LowerLeg", "J_Bip_R_Foot",
                          "J_Bip_L_Shoulder", "J_Bip_L_UpperArm", "J_Bip_L_LowerArm", "J_Bip_L_Hand",
                          "J_Bip_R_Shoulder", "J_Bip_R_UpperArm", "J_Bip_R_LowerArm", "J_Bip_R_Hand"]:
                    a, b = poses["blackwidow_impact"][k], poses["hero_lookup"][k]
                    limb_pose[k] = (lerp(a[0], b[0], u_ch), lerp(a[1], b[1], u_ch), lerp(a[2], b[2], u_ch))

            if f >= 113:
                breath_end = 1.0 * math.sin(2.0 * math.pi * ((f - 113) / 7.0))
                cx, cy, cz = limb_pose["J_Bip_C_Chest"]
                limb_pose["J_Bip_C_Chest"] = (cx + breath_end, cy, cz)

            hips_w = Vector((0.0, hips_rel_w.y + 0.36, land_hips_z + dip_z))
            q_hips = anat_quat(-14.0, 0.0, 0.0)
            hand_l, hand_r = 'RELAXED', 'FIST'

        set_bone_anat_loc(hips_pb, arm_obj.matrix_world.to_3x3().inverted() @ (hips_w - hips_rest_w))
        set_bone_anat_rot(hips_pb, q_hips, prev_quats)

        for bname in body_bone_names:
            pb = arm_obj.pose.bones.get(bname)
            if pb:
                rx, ry, rz = limb_pose[bname]
                set_bone_anat_rot(pb, anat_quat(rx, ry, rz), prev_quats)

        apply_hand_preset(arm_obj, 'L', hand_l, 1.0, prev_quats)
        apply_hand_preset(arm_obj, 'R', hand_r, 1.0, prev_quats)

        # Exact floor clamping at Z = 0.000m from impact onward
        if f >= FRAME_IMPACT:
            bpy.context.view_layer.update()
            lows = []
            for cname, off in [
                ("J_Bip_L_ToeBase", SHOE_SOLE_OFFSET),
                ("J_Bip_R_ToeBase", SHOE_SOLE_OFFSET),
                ("J_Bip_R_Hand", FIST_FLOOR_OFFSET),
            ]:
                cpb = arm_obj.pose.bones.get(cname)
                if cpb:
                    lows.append((arm_obj.matrix_world @ cpb.head).z - off)
            if lows:
                z_fix = -min(lows)
                adj = Vector((0.0, 0.0, z_fix))
                hips_pb.location += hips_pb.bone.matrix_local.to_3x3().inverted() @ (
                    arm_obj.matrix_world.to_3x3().inverted() @ adj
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
    bake_damped_hair_and_coat(arm_obj, FRAME_START, FRAME_END)
    ensure_gate1_guides()
    setup_shockwave_ring(arm_obj)
    setup_spring_damped_camera(arm_obj)

    for id_db in (arm_obj, bpy.data.objects["Cam_Master"], bpy.data.objects["Cam_Master"].data):
        for fc in get_action_fcurves(id_db):
            for kp in fc.keyframe_points:
                kp.interpolation = 'BEZIER'
                kp.handle_left_type = 'AUTO_CLAMPED'
                kp.handle_right_type = 'AUTO_CLAMPED'

    scene.frame_set(FRAME_IMPACT)
    bpy.context.view_layer.update()
    print("SUCCESS: Prompt 1 & 2 act0_blackwidow_dismount built (Frames 1-120 @ 30fps).")


if __name__ == "__main__":
    build_blackwidow_dismount()
