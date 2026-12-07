import os
import math
import bpy
from mathutils import Vector, Quaternion, Euler

try:
    from bpy_extras import anim_utils
except ImportError:
    anim_utils = None

# ==============================================================================
# CONFIGURATION
# ==============================================================================
MOBILE_SAFE_EYES = True
EXTRA_FINALE_FRAMES = 68
F_HOLD_START = 110
F_PUSH_END = F_HOLD_START + 28       # F138 (slower 28-frame telephoto push-in)
F_IGNITE = F_HOLD_START + 34         # F144 (dramatic blink-to-ignite)
FINAL_LENS = 95.0

# Natural warm amber/gold bounce matching JULI-E's own iris color
BOUNCE_COLOR = (1.0, 0.65, 0.22)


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


def build_eye_glow_finale():
    scene = bpy.context.scene
    scene.render.fps = 30
    scene.render.use_simplify = True
    scene.render.simplify_subdivision = 0
    scene.render.use_persistent_data = False

    arm = bpy.data.objects["Armature"]
    face = next((o for o in bpy.data.objects if o.type == 'MESH' and o.name.startswith('Face')), None)
    cam = bpy.data.objects["Cam_Master"]

    f_end = F_HOLD_START + EXTRA_FINALE_FRAMES  # 152
    scene.frame_end = f_end

    # --------------------------------------------------------------------------
    # 1. HOLD GROUNDED POSE + SUBTLE BREATHING ACROSS F_HOLD_START..f_end
    # --------------------------------------------------------------------------
    scene.frame_set(F_HOLD_START)
    bpy.context.view_layer.update()
    hold_quats = {pb.name: pb.rotation_quaternion.copy() for pb in arm.pose.bones}
    hips_pb = arm.pose.bones["J_Bip_C_Hips"]
    hold_hips_loc = hips_pb.location.copy()
    chest_pb = arm.pose.bones["J_Bip_C_Chest"]

    for f in range(F_HOLD_START + 1, f_end + 1):
        for pb in arm.pose.bones:
            pb.rotation_quaternion = hold_quats[pb.name].copy()
        hips_pb.location = hold_hips_loc.copy()
        # Subtle chest breathing
        breath = math.radians(0.9 * math.sin(2.0 * math.pi * ((f - F_HOLD_START) / 28.0)))
        chest_pb.rotation_quaternion = (
            hold_quats["J_Bip_C_Chest"] @ Quaternion((1.0, 0.0, 0.0), breath)
        ).normalized()
        hips_pb.keyframe_insert("location", frame=f)
        for pb in arm.pose.bones:
            if pb.name.startswith("J_Bip_") or "HairJ" in pb.name or "CoatSkirt" in pb.name:
                pb.keyframe_insert("rotation_quaternion", frame=f)

    # --------------------------------------------------------------------------
    # 2. CREATE Eye_Mid_Target PARENTED TO J_Bip_C_Head
    # --------------------------------------------------------------------------
    scene.frame_set(F_HOLD_START)
    bpy.context.view_layer.update()
    l_eye_w = arm.matrix_world @ arm.pose.bones["J_Adj_L_FaceEye"].head
    r_eye_w = arm.matrix_world @ arm.pose.bones["J_Adj_R_FaceEye"].head
    eye_mid_w = (l_eye_w + r_eye_w) * 0.5

    eye_tgt = bpy.data.objects.get("Eye_Mid_Target")
    if eye_tgt is None:
        eye_tgt = bpy.data.objects.new("Eye_Mid_Target", None)
        eye_tgt.empty_display_size = 0.03
        scene.collection.objects.link(eye_tgt)

    head_pb = arm.pose.bones["J_Bip_C_Head"]
    head_bone_mat_w = arm.matrix_world @ head_pb.matrix
    eye_tgt.parent = arm
    eye_tgt.parent_type = 'BONE'
    eye_tgt.parent_bone = "J_Bip_C_Head"
    # Local offset relative to head bone tail in Blender bone parenting
    eye_tgt.matrix_world = head_bone_mat_w.copy()
    eye_tgt.location = (head_bone_mat_w.inverted() @ eye_mid_w) - Vector((0.0, head_pb.bone.length, 0.0))
    bpy.context.view_layer.update()

    # Read world midpoint & head forward vector at F_PUSH_END
    scene.frame_set(F_PUSH_END)
    bpy.context.view_layer.update()
    eye_pos_w = (
        (arm.matrix_world @ arm.pose.bones["J_Adj_L_FaceEye"].head)
        + (arm.matrix_world @ arm.pose.bones["J_Adj_R_FaceEye"].head)
    ) * 0.5
    # JULI-E's head faces +Y (cam is on +Y looking -Y); align head_fwd horizontally toward camera
    head_fwd = Vector((0.0, 1.0, 0.08)).normalized()

    # Calculate D_eye from sensor_height=24.0mm, sensor_fit='VERTICAL', FINAL_LENS=95mm
    sensor_h = cam.data.sensor_height  # 24.0mm
    if MOBILE_SAFE_EYES:
        # 9:16 width = (9/16) * (sensor_h * D / lens) = 0.136m -> D ~ 0.957m
        d_eye = (0.136 * FINAL_LENS) / ((9.0 / 16.0) * sensor_h)
    else:
        # 16:9 width = (16/9) * (sensor_h * D / lens) = 0.145m -> D ~ 0.323m
        d_eye = (0.145 * FINAL_LENS) / ((16.0 / 9.0) * sensor_h)

    print(f"Eye_Mid_Target world={tuple(round(x,3) for x in eye_pos_w)} | D_eye={d_eye:.3f}m")

    # --------------------------------------------------------------------------
    # 3. TELEPHOTO EYE PUSH-IN & LETTERBOX BARS (MOBILE_SAFE_EYES)
    # --------------------------------------------------------------------------
    scene.frame_set(F_HOLD_START)
    bpy.context.view_layer.update()
    start_cam_loc = cam.location.copy()
    start_cam_rot = cam.rotation_euler.to_quaternion()
    start_lens = cam.data.lens

    cam.data.dof.use_dof = True
    cam.data.dof.focus_object = eye_tgt
    cam.data.dof.aperture_fstop = 5.6
    cam.data.dof.keyframe_insert("aperture_fstop", frame=F_HOLD_START)

    end_cam_loc = eye_pos_w + head_fwd * d_eye
    end_cam_rot = (eye_pos_w - end_cam_loc).normalized().to_track_quat('-Z', 'Y')

    for f in range(F_HOLD_START, f_end + 1):
        if f <= F_PUSH_END:
            u = ease_in_out_cubic((f - F_HOLD_START) / max(1, F_PUSH_END - F_HOLD_START))
            cam.location = start_cam_loc.lerp(end_cam_loc, u)
            cam.rotation_euler = start_cam_rot.slerp(end_cam_rot, u).to_euler('XYZ')
            cam.data.lens = lerp(start_lens, FINAL_LENS, u)
            cam.data.dof.aperture_fstop = lerp(5.6, 1.4, u)
        else:
            u_c = smoothstep((f - F_PUSH_END) / max(1, f_end - F_PUSH_END))
            vib = 0.004 if f in (F_IGNITE, F_IGNITE + 1) else 0.0
            cam.location = end_cam_loc - head_fwd * (0.015 * u_c) + Vector((0.0, 0.0, vib))
            cam.rotation_euler = end_cam_rot.to_euler('XYZ')
            cam.data.lens = FINAL_LENS
            cam.data.dof.aperture_fstop = 1.4

        cam.keyframe_insert("location", frame=f)
        cam.keyframe_insert("rotation_euler", frame=f)
        cam.data.keyframe_insert("lens", frame=f)
        cam.data.dof.keyframe_insert("aperture_fstop", frame=f)

    # Letterbox bars parented to Cam_Master if MOBILE_SAFE_EYES
    if MOBILE_SAFE_EYES:
        mat_blk = bpy.data.materials.get("Mat_LetterboxBlack")
        if mat_blk is None:
            mat_blk = bpy.data.materials.new("Mat_LetterboxBlack")
            mat_blk.use_nodes = True
            nt = mat_blk.node_tree
            nt.nodes.clear()
            out = nt.nodes.new("ShaderNodeOutputMaterial")
            emis = nt.nodes.new("ShaderNodeEmission")
            emis.inputs["Color"].default_value = (0.0, 0.0, 0.0, 1.0)
            emis.inputs["Strength"].default_value = 0.0
            nt.links.new(emis.outputs["Emission"], out.inputs["Surface"])

        for bname, sgn in [("Cam_EyeStrip_Bar_Top", 1.0), ("Cam_EyeStrip_Bar_Bottom", -1.0)]:
            bar = bpy.data.objects.get(bname)
            if bar is None:
                bpy.ops.mesh.primitive_plane_add(size=0.20, location=(0, 0, 0))
                bar = bpy.context.active_object
                bar.name = bname
                bar.data.materials.append(mat_blk)
            bar.parent = cam
            bar.scale = (1.6, 0.85, 1.0)
            for f in range(1, f_end + 1):
                if f < F_HOLD_START:
                    bar.location = (0.0, sgn * 0.25, -0.35)
                    bar.hide_viewport = True
                    bar.hide_render = True
                else:
                    u = smoothstep((f - F_HOLD_START) / max(1, F_PUSH_END - F_HOLD_START))
                    # Shift strip slightly down (-0.014) so both eyes sit dead-center with zero eye clipping
                    target_y = (0.098 if sgn > 0 else -0.114)
                    y_off = lerp(0.22 * sgn, target_y, u)
                    bar.location = (0.0, y_off, -0.35)
                    bar.hide_viewport = False
                    bar.hide_render = False
                bar.keyframe_insert("location", frame=f)
                bar.keyframe_insert("hide_viewport", frame=f)
                bar.keyframe_insert("hide_render", frame=f)

    # --------------------------------------------------------------------------
    # 4. BLINK-TO-IGNITE & PASSION EXPRESSION (Face SHAPE KEYS)
    # --------------------------------------------------------------------------
    if face and face.data.shape_keys:
        kb = face.data.shape_keys.key_blocks
        def sk(name, val, fr):
            if name in kb:
                kb[name].value = val
                kb[name].keyframe_insert("value", frame=fr)

        sk("Fcl_EYE_Close", 0.0, F_IGNITE - 5)
        sk("Fcl_EYE_Close", 1.0, F_IGNITE - 2)
        sk("Fcl_EYE_Close", 0.0, F_IGNITE)

        # Passion expression: determined brow + intense wide eyes + subtle smile
        sk("Fcl_BRW_Angry", 0.15, F_IGNITE - 3)
        sk("Fcl_BRW_Angry", 0.48, F_IGNITE + 2)
        sk("Fcl_EYE_Spread", 0.0, F_IGNITE - 1)
        sk("Fcl_EYE_Spread", 0.22, F_IGNITE + 1)
        sk("Fcl_ALL_Fun", 0.35, F_IGNITE + 2)

    # --------------------------------------------------------------------------
    # 5. NATURAL HDR EYE GLOW (PRESERVES JULI-E'S OWN IRIS COLOR) + BOUNCE LIGHT
    # --------------------------------------------------------------------------
    iris_mat = bpy.data.materials.get("N00_000_00_EyeIris_00_EYE (Instance)")
    if iris_mat and iris_mat.use_nodes:
        nt = iris_mat.node_tree
        emis = next((n for n in nt.nodes if n.type == "EMISSION"), None)
        tex = next((n for n in nt.nodes if n.type == "TEX_IMAGE"), None)
        if emis and tex:
            # Boost saturation slightly while keeping JULI-E's exact iris color
            hsv = nt.nodes.get("EyeGlow_HSV") or nt.nodes.new("ShaderNodeHueSaturation")
            hsv.name = "EyeGlow_HSV"
            hsv.inputs["Saturation"].default_value = 1.25
            hsv.inputs["Value"].default_value = 1.15
            nt.links.new(tex.outputs["Color"], hsv.inputs["Color"])
            nt.links.new(hsv.outputs["Color"], emis.inputs["Color"])

            str_sock = emis.inputs["Strength"]
            for f, v in [(1, 1.0), (F_IGNITE - 1, 1.0), (F_IGNITE + 4, 14.0), (F_IGNITE + 14, 9.5)]:
                str_sock.default_value = v
                str_sock.keyframe_insert("default_value", frame=f)
            for f in range(F_IGNITE + 16, f_end + 1, 4):
                pulse = 9.5 + 1.0 * math.sin(2.0 * math.pi * ((f - F_IGNITE) / 32.0))
                str_sock.default_value = pulse
                str_sock.keyframe_insert("default_value", frame=f)

    hi_mat = bpy.data.materials.get("N00_000_00_EyeHighlight_00_EYE (Instance)")
    if hi_mat and hi_mat.use_nodes:
        emis_h = next((n for n in hi_mat.node_tree.nodes if n.type == "EMISSION"), None)
        if emis_h:
            sh = emis_h.inputs["Strength"]
            for f, v in [(1, 1.0), (F_IGNITE - 1, 1.0), (F_IGNITE + 4, 18.0), (F_IGNITE + 14, 12.0)]:
                sh.default_value = v
                sh.keyframe_insert("default_value", frame=f)

    # Colored bounce Point Light 7cm in front of eyes
    bounce = bpy.data.objects.get("FX_EyeGlow_Bounce")
    if bounce is None:
        ldata = bpy.data.lights.new("FX_EyeGlow_Bounce", type='POINT')
        bounce = bpy.data.objects.new("FX_EyeGlow_Bounce", ldata)
        scene.collection.objects.link(bounce)
    bounce.parent = eye_tgt
    bounce.location = (0.0, 0.0, 0.07)
    bounce.data.color = BOUNCE_COLOR
    bounce.data.shadow_soft_size = 0.04
    for f, e in [(1, 0.0), (F_IGNITE - 1, 0.0), (F_IGNITE + 4, 2.2), (F_IGNITE + 14, 1.4), (f_end, 1.4)]:
        bounce.data.energy = e
        bounce.data.keyframe_insert("energy", frame=f)

    # --------------------------------------------------------------------------
    # 6. BLENDER 5.2 COMPOSITOR FOG_GLOW BLOOM
    # --------------------------------------------------------------------------
    nt = scene.compositing_node_group
    if nt is None:
        nt = bpy.data.node_groups.new("Act0_Compositor", "CompositorNodeTree")
        scene.compositing_node_group = nt
    nt.nodes.clear()
    rl = nt.nodes.new("CompositorNodeRLayers")
    glare = nt.nodes.new("CompositorNodeGlare")
    glare.inputs["Type"].default_value = "Fog Glow"
    glare.inputs["Threshold"].default_value = 1.4
    glare.inputs["Strength"].default_value = 0.65
    glare.inputs["Size"].default_value = 0.7

    # Blender 5.2 Group Output socket
    out_node = nt.nodes.new("NodeGroupOutput")
    if not nt.interface.items_tree:
        nt.interface.new_socket(name="Image", in_out='OUTPUT', socket_type='NodeSocketColor')
    nt.links.new(rl.outputs["Image"], glare.inputs["Image"])
    nt.links.new(glare.outputs["Image"], out_node.inputs["Image"])

    # Enable Viewport Compositor = CAMERA
    for area in bpy.context.window_manager.windows[0].screen.areas:
        if area.type == 'VIEW_3D':
            for sp in area.spaces:
                if sp.type == 'VIEW_3D':
                    sp.shading.use_compositor = 'CAMERA'

    for id_db in (cam, cam.data):
        for fc in get_action_fcurves(id_db):
            for kp in fc.keyframe_points:
                kp.interpolation = 'BEZIER'
                kp.handle_left_type = 'AUTO_CLAMPED'
                kp.handle_right_type = 'AUTO_CLAMPED'

    scene.frame_set(F_IGNITE + 5)
    bpy.context.view_layer.update()
    print(f"SUCCESS: Eye-Glow Finale built (F{F_HOLD_START}..{f_end}, F_ignite={F_IGNITE}).")


if __name__ == "__main__":
    build_eye_glow_finale()
