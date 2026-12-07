"""Reusable Mixamo / Uthana -> VRoid retarget-and-bake pipeline for Blender 5.2+.

Uses world-space rest-pose delta rotations so it is immune to VRM vertical
(+Z) bone-tail orientations and A-pose/T-pose differences, plus hip-height-scaled
root translation and NLA track sequencing for multi-clip workflows.
"""

import math
import os
import bpy


# Canonical humanoid bone mapping: VRoid J_Bip_* -> Mixamo/Uthana base name
VROID_TO_HUMANOID = {
    "J_Bip_C_Hips": "Hips",
    "J_Bip_C_Spine": "Spine",
    "J_Bip_C_Chest": "Spine1",
    "J_Bip_C_UpperChest": "Spine2",
    "J_Bip_C_Neck": "Neck",
    "J_Bip_C_Head": "Head",
    "J_Bip_L_Shoulder": "LeftShoulder",
    "J_Bip_L_UpperArm": "LeftArm",
    "J_Bip_L_LowerArm": "LeftForeArm",
    "J_Bip_L_Hand": "LeftHand",
    "J_Bip_R_Shoulder": "RightShoulder",
    "J_Bip_R_UpperArm": "RightArm",
    "J_Bip_R_LowerArm": "RightForeArm",
    "J_Bip_R_Hand": "RightHand",
    "J_Bip_L_UpperLeg": "LeftUpLeg",
    "J_Bip_L_LowerLeg": "LeftLeg",
    "J_Bip_L_Foot": "LeftFoot",
    "J_Bip_L_ToeBase": "LeftToeBase",
    "J_Bip_R_UpperLeg": "RightUpLeg",
    "J_Bip_R_LowerLeg": "RightLeg",
    "J_Bip_R_Foot": "RightFoot",
    "J_Bip_R_ToeBase": "RightToeBase",
}

for _side, _vside in [("Left", "L"), ("Right", "R")]:
    for _fname, _vfname in [
        ("Thumb", "Thumb"),
        ("Index", "Index"),
        ("Middle", "Middle"),
        ("Ring", "Ring"),
        ("Pinky", "Little"),
    ]:
        for _idx in ("1", "2", "3"):
            VROID_TO_HUMANOID[f"J_Bip_{_vside}_{_vfname}{_idx}"] = (
                f"{_side}Hand{_fname}{_idx}"
            )


def _resolve_source_bone(src_arm, base_name: str) -> str | None:
    """Resolve a canonical bone name on Mixamo (mixamorig:*) or Uthana rigs."""
    bones = src_arm.data.bones
    for candidate in (
        f"mixamorig:{base_name}",
        base_name,
        base_name.lower(),
    ):
        if candidate in bones:
            return candidate
    return None


def build_bone_map(vroid_arm, src_arm) -> dict[str, str]:
    """Return {vroid_bone_name: src_bone_name} for all matching bones."""
    mapping = {}
    for v_bone, h_name in VROID_TO_HUMANOID.items():
        if v_bone not in vroid_arm.pose.bones:
            continue
        s_bone = _resolve_source_bone(src_arm, h_name)
        if s_bone and s_bone in src_arm.pose.bones:
            mapping[v_bone] = s_bone
    return mapping


def align_facing_z(vroid_arm, src_arm) -> bool:
    """Rotate src_arm 180 deg on Z in Object Mode if it faces opposite to vroid_arm."""
    v_l = (vroid_arm.matrix_world @ vroid_arm.data.bones["J_Bip_L_UpperArm"].head_local).x
    v_r = (vroid_arm.matrix_world @ vroid_arm.data.bones["J_Bip_R_UpperArm"].head_local).x

    s_l_name = _resolve_source_bone(src_arm, "LeftArm")
    s_r_name = _resolve_source_bone(src_arm, "RightArm")
    if not s_l_name or not s_r_name:
        return False

    s_l = (src_arm.matrix_world @ src_arm.data.bones[s_l_name].head_local).x
    s_r = (src_arm.matrix_world @ src_arm.data.bones[s_r_name].head_local).x

    if (v_l - v_r) * (s_l - s_r) < 0:
        src_arm.rotation_euler[2] += math.radians(180.0)
        bpy.context.view_layer.update()
        return True
    return False


def import_motion_source(filepath: str, fps: int = 30):
    """Set scene FPS and import an FBX (Mixamo/Uthana) or GLB/GLTF (Uthana) rig."""
    bpy.context.scene.render.fps = fps
    before = {o.name for o in bpy.data.objects if o.type == "ARMATURE"}

    ext = os.path.splitext(filepath)[1].lower()
    if ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=filepath, automatic_bone_orientation=True)
    elif ext in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=filepath)
    else:
        raise ValueError(f"Unsupported motion file extension: {ext}")

    after = [o for o in bpy.data.objects if o.type == "ARMATURE" and o.name not in before]
    if not after:
        raise RuntimeError(f"No new armature found after importing {filepath}")
    return after[0]


def transfer_motion_to_vroid(
    vroid_arm,
    src_arm,
    action_name: str = "VRoid_Action",
    push_to_nla: bool = True,
    preview_only: bool = False,
):
    """Transfer animation from src_arm to vroid_arm via world-space rest-pose deltas.

    If preview_only=True, applies only the middle frame without baking all frames
    so you can visually verify the pose via a viewport screenshot first.
    """
    if bpy.context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")

    align_facing_z(vroid_arm, src_arm)
    bone_map = build_bone_map(vroid_arm, src_arm)
    if not bone_map:
        raise RuntimeError("No matching bones found between VRoid and source rig.")

    trg_mw = vroid_arm.matrix_world
    src_mw = src_arm.matrix_world

    trg_rest_rot = {
        tb: (trg_mw @ vroid_arm.data.bones[tb].matrix_local).to_3x3() for tb in bone_map
    }
    src_rest_rot = {
        sb: (src_mw @ src_arm.data.bones[sb].matrix_local).to_3x3()
        for sb in bone_map.values()
    }

    trg_hips = "J_Bip_C_Hips"
    src_hips = bone_map.get(trg_hips)
    trg_hip_h = (trg_mw @ vroid_arm.data.bones[trg_hips].head_local).z
    src_hip_h = (src_mw @ src_arm.data.bones[src_hips].head_local).z if src_hips else 1.0
    hip_scale = trg_hip_h / src_hip_h if abs(src_hip_h) > 1e-6 else 1.0
    src_hips_rest_pos = src_mw @ src_arm.data.bones[src_hips].head_local if src_hips else None
    trg_hips_rest_pos = trg_mw @ vroid_arm.data.bones[trg_hips].head_local

    src_act = src_arm.animation_data.action if src_arm.animation_data else None
    if not src_act:
        raise RuntimeError(f"Source armature '{src_arm.name}' has no active Action.")

    f_start = int(round(src_act.frame_range[0]))
    f_end = int(round(src_act.frame_range[1]))
    mid_frame = int(round((f_start + f_end) / 2.0))

    for tb in bone_map:
        vroid_arm.pose.bones[tb].rotation_mode = "QUATERNION"

    bone_order = [b.name for b in vroid_arm.data.bones if b.name in bone_map]

    def _apply_frame(frame: int, keyframe: bool):
        bpy.context.scene.frame_set(frame)
        bpy.context.view_layer.update()
        for tb in bone_order:
            sb = bone_map[tb]
            src_pb = src_arm.pose.bones[sb]
            trg_pb = vroid_arm.pose.bones[tb]

            R_src_pose = (src_mw @ src_pb.matrix).to_3x3()
            delta_world = R_src_pose @ src_rest_rot[sb].inverted()
            R_trg_world = delta_world @ trg_rest_rot[tb]

            M_trg_world = R_trg_world.to_4x4()
            if tb == trg_hips and src_hips_rest_pos is not None:
                src_hips_pos = src_mw @ src_pb.matrix.translation
                hips_delta = (src_hips_pos - src_hips_rest_pos) * hip_scale
                M_trg_world.translation = trg_hips_rest_pos + hips_delta
            else:
                M_trg_world.translation = trg_mw @ trg_pb.matrix.translation

            trg_pb.matrix = trg_mw.inverted() @ M_trg_world
            bpy.context.view_layer.update()

            if keyframe:
                trg_pb.keyframe_insert("rotation_quaternion", frame=frame)
                if tb == trg_hips:
                    trg_pb.keyframe_insert("location", frame=frame)

    if preview_only:
        _apply_frame(mid_frame, keyframe=False)
        return {"mid_frame": mid_frame, "frame_range": (f_start, f_end), "bones": len(bone_map)}

    if not vroid_arm.animation_data:
        vroid_arm.animation_data_create()

    act = bpy.data.actions.new(name=action_name)
    act.use_fake_user = True
    vroid_arm.animation_data.action = act

    bpy.context.scene.frame_start = f_start
    bpy.context.scene.frame_end = f_end

    for f in range(f_start, f_end + 1):
        _apply_frame(f, keyframe=True)

    if push_to_nla:
        track = vroid_arm.animation_data.nla_tracks.new()
        track.name = f"CLIP_{action_name}"
        start_at = 1
        # Sequence after any existing NLA strips
        for existing in vroid_arm.animation_data.nla_tracks:
            for strip in existing.strips:
                start_at = max(start_at, int(round(strip.frame_end)) + 1)
        strip = track.strips.new(action_name, start_at, act)
        strip.name = action_name
        vroid_arm.animation_data.action = None

    return {
        "action": act.name,
        "frame_range": (f_start, f_end),
        "bones": len(bone_map),
        "push_to_nla": push_to_nla,
    }


def cleanup_source_rig(src_arm):
    """Remove temporary Mixamo/Uthana armature and its child meshes."""
    if bpy.context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    to_delete = list(src_arm.children) + [src_arm]
    for ob in to_delete:
        bpy.data.objects.remove(ob, do_unlink=True)
