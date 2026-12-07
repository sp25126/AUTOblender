import bpy
import math
import random
from mathutils import Vector, Matrix, Quaternion, Euler

# ==============================================================================
# CONFIGURATION
# ==============================================================================
FPS = 30
FRAME_PRESERVE_END = 48     # Keep F1-48 100% untouched
FRAME_ARM_START = 49        # Start fixing 2.0s arm lift & camera
FRAME_GAUNTLET_SHOW = 90    # Seam into your premade Gauntlet presentation
FRAME_MIND_STONE = 142      # Mind Stone ignition peak recoil
FRAME_LEV_START = 150       # Right hand/Gauntlet HARD LOCK anchor frame
FRAME_END = 186             # End of Cosmic Levitation (6.2s @ 30 FPS)

LEVITATION_HEIGHT = 0.88    # Vertical lift in meters
SHOE_SOLE_OFFSET = 0.041
SAVE_BACKUP = False         # Already running on an isolated test copy

RIGHT_ARM_BONES = [
    "J_Bip_R_Shoulder", "J_Bip_R_UpperArm", "J_Bip_R_LowerArm", "J_Bip_R_Hand",
    "J_Bip_R_Thumb1", "J_Bip_R_Thumb2", "J_Bip_R_Thumb3",
    "J_Bip_R_Index1", "J_Bip_R_Index2", "J_Bip_R_Index3",
    "J_Bip_R_Middle1", "J_Bip_R_Middle2", "J_Bip_R_Middle3",
    "J_Bip_R_Ring1", "J_Bip_R_Ring2", "J_Bip_R_Ring3",
    "J_Bip_R_Little1", "J_Bip_R_Little2", "J_Bip_R_Little3",
]

LEFT_ARM_BONES = [
    "J_Bip_L_Shoulder", "J_Bip_L_UpperArm", "J_Bip_L_LowerArm", "J_Bip_L_Hand",
    "J_Bip_L_Thumb1", "J_Bip_L_Thumb2", "J_Bip_L_Thumb3",
    "J_Bip_L_Index1", "J_Bip_L_Index2", "J_Bip_L_Index3",
    "J_Bip_L_Middle1", "J_Bip_L_Middle2", "J_Bip_L_Middle3",
    "J_Bip_L_Ring1", "J_Bip_L_Ring2", "J_Bip_L_Ring3",
    "J_Bip_L_Little1", "J_Bip_L_Little2", "J_Bip_L_Little3",
]

TORSO_HEAD_BONES = [
    "J_Bip_C_Hips", "J_Bip_C_Spine", "J_Bip_C_Chest", "J_Bip_C_UpperChest",
    "J_Bip_C_Neck", "J_Bip_C_Head", "J_Adj_L_FaceEye", "J_Adj_R_FaceEye",
]

LEG_BONES = [
    "J_Bip_L_UpperLeg", "J_Bip_L_LowerLeg", "J_Bip_L_Foot", "J_Bip_L_ToeBase",
    "J_Bip_R_UpperLeg", "J_Bip_R_LowerLeg", "J_Bip_R_Foot", "J_Bip_R_ToeBase",
]


# ==============================================================================
# BLENDER 5.2 CHANNELBAG & THERMAL-SAFE UTILITIES
# ==============================================================================
def set_thermal_safe_mode(scene):
    scene.render.fps = FPS
    scene.frame_start = 1
    scene.frame_end = FRAME_END
    scene.render.use_simplify = True
    scene.render.simplify_subdivision = 0
    if hasattr(scene.render, "use_persistent_data"):
        scene.render.use_persistent_data = False
    scr = bpy.context.window_manager.windows[0].screen
    for area in scr.areas:
        if area.type == 'VIEW_3D':
            for space in area.spaces:
                if space.type == 'VIEW_3D':
                    space.shading.type = 'SOLID'


def get_action_fcurves(action):
    """Blender 5.2 Channelbag-safe F-curve accessor with legacy fallback."""
    if action is None:
        return []
    try:
        from bpy_extras import anim_utils
        if hasattr(action, "slots") and len(action.slots) > 0:
            cbag = anim_utils.action_get_channelbag_for_slot(action, action.slots[0])
            if cbag is not None:
                return cbag.fcurves
    except Exception:
        pass
    return getattr(action, "fcurves", [])


def clear_keys_in_range(obj, data_path_substrings, f_start, f_end):
    if not obj or not obj.animation_data or not obj.animation_data.action:
        return
    fcurves = get_action_fcurves(obj.animation_data.action)
    for fc in fcurves:
        if any(sub in fc.data_path for sub in data_path_substrings):
            pts = fc.keyframe_points
            for i in range(len(pts) - 1, -1, -1):
                if f_start <= pts[i].co.x <= f_end:
                    pts.remove(pts[i], fast=True)
            fc.update()


def set_bezier_autoclamped(obj, f_start, f_end):
    if not obj or not obj.animation_data or not obj.animation_data.action:
        return
    for fc in get_action_fcurves(obj.animation_data.action):
        for kp in fc.keyframe_points:
            if f_start <= kp.co.x <= f_end:
                kp.interpolation = 'BEZIER'
                kp.handle_left_type = 'AUTO_CLAMPED'
                kp.handle_right_type = 'AUTO_CLAMPED'
        fc.update()


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


def smoothstep(t):
    t = clamp(t, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def smootherstep(t):
    t = clamp(t, 0.0, 1.0)
    return t * t * t * (t * (t * 6.0 - 15.0) + 10.0)


def ease_out_back(t, s=1.25):
    t = clamp(t, 0.0, 1.0) - 1.0
    return 1.0 + t * t * ((s + 1.0) * t + s)


# ==============================================================================
# SCENE INTROSPECTION
# ==============================================================================
def find_scene_objects():
    arm = bpy.data.objects.get("Armature")
    if arm is None:
        arms = [o for o in bpy.data.objects if o.type == 'ARMATURE' and "J_Bip_C_Hips" in o.pose.bones]
        if not arms:
            raise RuntimeError("Could not find JULI-E Armature with J_Bip_C_Hips.")
        arm = arms[0]

    cam = bpy.data.objects.get("Cam_Master") or bpy.context.scene.camera
    if cam is None:
        cams = [o for o in bpy.data.objects if o.type == 'CAMERA']
        if not cams:
            raise RuntimeError("Could not find Cam_Master or any camera.")
        cam = cams[0]

    face = bpy.data.objects.get("Face")
    if face is None:
        faces = [o for o in bpy.data.objects if o.type == 'MESH' and o.data.shape_keys and
                 any(k.name.startswith("Fcl_") for k in o.data.shape_keys.key_blocks)]
        face = faces[0] if faces else None

    return arm, cam, face


def compute_char_basis(arm):
    """Build exact armature-space orthonormal basis: +X Right, +Y Forward, +Z Up."""
    b_r = arm.data.bones.get("J_Bip_R_UpperArm")
    b_l = arm.data.bones.get("J_Bip_L_UpperArm")
    up = Vector((0.0, 0.0, 1.0))
    if b_r and b_l:
        right = (b_r.head_local - b_l.head_local)
        right.z = 0.0
        right.normalize()
    else:
        right = Vector((1.0, 0.0, 0.0))
    fwd = up.cross(right).normalized()
    right = fwd.cross(up).normalized()
    return right, fwd, up


def anat_delta_to_local_quat(arm, bone_name, pitch_deg=0.0, roll_deg=0.0, yaw_deg=0.0, basis=None):
    pbone = arm.pose.bones.get(bone_name)
    if pbone is None:
        return Quaternion((1.0, 0.0, 0.0, 0.0))
    right, fwd, up = basis if basis else compute_char_basis(arm)
    q_x = Quaternion(right, math.radians(pitch_deg))
    q_y = Quaternion(fwd, math.radians(roll_deg))
    q_z = Quaternion(up, math.radians(yaw_deg))
    q_anat = (q_z @ q_y @ q_x).normalized()

    q_rest = pbone.bone.matrix_local.to_quaternion()
    q_local = (q_rest.inverted() @ q_anat @ q_rest).normalized()
    return q_local


def cont_quat(q_new, q_prev):
    if q_prev is not None and q_new.dot(q_prev) < 0.0:
        return -q_new
    return q_new


def snapshot_pose(scene, arm, frame, bone_names):
    scene.frame_set(frame)
    bpy.context.view_layer.update()
    snap = {}
    for bname in bone_names:
        pb = arm.pose.bones.get(bname)
        if pb:
            pb.rotation_mode = 'QUATERNION'
            snap[bname] = {
                "loc": pb.location.copy(),
                "quat": pb.rotation_quaternion.copy(),
            }
    return snap


def get_bone_world_pos(arm, bone_name, use_tail=False):
    pb = arm.pose.bones.get(bone_name)
    if not pb:
        return Vector((0.0, 0.0, 1.0))
    pt = pb.tail if use_tail else pb.head
    return arm.matrix_world @ pt


# ==============================================================================
# STEP 1: CLEAN UP STRAY WHITE/PINK ENERGY PIPE ARTIFACTS
# ==============================================================================
def remove_stray_pipe_vfx():
    removed = []
    keywords = ("vein", "surge", "pipe", "tube", "lightning", "energy_curve", "cosmic_curve", "fx_vein")
    for obj in list(bpy.data.objects):
        lname = obj.name.lower()
        if obj.type == 'CURVE' and any(k in lname for k in keywords):
            removed.append(obj.name)
            bpy.data.objects.remove(obj, do_unlink=True)
        elif obj.type == 'CURVE' and getattr(obj.data, "bevel_depth", 0.0) > 0.001:
            if obj.parent and obj.parent.type == 'ARMATURE':
                removed.append(obj.name)
                bpy.data.objects.remove(obj, do_unlink=True)
    print(f"[CLEANUP] Removed stray sleeve/collar curve pipes: {removed}")


# ==============================================================================
# STEP 2: FIX 2.0s RIGHT ARM LIFT (F49-89) — CLAVICLE-LED BIOMECHANICS
# ==============================================================================
def animate_smooth_right_arm_lift(scene, arm, basis):
    snap_48 = snapshot_pose(scene, arm, FRAME_PRESERVE_END, RIGHT_ARM_BONES)
    snap_90 = snapshot_pose(scene, arm, FRAME_GAUNTLET_SHOW, RIGHT_ARM_BONES)

    clear_keys_in_range(arm, [f'pose.bones["{b}"]' for b in RIGHT_ARM_BONES],
                        FRAME_ARM_START, FRAME_GAUNTLET_SHOW - 1)

    prev_q = {b: snap_48[b]["quat"].copy() for b in snap_48}
    finger_delays = {"Thumb": 0, "Index": 0, "Middle": 1, "Ring": 2, "Little": 3}

    for f in range(FRAME_ARM_START, FRAME_GAUNTLET_SHOW):
        t_raw = (f - FRAME_PRESERVE_END) / float(FRAME_GAUNTLET_SHOW - FRAME_PRESERVE_END)

        t_shld = smootherstep((f - (FRAME_PRESERVE_END - 1)) / 36.0)
        t_uarm = smootherstep((f - (FRAME_PRESERVE_END + 2)) / 38.0)
        t_larm = smootherstep((f - (FRAME_PRESERVE_END + 4)) / 36.0)
        t_hand = smootherstep((f - (FRAME_PRESERVE_END + 6)) / 35.0)
        bell = math.sin(math.pi * clamp(t_raw, 0.0, 1.0)) ** 1.35

        b = "J_Bip_R_Shoulder"
        if b in snap_48 and b in snap_90:
            q_base = snap_48[b]["quat"].slerp(snap_90[b]["quat"], t_shld)
            q_arc = anat_delta_to_local_quat(arm, b, pitch_deg=0.0, roll_deg=-5.0 * bell, yaw_deg=4.5 * bell, basis=basis)
            q = cont_quat((q_base @ q_arc).normalized(), prev_q[b])
            pb = arm.pose.bones[b]
            pb.rotation_quaternion = q
            pb.keyframe_insert("rotation_quaternion", frame=f)
            prev_q[b] = q

        b = "J_Bip_R_UpperArm"
        if b in snap_48 and b in snap_90:
            q_base = snap_48[b]["quat"].slerp(snap_90[b]["quat"], t_uarm)
            q_arc = anat_delta_to_local_quat(arm, b, pitch_deg=0.0, roll_deg=18.0 * bell, yaw_deg=14.0 * bell, basis=basis)
            q = cont_quat((q_base @ q_arc).normalized(), prev_q[b])
            pb = arm.pose.bones[b]
            pb.rotation_quaternion = q
            pb.keyframe_insert("rotation_quaternion", frame=f)
            prev_q[b] = q

        b = "J_Bip_R_LowerArm"
        if b in snap_48 and b in snap_90:
            q_base = snap_48[b]["quat"].slerp(snap_90[b]["quat"], t_larm)
            q_arc = anat_delta_to_local_quat(arm, b, pitch_deg=0.0, roll_deg=-6.0 * bell, yaw_deg=10.0 * bell, basis=basis)
            q = cont_quat((q_base @ q_arc).normalized(), prev_q[b])
            pb = arm.pose.bones[b]
            pb.rotation_quaternion = q
            pb.keyframe_insert("rotation_quaternion", frame=f)
            prev_q[b] = q

        b = "J_Bip_R_Hand"
        if b in snap_48 and b in snap_90:
            q_base = snap_48[b]["quat"].slerp(snap_90[b]["quat"], t_hand)
            drag_wave = math.sin(math.pi * clamp(t_raw, 0.0, 1.0)) * (1.0 - 1.4 * t_raw)
            q_arc = anat_delta_to_local_quat(arm, b, pitch_deg=-10.0 * drag_wave, roll_deg=0.0, yaw_deg=0.0, basis=basis)
            q = cont_quat((q_base @ q_arc).normalized(), prev_q[b])
            pb = arm.pose.bones[b]
            pb.rotation_quaternion = q
            pb.keyframe_insert("rotation_quaternion", frame=f)
            prev_q[b] = q

        for b in RIGHT_ARM_BONES[4:]:
            if b in snap_48 and b in snap_90:
                delay = next((d for k, d in finger_delays.items() if k in b), 1)
                t_f = smootherstep((f - (FRAME_PRESERVE_END + 5 + delay)) / 34.0)
                q = cont_quat(snap_48[b]["quat"].slerp(snap_90[b]["quat"], t_f), prev_q[b])
                pb = arm.pose.bones[b]
                pb.rotation_quaternion = q
                pb.keyframe_insert("rotation_quaternion", frame=f)
                prev_q[b] = q

    print("[ARM FIX] Smooth clavicle-led S-curve right arm lift baked (F49-89).")


# ==============================================================================
# STEP 3: LIVING MICRO-MOTION DURING 6-STONE IGNITION (F113-150)
# ==============================================================================
def add_living_micro_motion(scene, arm, face, basis):
    bones_to_breathe = ["J_Bip_C_Chest", "J_Bip_C_UpperChest", "J_Bip_R_Shoulder",
                        "J_Bip_R_Hand", "J_Bip_C_Head", "J_Adj_L_FaceEye", "J_Adj_R_FaceEye"]
    base_poses = {}
    for f in range(113, FRAME_LEV_START + 1):
        base_poses[f] = snapshot_pose(scene, arm, f, bones_to_breathe)

    prev_q = {b: base_poses[113][b]["quat"].copy() for b in base_poses[113]}

    for f in range(113, FRAME_LEV_START + 1):
        t = (f - 113) / float(FRAME_LEV_START - 113)
        env = math.sin(math.pi * t)
        breath = math.sin(2.0 * math.pi * (f - 113) / 36.0) * env
        recoil = math.exp(-((f - FRAME_MIND_STONE) ** 2) / 6.0)

        if "J_Bip_C_Chest" in base_poses[f]:
            q_d = anat_delta_to_local_quat(arm, "J_Bip_C_Chest", pitch_deg=1.5 * breath + 1.0 * recoil, basis=basis)
            q = cont_quat((base_poses[f]["J_Bip_C_Chest"]["quat"] @ q_d).normalized(), prev_q["J_Bip_C_Chest"])
            pb = arm.pose.bones["J_Bip_C_Chest"]
            pb.rotation_quaternion = q
            pb.keyframe_insert("rotation_quaternion", frame=f)
            prev_q["J_Bip_C_Chest"] = q

        if "J_Bip_R_Shoulder" in base_poses[f]:
            q_d = anat_delta_to_local_quat(arm, "J_Bip_R_Shoulder", roll_deg=-0.8 * breath - 1.2 * recoil, basis=basis)
            q = cont_quat((base_poses[f]["J_Bip_R_Shoulder"]["quat"] @ q_d).normalized(), prev_q["J_Bip_R_Shoulder"])
            pb = arm.pose.bones["J_Bip_R_Shoulder"]
            pb.rotation_quaternion = q
            pb.keyframe_insert("rotation_quaternion", frame=f)
            prev_q["J_Bip_R_Shoulder"] = q

        if "J_Bip_R_Hand" in base_poses[f]:
            q_d = anat_delta_to_local_quat(arm, "J_Bip_R_Hand", pitch_deg=2.2 * recoil, basis=basis)
            q = cont_quat((base_poses[f]["J_Bip_R_Hand"]["quat"] @ q_d).normalized(), prev_q["J_Bip_R_Hand"])
            pb = arm.pose.bones["J_Bip_R_Hand"]
            pb.rotation_quaternion = q
            pb.keyframe_insert("rotation_quaternion", frame=f)
            prev_q["J_Bip_R_Hand"] = q

        glance_down = smoothstep((f - 118) / 8.0) * (1.0 - smoothstep((f - 140) / 5.0))
        for eye_b in ("J_Adj_L_FaceEye", "J_Adj_R_FaceEye"):
            if eye_b in base_poses[f]:
                q_d = anat_delta_to_local_quat(arm, eye_b, pitch_deg=-6.5 * glance_down, yaw_deg=5.0 * glance_down, basis=basis)
                q = cont_quat((base_poses[f][eye_b]["quat"] @ q_d).normalized(), prev_q[eye_b])
                pb = arm.pose.bones[eye_b]
                pb.rotation_quaternion = q
                pb.keyframe_insert("rotation_quaternion", frame=f)
                prev_q[eye_b] = q

    if face and face.data.shape_keys:
        kbs = face.data.shape_keys.key_blocks
        def kf_sk(name, frame, val):
            if name in kbs:
                kbs[name].value = val
                kbs[name].keyframe_insert("value", frame=frame)

        kf_sk("Fcl_ALL_Fun", 136, 0.05)
        kf_sk("Fcl_ALL_Fun", 145, 0.38)
        kf_sk("Fcl_ALL_Fun", 150, 0.35)
        kf_sk("Fcl_BRW_Angry", 138, 0.15)
        kf_sk("Fcl_BRW_Angry", 146, 0.32)
        kf_sk("Fcl_EYE_Close", 151, 0.0)
        kf_sk("Fcl_EYE_Close", 154, 1.0)
        kf_sk("Fcl_EYE_Close", 157, 0.0)
        kf_sk("Fcl_ALL_Surprised", 158, 0.0)
        kf_sk("Fcl_ALL_Surprised", 163, 0.18)
        kf_sk("Fcl_ALL_Surprised", 174, 0.0)
        kf_sk("Fcl_BRW_Angry", 176, 0.38)

    print("[LIVING MICRO-MOTION] Breathing, Mind Stone pulse & eye acting applied (F113-150).")


# ==============================================================================
# STEP 4: PART-BY-PART COSMIC LEVITATION (F150-186) WITH HARD RIGHT-HAND LOCK
# ==============================================================================
def animate_cosmic_levitation(scene, arm, basis):
    all_body = RIGHT_ARM_BONES + LEFT_ARM_BONES + TORSO_HEAD_BONES + LEG_BONES
    snap_150 = snapshot_pose(scene, arm, FRAME_LEV_START, all_body)

    clear_keys_in_range(arm, [f'pose.bones["{b}"]' for b in all_body],
                        FRAME_LEV_START + 1, FRAME_END)

    prev_q = {b: snap_150[b]["quat"].copy() for b in snap_150}

    pb_hips = arm.pose.bones["J_Bip_C_Hips"]
    hips_rest_mat = pb_hips.bone.matrix_local.to_3x3()
    arm_world_3x3 = arm.matrix_world.to_3x3()
    world_up_in_hips = (arm_world_3x3 @ hips_rest_mat).inverted() @ Vector((0.0, 0.0, 1.0))
    world_fwd_in_hips = (arm_world_3x3 @ hips_rest_mat).inverted() @ (arm_world_3x3 @ basis[1])

    left_finger_curl = {
        "J_Bip_L_Index1": 14.0, "J_Bip_L_Index2": 18.0, "J_Bip_L_Index3": 10.0,
        "J_Bip_L_Middle1": 20.0, "J_Bip_L_Middle2": 24.0, "J_Bip_L_Middle3": 14.0,
        "J_Bip_L_Ring1": 26.0, "J_Bip_L_Ring2": 30.0, "J_Bip_L_Ring3": 18.0,
        "J_Bip_L_Little1": 32.0, "J_Bip_L_Little2": 36.0, "J_Bip_L_Little3": 22.0,
    }

    for f in range(FRAME_LEV_START + 1, FRAME_END + 1):
        t_all = (f - FRAME_LEV_START) / float(FRAME_END - FRAME_LEV_START)

        for b in RIGHT_ARM_BONES:
            if b in snap_150:
                pb = arm.pose.bones[b]
                pb.rotation_quaternion = snap_150[b]["quat"].copy()
                pb.keyframe_insert("rotation_quaternion", frame=f)

        if f <= 155:
            dip = -0.025 * math.sin(math.pi * (f - 150) / 5.0)
            lift_z = dip
        elif f <= 178:
            lift_z = LEVITATION_HEIGHT * smootherstep((f - 155) / 23.0)
        else:
            t_set = (f - 178) / float(FRAME_END - 178)
            overshoot = 0.035 * math.sin(math.pi * clamp(t_set * 1.15, 0.0, 1.0)) * (1.0 - 0.5 * t_set)
            buoyancy = 0.012 * math.sin(2.0 * math.pi * t_set)
            lift_z = LEVITATION_HEIGHT + overshoot + buoyancy

        t_pelvis_rot = smootherstep((f - 154) / 24.0)
        drift_y = -0.04 * t_pelvis_rot

        pb_hips.location = snap_150["J_Bip_C_Hips"]["loc"] + world_up_in_hips * lift_z + world_fwd_in_hips * drift_y
        pb_hips.keyframe_insert("location", frame=f)

        q_hips_d = anat_delta_to_local_quat(arm, "J_Bip_C_Hips",
                                            pitch_deg=5.0 * t_pelvis_rot,
                                            roll_deg=0.0,
                                            yaw_deg=-5.0 * t_pelvis_rot,
                                            basis=basis)
        q_hips = cont_quat((snap_150["J_Bip_C_Hips"]["quat"] @ q_hips_d).normalized(), prev_q["J_Bip_C_Hips"])
        pb_hips.rotation_quaternion = q_hips
        pb_hips.keyframe_insert("rotation_quaternion", frame=f)
        prev_q["J_Bip_C_Hips"] = q_hips

        t_chest = smootherstep((f - 153) / 22.0)
        inhale = 1.4 * math.sin(math.pi * clamp((f - 155) / 26.0, 0.0, 1.0))
        spine_targets = [
            ("J_Bip_C_Spine", 3.0 * t_chest, 0.0, -1.5 * t_chest),
            ("J_Bip_C_Chest", (4.5 * t_chest) + inhale, 0.0, -2.0 * t_chest),
            ("J_Bip_C_UpperChest", 3.5 * t_chest, 0.0, -1.0 * t_chest),
        ]
        for b, px, ry, yz in spine_targets:
            if b in snap_150:
                qd = anat_delta_to_local_quat(arm, b, pitch_deg=px, roll_deg=ry, yaw_deg=yz, basis=basis)
                q = cont_quat((snap_150[b]["quat"] @ qd).normalized(), prev_q[b])
                pb = arm.pose.bones[b]
                pb.rotation_quaternion = q
                pb.keyframe_insert("rotation_quaternion", frame=f)
                prev_q[b] = q

        dip_lag = math.sin(math.pi * clamp((f - 151) / 14.0, 0.0, 1.0))
        t_head_up = smootherstep((f - 161) / 18.0)
        neck_pitch = -2.0 * dip_lag + 2.0 * t_head_up
        head_pitch = -4.0 * dip_lag + 3.5 * t_head_up
        head_roll = -3.0 * t_head_up
        head_yaw = 4.0 * t_head_up

        for b, px, ry, yz in [
            ("J_Bip_C_Neck", neck_pitch, 0.0, 1.5 * t_head_up),
            ("J_Bip_C_Head", head_pitch, head_roll, head_yaw),
        ]:
            if b in snap_150:
                qd = anat_delta_to_local_quat(arm, b, pitch_deg=px, roll_deg=ry, yaw_deg=yz, basis=basis)
                q = cont_quat((snap_150[b]["quat"] @ qd).normalized(), prev_q[b])
                pb = arm.pose.bones[b]
                pb.rotation_quaternion = q
                pb.keyframe_insert("rotation_quaternion", frame=f)
                prev_q[b] = q

        t_peel = smoothstep((f - 151) / 6.0)
        t_air = smootherstep((f - 157) / 22.0)

        l_thigh_p = 15.0 * t_air
        l_thigh_r = 4.0 * t_air
        l_knee_p = -5.0 * t_peel * (1.0 - t_air) - 34.0 * t_air
        l_foot_p = -24.0 * t_peel * (1.0 - t_air) - 35.0 * t_air
        l_toe_p = 18.0 * t_peel * (1.0 - t_air) - 8.0 * t_air

        r_thigh_p = -6.0 * t_air
        r_thigh_r = -3.0 * t_air
        r_knee_p = -4.0 * t_peel * (1.0 - t_air) - 18.0 * t_air
        r_foot_p = -26.0 * t_peel * (1.0 - t_air) - 38.0 * t_air
        r_toe_p = 20.0 * t_peel * (1.0 - t_air) - 10.0 * t_air

        leg_specs = [
            ("J_Bip_L_UpperLeg", l_thigh_p, l_thigh_r, 3.0 * t_air),
            ("J_Bip_L_LowerLeg", l_knee_p, 0.0, 0.0),
            ("J_Bip_L_Foot", l_foot_p, 0.0, 0.0),
            ("J_Bip_L_ToeBase", l_toe_p, 0.0, 0.0),
            ("J_Bip_R_UpperLeg", r_thigh_p, r_thigh_r, -2.0 * t_air),
            ("J_Bip_R_LowerLeg", r_knee_p, 0.0, 0.0),
            ("J_Bip_R_Foot", r_foot_p, 0.0, 0.0),
            ("J_Bip_R_ToeBase", r_toe_p, 0.0, 0.0),
        ]
        for b, px, ry, yz in leg_specs:
            if b in snap_150:
                qd = anat_delta_to_local_quat(arm, b, pitch_deg=px, roll_deg=ry, yaw_deg=yz, basis=basis)
                q = cont_quat((snap_150[b]["quat"] @ qd).normalized(), prev_q[b])
                pb = arm.pose.bones[b]
                pb.rotation_quaternion = q
                pb.keyframe_insert("rotation_quaternion", frame=f)
                prev_q[b] = q

        drag_env = math.sin(math.pi * clamp((f - 152) / 16.0, 0.0, 1.0))
        t_float = smootherstep((f - 163) / 19.0)
        t_wrist_lag = smootherstep((f - 166) / 18.0)

        left_specs = [
            ("J_Bip_L_Shoulder", 0.0, -4.0 * drag_env + 3.0 * t_float, 0.0),
            ("J_Bip_L_UpperArm", 0.0, -8.0 * drag_env + 22.0 * t_float, 8.0 * drag_env - 6.0 * t_float),
            ("J_Bip_L_LowerArm", 0.0, 6.0 * t_float, -14.0 * drag_env - 28.0 * t_float),
            ("J_Bip_L_Hand", -12.0 * drag_env + 8.0 * t_wrist_lag, 0.0, 0.0),
        ]
        for b, px, ry, yz in left_specs:
            if b in snap_150:
                qd = anat_delta_to_local_quat(arm, b, pitch_deg=px, roll_deg=ry, yaw_deg=yz, basis=basis)
                q = cont_quat((snap_150[b]["quat"] @ qd).normalized(), prev_q[b])
                pb = arm.pose.bones[b]
                pb.rotation_quaternion = q
                pb.keyframe_insert("rotation_quaternion", frame=f)
                prev_q[b] = q

        for b, base_curl in left_finger_curl.items():
            if b in snap_150:
                wave = 3.5 * math.sin(2.0 * math.pi * t_all + (0.4 if "Middle" in b else 0.8 if "Ring" in b else 1.2 if "Little" in b else 0.0))
                qd = anat_delta_to_local_quat(arm, b, pitch_deg=0.0, roll_deg=-(base_curl + wave) * 0.35 * t_float, basis=basis)
                q = cont_quat((snap_150[b]["quat"] @ qd).normalized(), prev_q[b])
                pb = arm.pose.bones[b]
                pb.rotation_quaternion = q
                pb.keyframe_insert("rotation_quaternion", frame=f)
                prev_q[b] = q

    print("[LEVITATION] Part-by-part human levitation baked (F151-186) with Right Hand HARD-LOCKED to F150.")


# ==============================================================================
# STEP 5: CRITICALLY DAMPED HAIR & COAT SKIRT PHYSICS (BAKE LAST!)
# ==============================================================================
def bake_secondary_hair_coat_physics(scene, arm, basis):
    hair_bones = [pb.name for pb in arm.pose.bones if "hairj" in pb.name.lower() or "hair" in pb.name.lower()]
    coat_bones = [pb.name for pb in arm.pose.bones if "coatskirt" in pb.name.lower() or "skirt" in pb.name.lower()]
    sec_bones = [b for b in (hair_bones + coat_bones) if b not in RIGHT_ARM_BONES]
    if not sec_bones:
        return

    snap_150 = snapshot_pose(scene, arm, FRAME_LEV_START, sec_bones)
    clear_keys_in_range(arm, [f'pose.bones["{b}"]' for b in sec_bones], FRAME_LEV_START + 1, FRAME_END)

    head_z = {}
    for f in range(FRAME_LEV_START - 1, FRAME_END + 1):
        scene.frame_set(f)
        bpy.context.view_layer.update()
        head_z[f] = get_bone_world_pos(arm, "J_Bip_C_Head").z

    dt = 1.0 / float(FPS)
    substeps = 3
    sub_dt = dt / substeps
    omega = 10.5
    zeta = 0.92

    state = {b: [0.0, 0.0] for b in sec_bones}
    prev_q = {b: snap_150[b]["quat"].copy() for b in sec_bones}

    for f in range(FRAME_LEV_START + 1, FRAME_END + 1):
        vz = (head_z[f] - head_z[f - 1]) * FPS
        az = ((head_z[f] - head_z[f - 1]) - (head_z[f - 1] - head_z[max(FRAME_LEV_START - 1, f - 2)])) * (FPS ** 2)

        for b in sec_bones:
            pb = arm.pose.bones[b]
            lname = b.lower()
            if "coat" in lname or "skirt" in lname:
                max_deg = 22.0
            elif any(x in lname for x in ("01", "_1", "root")):
                max_deg = 18.0
            elif any(x in lname for x in ("02", "_2", "03", "_3")):
                max_deg = 10.0
            else:
                max_deg = 5.5

            target_deg = clamp((-6.5 * vz) - (0.35 * az), -max_deg, max_deg)

            ang, vel = state[b]
            for _ in range(substeps):
                acc = (omega ** 2) * (target_deg - ang) - (2.0 * zeta * omega * vel)
                vel += acc * sub_dt
                ang += vel * sub_dt
                ang = clamp(ang, -max_deg, max_deg)
            state[b] = [ang, vel]

            qd = anat_delta_to_local_quat(arm, b, pitch_deg=ang, basis=basis)
            q = cont_quat((snap_150[b]["quat"] @ qd).normalized(), prev_q[b])
            pb.rotation_quaternion = q
            pb.keyframe_insert("rotation_quaternion", frame=f)
            prev_q[b] = q

    print(f"[SECONDARY PHYSICS] Baked critically damped hair/coat springs for {len(sec_bones)} bones (F151-186).")


# ==============================================================================
# STEP 6: CINEMA CAMERA FIX (KILL F58 ROLL, F64-82 WHIP & DEAD LEVITATION STOP)
# ==============================================================================
def fix_and_animate_camera(scene, arm, cam, basis):
    scene.render.resolution_x = 1920
    scene.render.resolution_y = 1080
    cam.data.sensor_fit = 'VERTICAL'
    cam.data.sensor_height = 24.0
    cam.data.clip_start = 0.05

    for c in list(cam.constraints):
        if c.type in ('TRACK_TO', 'DAMPED_TRACK', 'LOCKED_TRACK'):
            cam.constraints.remove(c)

    def snap_cam(frame):
        scene.frame_set(frame)
        bpy.context.view_layer.update()
        mat = cam.matrix_world.copy()
        return {
            "loc": mat.to_translation().copy(),
            "quat": mat.to_quaternion().copy(),
            "euler": cam.rotation_euler.copy(),
            "lens": cam.data.lens,
            "look_dir": (mat.to_3x3() @ Vector((0.0, 0.0, -1.0))).normalized(),
        }

    c48 = snap_cam(FRAME_PRESERVE_END)
    c90 = snap_cam(FRAME_GAUNTLET_SHOW)
    c150 = snap_cam(FRAME_LEV_START)

    clear_keys_in_range(cam, ["location", "rotation_euler", "rotation_quaternion"], FRAME_ARM_START, FRAME_GAUNTLET_SHOW - 1)
    clear_keys_in_range(cam, ["location", "rotation_euler", "rotation_quaternion"], FRAME_LEV_START + 1, FRAME_END)
    clear_keys_in_range(cam.data, ["lens"], FRAME_ARM_START, FRAME_GAUNTLET_SHOW - 1)
    clear_keys_in_range(cam.data, ["lens"], FRAME_LEV_START + 1, FRAME_END)

    use_quat = (cam.rotation_mode == 'QUATERNION')

    def write_cam_key(frame, loc, target_pos, lens, roll_deg, prev_rot):
        cam.location = loc
        cam.keyframe_insert("location", frame=frame)
        cam.data.lens = lens
        cam.data.keyframe_insert("lens", frame=frame)

        look_dir = (target_pos - loc).normalized()
        q = look_dir.to_track_quat('-Z', 'Y')
        if abs(roll_deg) > 1e-4:
            q = (q @ Quaternion((0.0, 0.0, 1.0), math.radians(roll_deg))).normalized()

        if use_quat:
            q = cont_quat(q, prev_rot)
            cam.rotation_quaternion = q
            cam.keyframe_insert("rotation_quaternion", frame=frame)
            return q
        else:
            e = q.to_euler(cam.rotation_mode, prev_rot)
            cam.rotation_euler = e
            cam.keyframe_insert("rotation_euler", frame=frame)
            return e.copy()

    scene.frame_set(FRAME_PRESERVE_END)
    bpy.context.view_layer.update()
    t48_focus = get_bone_world_pos(arm, "J_Bip_C_UpperChest")

    scene.frame_set(FRAME_GAUNTLET_SHOW)
    bpy.context.view_layer.update()
    t90_focus = (get_bone_world_pos(arm, "J_Bip_C_Head") * 0.52 +
                 get_bone_world_pos(arm, "J_Bip_R_Hand") * 0.48)

    prev_rot = c48["quat"] if use_quat else c48["euler"]
    for f in range(FRAME_ARM_START, FRAME_GAUNTLET_SHOW):
        scene.frame_set(f)
        bpy.context.view_layer.update()
        t = smootherstep((f - FRAME_PRESERVE_END) / float(FRAME_GAUNTLET_SHOW - FRAME_PRESERVE_END))

        loc = c48["loc"].lerp(c90["loc"], t)
        lens = c48["lens"] + (c90["lens"] - c48["lens"]) * t

        live_chest = get_bone_world_pos(arm, "J_Bip_C_UpperChest")
        live_hand = get_bone_world_pos(arm, "J_Bip_R_Hand")
        live_mid = live_chest * 0.65 + live_hand * 0.35
        target = t48_focus.lerp(t90_focus, t) * 0.55 + live_mid * 0.45

        prev_rot = write_cam_key(f, loc, target, lens, 0.0, prev_rot)

    scene.frame_set(FRAME_LEV_START)
    bpy.context.view_layer.update()
    char_center_150 = get_bone_world_pos(arm, "J_Bip_C_Hips")
    dist_150 = (char_center_150 - c150["loc"]).length
    damped_target = c150["loc"] + c150["look_dir"] * dist_150

    arm_w = arm.matrix_world.to_3x3()
    char_fwd_w = (arm_w @ basis[1]).normalized()
    char_right_w = (arm_w @ basis[0]).normalized()
    base_xy = Vector((char_center_150.x, char_center_150.y, 0.0))

    orbit_rad = math.radians(16.0)
    end_dir = (char_fwd_w * math.cos(orbit_rad) + char_right_w * math.sin(orbit_rad)).normalized()
    c186_loc = base_xy + end_dir * 3.15 + Vector((0.0, 0.0, 0.68))
    c186_lens = 27.0

    target_vel = Vector((0.0, 0.0, 0.0))
    tau = 0.14
    omega_c = 1.0 / tau
    dt = 1.0 / float(FPS)

    prev_rot = c150["quat"] if use_quat else c150["euler"]

    for f in range(FRAME_LEV_START + 1, FRAME_END + 1):
        scene.frame_set(f)
        bpy.context.view_layer.update()

        t_raw = (f - FRAME_LEV_START) / float(FRAME_END - FRAME_LEV_START)
        t_cam = smoothstep(t_raw * 0.94) + 0.06 * t_raw

        loc = c150["loc"].lerp(c186_loc, t_cam)
        loc += char_right_w * (0.14 * math.sin(math.pi * t_cam))
        lens = c150["lens"] + (c186_lens - c150["lens"]) * t_cam

        chest_w = get_bone_world_pos(arm, "J_Bip_C_Chest")
        hips_w = get_bone_world_pos(arm, "J_Bip_C_Hips")
        desired_target = chest_w * 0.62 + hips_w * 0.38

        acc = (omega_c ** 2) * (desired_target - damped_target) - (2.0 * omega_c * target_vel)
        target_vel += acc * dt
        damped_target += target_vel * dt

        dutch_roll = 2.4 * math.sin(math.pi * clamp((f - 154) / 30.0, 0.0, 1.0))
        prev_rot = write_cam_key(f, loc, damped_target, lens, dutch_roll, prev_rot)

    print("[CAMERA FIX] Eliminated F58 roll & F64-82 whip; baked counter-moving low-angle crane (F151-186).")


# ==============================================================================
# STEP 7: LIGHTWEIGHT VERTICAL PARALLAX DEBRIS (ZERO CPU HEAT)
# ==============================================================================
def build_rising_floor_debris(scene, arm):
    col_name = "03_Levitation_Debris"
    old_col = bpy.data.collections.get(col_name)
    if old_col:
        for o in list(old_col.objects):
            bpy.data.objects.remove(o, do_unlink=True)
        bpy.data.collections.remove(old_col)

    col = bpy.data.collections.new(col_name)
    scene.collection.children.link(col)

    mat = bpy.data.materials.get("Mat_Cyber_Debris")
    if mat is None:
        mat = bpy.data.materials.new("Mat_Cyber_Debris")
        mat.use_nodes = True
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        if bsdf:
            bsdf.inputs["Base Color"].default_value = (0.04, 0.05, 0.07, 1.0)
            bsdf.inputs["Metallic"].default_value = 0.6
            bsdf.inputs["Roughness"].default_value = 0.3

    scene.frame_set(FRAME_LEV_START)
    bpy.context.view_layer.update()
    center = get_bone_world_pos(arm, "J_Bip_C_Hips")

    import bmesh
    rng = random.Random(42)
    for i in range(14):
        bm = bmesh.new()
        bmesh.ops.create_icosphere(bm, subdivisions=1, radius=rng.uniform(0.014, 0.038))
        me = bpy.data.meshes.new(f"FX_Lev_Shard_Mesh_{i:02d}")
        bm.to_mesh(me)
        bm.free()
        shard = bpy.data.objects.new(f"FX_Lev_Shard_{i:02d}", me)
        shard.data.materials.append(mat)
        col.objects.link(shard)

        angle = (i / 14.0) * 2.0 * math.pi + rng.uniform(-0.2, 0.2)
        dist = rng.uniform(0.55, 1.65)
        base_loc = Vector((center.x + math.cos(angle) * dist,
                           center.y + math.sin(angle) * dist,
                           rng.uniform(0.02, 0.06)))
        shard.scale = (rng.uniform(0.6, 1.4), rng.uniform(0.5, 1.2), rng.uniform(0.3, 0.8))

        speed_mult = rng.uniform(0.65, 1.45)
        spin_axis = Vector((rng.uniform(-1, 1), rng.uniform(-1, 1), rng.uniform(-1, 1))).normalized()
        spin_rate = rng.uniform(2.0, 5.5)

        shard.location = base_loc + Vector((0, 0, -0.25))
        shard.keyframe_insert("location", frame=1)
        shard.keyframe_insert("location", frame=FRAME_LEV_START - 1)

        for f in range(FRAME_LEV_START, FRAME_END + 1, 2):
            if f <= 157:
                vib = Vector((rng.uniform(-0.008, 0.008), rng.uniform(-0.008, 0.008), rng.uniform(0.0, 0.018)))
                shard.location = base_loc + vib
            else:
                t = smootherstep((f - 157) / float(FRAME_END - 157))
                shard.location = base_loc + Vector((0.0, 0.0, LEVITATION_HEIGHT * speed_mult * t))
            shard.keyframe_insert("location", frame=f)

            shard.rotation_mode = 'QUATERNION'
            shard.rotation_quaternion = Quaternion(spin_axis, spin_rate * ((f - FRAME_LEV_START) / float(FPS)))
            shard.keyframe_insert("rotation_quaternion", frame=f)

    print("[DEBRIS] Created 14 staggered vertical parallax floor shards (F150-186).")


# ==============================================================================
# MASTER EXECUTION
# ==============================================================================
def run():
    scene = bpy.context.scene
    set_thermal_safe_mode(scene)

    arm, cam, face = find_scene_objects()
    basis = compute_char_basis(arm)
    print(f"[AUDIT] Armature={arm.name}, Camera={cam.name}, Face={face.name if face else None}")
    print(f"[AUDIT] Character Basis: Right={basis[0]}, Fwd={basis[1]}, Up={basis[2]}")

    remove_stray_pipe_vfx()
    animate_smooth_right_arm_lift(scene, arm, basis)
    add_living_micro_motion(scene, arm, face, basis)
    animate_cosmic_levitation(scene, arm, basis)
    bake_secondary_hair_coat_physics(scene, arm, basis)
    fix_and_animate_camera(scene, arm, cam, basis)
    build_rising_floor_debris(scene, arm)

    set_bezier_autoclamped(arm, FRAME_ARM_START, FRAME_END)
    set_bezier_autoclamped(cam, FRAME_ARM_START, FRAME_END)
    set_bezier_autoclamped(cam.data, FRAME_ARM_START, FRAME_END)

    scene.frame_set(FRAME_LEV_START)
    bpy.context.view_layer.update()

    out_path = r"c:\Users\saumy\OneDrive\Desktop\animationBLEND\acts\test_master_animated.blend"
    bpy.ops.wm.save_as_mainfile(filepath=out_path)
    print(f"[DONE] Saved test scene (main file untouched) to: {out_path}")


if __name__ == "__main__":
    run()
