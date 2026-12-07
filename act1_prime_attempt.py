import os
import json
import math
import bpy
import bmesh
from mathutils import Vector, Quaternion, Euler, Matrix

try:
    from bpy_extras import anim_utils
except ImportError:
    anim_utils = None

FPS = 30
FRAME_START = 1
FRAME_END = 270
SHOE_SOLE_OFFSET = 0.041
BASE_DIR = r"c:\Users\saumy\OneDrive\Desktop\animationBLEND"


def clamp(v, lo, hi):
    return max(lo, min(hi, v))

def smoothstep(t):
    t = clamp(t, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)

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
# SCENE SETUP & LIGHTWEIGHT CYBER ENVIRONMENT
# ==============================================================================
def setup_scene_and_env():
    scene = bpy.context.scene
    scene.render.fps = FPS
    scene.frame_start = FRAME_START
    scene.frame_end = FRAME_END
    scene.render.use_simplify = True
    scene.render.simplify_subdivision = 0
    scene.render.use_persistent_data = False

    keep = {"Armature", "Body", "Face", "Hair"}
    for ob in list(bpy.data.objects):
        if ob.name not in keep and not ob.name.startswith(("Body", "Face", "Hair")):
            bpy.data.objects.remove(ob, do_unlink=True)

    cols = {}
    for cname in ("01_Character", "02_Environment", "03_Gauntlet_FX", "03_Cosmic_VFX", "04_Cameras"):
        c = bpy.data.collections.get(cname)
        if c is None:
            c = bpy.data.collections.new(cname)
            scene.collection.children.link(c)
        cols[cname] = c

    arm = bpy.data.objects["Armature"]
    for ob in bpy.data.objects:
        if ob == arm or ob.parent == arm:
            for c in list(ob.users_collection):
                c.objects.unlink(ob)
            cols["01_Character"].objects.link(ob)

    # Dark cyber-void floor at Z = 0.0
    bpy.ops.mesh.primitive_plane_add(size=14.0, location=(0.0, 0.0, 0.0))
    floor = bpy.context.view_layer.objects.active
    floor.name = "Env_CyberFloor"
    for c in list(floor.users_collection):
        c.objects.unlink(floor)
    cols["02_Environment"].objects.link(floor)
    mat_f = bpy.data.materials.new("Mat_Act1_CyberFloor")
    mat_f.use_nodes = True
    nt = mat_f.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Roughness"].default_value = 0.35
    tex = nt.nodes.new("ShaderNodeTexChecker")
    tex.inputs["Scale"].default_value = 24.0
    tex.inputs["Color1"].default_value = (0.02, 0.025, 0.035, 1.0)
    tex.inputs["Color2"].default_value = (0.04, 0.09, 0.12, 1.0)
    nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    floor.data.materials.append(mat_f)

    # 2 sci-fi accent pillars outside 9:16 mobile safe zone
    mat_p = bpy.data.materials.new("Mat_HoloPillar")
    mat_p.use_nodes = True
    ntp = mat_p.node_tree
    ntp.nodes.clear()
    ep = ntp.nodes.new("ShaderNodeEmission")
    ep.inputs["Color"].default_value = (0.0, 0.72, 0.95, 1.0)
    ep.inputs["Strength"].default_value = 2.5
    ntp.links.new(ep.outputs["Emission"], ntp.nodes.new("ShaderNodeOutputMaterial").inputs["Surface"])
    for idx, px in enumerate((-1.55, 1.55), start=1):
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(px, -1.6, 1.8))
        pil = bpy.context.view_layer.objects.active
        pil.name = f"Env_HoloPillar_{idx}"
        pil.scale = (0.06, 0.06, 3.6)
        for c in list(pil.users_collection):
            c.objects.unlink(pil)
        cols["02_Environment"].objects.link(pil)
        pil.data.materials.append(mat_p)

    # 3-Point Hero Lighting + FX_Stone_RimLight + FX_Surge_Light
    def add_light(name, ltype, loc, rot_deg, energy, color, size=0.8):
        ld = bpy.data.lights.new(name, type=ltype)
        ld.energy = energy
        ld.color = color
        if ltype == 'AREA':
            ld.size = size
        elif ltype == 'POINT':
            ld.shadow_soft_size = size
        lo = bpy.data.objects.new(name, ld)
        lo.location = loc
        lo.rotation_euler = tuple(math.radians(a) for a in rot_deg)
        cols["02_Environment"].objects.link(lo)
        return lo

    add_light("Light_Key_Cyan", 'AREA', (-1.2, 2.2, 1.5), (65, 0, -25), 55.0, (0.78, 0.95, 1.0), 1.6)
    add_light("Light_Bounce_Floor", 'AREA', (0.0, 1.2, 0.2), (175, 0, 0), 22.0, (0.2, 0.85, 1.0), 2.0)
    add_light("Light_Rim_Back", 'AREA', (0.0, -1.8, 2.2), (-55, 0, 180), 90.0, (1.0, 1.0, 1.0), 1.2)
    stone_rim = add_light("FX_Stone_RimLight", 'POINT', (0.45, 0.55, 1.42), (0, 0, 0), 0.0, (0.69, 0.15, 1.0), 0.12)
    surge_light = add_light("FX_Surge_Light", 'POINT', (0, 0, 0), (0, 0, 0), 0.0, (1.0, 0.88, 0.25), 0.15)
    return cols, stone_rim, surge_light


# ==============================================================================
# PHASE 1: TAPERED ARTICULATED INFINITY GAUNTLET (ZERO SOUP CAN)
# ==============================================================================
def _bone_parent_world(arm, ob, bone_name, target_world_mat):
    ob.parent = arm
    ob.parent_type = 'BONE'
    ob.parent_bone = bone_name
    bpy.context.view_layer.update()
    ob.matrix_world = target_world_mat
    bpy.context.view_layer.update()


def _create_tapered_frustum_mesh(name, r_bottom, r_top, height, segs=12):
    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cone(
        bm, cap_ends=True, cap_tris=False, segments=segs,
        radius1=r_bottom, radius2=r_top, depth=height
    )
    bm.to_mesh(mesh)
    bm.free()
    ob = bpy.data.objects.new(name, mesh)
    return ob


def build_tapered_gauntlet(cols, stone_rim, surge_light):
    arm = bpy.data.objects["Armature"]
    fx_col = cols["03_Gauntlet_FX"]

    # Brushed Gold & Dark Antique Bronze Trim
    mat_gold = bpy.data.materials.new("Mat_Gauntlet_Gold")
    mat_gold.use_nodes = True
    nt_g = mat_gold.node_tree
    bsdf_g = next(n for n in nt_g.nodes if n.type == "BSDF_PRINCIPLED")
    bsdf_g.inputs["Base Color"].default_value = (0.88, 0.64, 0.14, 1.0)
    bsdf_g.inputs["Metallic"].default_value = 0.94
    bsdf_g.inputs["Roughness"].default_value = 0.22
    noise = nt_g.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 45.0
    bump = nt_g.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.06
    nt_g.links.new(noise.outputs["Fac"], bump.inputs["Height"])
    nt_g.links.new(bump.outputs["Normal"], bsdf_g.inputs["Normal"])

    mat_trim = bpy.data.materials.new("Mat_Gauntlet_Trim")
    mat_trim.use_nodes = True
    bsdf_t = next(n for n in mat_trim.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    bsdf_t.inputs["Base Color"].default_value = (0.22, 0.14, 0.05, 1.0)
    bsdf_t.inputs["Metallic"].default_value = 0.88
    bsdf_t.inputs["Roughness"].default_value = 0.36

    # Reset arm to rest pose for exact bone-space mounting
    bpy.context.scene.frame_set(1)
    for pb in arm.pose.bones:
        pb.matrix_basis.identity()
    bpy.context.view_layer.update()

    r_elb = arm.matrix_world @ arm.pose.bones["J_Bip_R_LowerArm"].head
    r_wri = arm.matrix_world @ arm.pose.bones["J_Bip_R_Hand"].head
    forearm_dir = (r_wri - r_elb).normalized()
    forearm_q = forearm_dir.to_track_quat('Z', 'Y').to_matrix().to_4x4()

    # 1. Tapered Forearm Bracer (6 overlapping plates + bronze seam rings)
    forearm_parts = []
    num_plates = 6
    for i in range(num_plates):
        u0 = i / num_plates
        u1 = (i + 1) / num_plates
        r0 = lerp(0.072, 0.050, u0)
        r1 = lerp(0.072, 0.050, u1)
        pos = r_elb.lerp(r_wri, (u0 + u1) * 0.5)
        seg_ob = _create_tapered_frustum_mesh(f"Gauntlet_Forearm_P{i}", r0, r1, 0.032, segs=12)
        fx_col.objects.link(seg_ob)
        seg_ob.data.materials.append(mat_gold)
        bev = seg_ob.modifiers.new("Bevel", 'BEVEL')
        bev.width = 0.0025
        bev.segments = 1
        _bone_parent_world(arm, seg_ob, "J_Bip_R_LowerArm", Matrix.Translation(pos) @ forearm_q)
        forearm_parts.append((seg_ob, 65 + i * 3))

        if i < num_plates - 1:
            seam_pos = r_elb.lerp(r_wri, u1)
            seam = _create_tapered_frustum_mesh(f"Gauntlet_Seam_{i}", r1 * 0.98, r1 * 0.98, 0.006, segs=12)
            fx_col.objects.link(seam)
            seam.data.materials.append(mat_trim)
            _bone_parent_world(arm, seam, "J_Bip_R_LowerArm", Matrix.Translation(seam_pos) @ forearm_q)
            forearm_parts.append((seam, 66 + i * 3))

    # Nanotech energy scan ring sweeping elbow -> wrist (F65..95)
    bpy.ops.mesh.primitive_torus_add(major_radius=0.078, minor_radius=0.004, major_segments=20, minor_segments=6)
    scan_ring = bpy.context.view_layer.objects.active
    scan_ring.name = "FX_Nanotech_ScanRing"
    for c in list(scan_ring.users_collection):
        c.objects.unlink(scan_ring)
    fx_col.objects.link(scan_ring)
    mat_sr = bpy.data.materials.new("Mat_NanotechScan")
    mat_sr.use_nodes = True
    nt_sr = mat_sr.node_tree
    nt_sr.nodes.clear()
    esr = nt_sr.nodes.new("ShaderNodeEmission")
    esr.inputs["Color"].default_value = (1.0, 0.85, 0.25, 1.0)
    esr.inputs["Strength"].default_value = 12.0
    nt_sr.links.new(esr.outputs["Emission"], nt_sr.nodes.new("ShaderNodeOutputMaterial").inputs["Surface"])
    scan_ring.data.materials.append(mat_sr)
    _bone_parent_world(arm, scan_ring, "J_Bip_R_LowerArm", Matrix.Translation(r_elb) @ forearm_q)
    sr_base_loc = scan_ring.location.copy()
    for f in range(1, FRAME_END + 1):
        if f < 65 or f > 96:
            scan_ring.hide_viewport = True
            scan_ring.hide_render = True
        else:
            u = smoothstep((f - 65) / 30.0)
            scan_ring.hide_viewport = False
            scan_ring.hide_render = False
            scan_ring.location = sr_base_loc + Vector((0, lerp(-0.08, 0.14, u), 0))
        scan_ring.keyframe_insert("location", frame=f)
        scan_ring.keyframe_insert("hide_viewport", frame=f)
        scan_ring.keyframe_insert("hide_render", frame=f)

    # 2. Contoured Hand Plate (Gauntlet_Hand -> J_Bip_R_Hand)
    r_mid = arm.matrix_world @ arm.pose.bones["J_Bip_R_Middle1"].head
    hand_center = (r_wri + r_mid) * 0.5 + Vector((0.0, -0.012, 0.014))
    hand_mat = Matrix.Translation(hand_center) @ forearm_dir.to_track_quat('Y', 'Z').to_matrix().to_4x4()

    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, 0, 0))
    hand_plate = bpy.context.view_layer.objects.active
    hand_plate.name = "Gauntlet_Hand"
    for c in list(hand_plate.users_collection):
        c.objects.unlink(hand_plate)
    fx_col.objects.link(hand_plate)
    hand_plate.data.materials.append(mat_gold)
    bev_h = hand_plate.modifiers.new("Bevel", 'BEVEL')
    bev_h.width = 0.005
    bev_h.segments = 1
    _bone_parent_world(arm, hand_plate, "J_Bip_R_Hand", hand_mat)

    # 3. 6 Octagonal Bezels + Faceted Stones (F112..143 staccato ignition)
    stones_cfg = [
        ("Stone_Power",   (-0.024, 0.036, 0.014), 0.0085, (0.69, 0.15, 1.00, 1.0), 112, 18.0, 11.0),
        ("Stone_Space",   (-0.008, 0.036, 0.014), 0.0085, (0.00, 0.70, 1.00, 1.0), 118, 18.0, 11.0),
        ("Stone_Reality", (0.008,  0.036, 0.014), 0.0085, (1.00, 0.12, 0.18, 1.0), 124, 18.0, 11.0),
        ("Stone_Soul",    (0.024,  0.036, 0.014), 0.0085, (1.00, 0.48, 0.00, 1.0), 130, 18.0, 11.0),
        ("Stone_Time",    (-0.032, 0.002, 0.012), 0.0095, (0.00, 1.00, 0.42, 1.0), 136, 18.0, 11.0),
        ("Stone_Mind",    (0.000, -0.004, 0.016), 0.0140, (1.00, 0.90, 0.16, 1.0), 143, 26.0, 16.0),
    ]
    for sname, sloc, srad, scol, f_ign, peak_e, hold_e in stones_cfg:
        # Octagonal bronze bezel
        bez = _create_tapered_frustum_mesh(f"Bezel_{sname}", srad * 1.35, srad * 1.15, 0.006, segs=8)
        fx_col.objects.link(bez)
        bez.data.materials.append(mat_trim)
        bez.parent = hand_plate
        bez.location = (sloc[0] / 0.072, sloc[1] / 0.082, (sloc[2] - 0.003) / 0.020)
        bez.scale = (1.0 / 0.072, 1.0 / 0.082, 1.0 / 0.020)

        # Faceted flat-shaded gem
        bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=1, radius=srad, location=(0, 0, 0))
        st = bpy.context.view_layer.objects.active
        st.name = sname
        for c in list(st.users_collection):
            c.objects.unlink(st)
        fx_col.objects.link(st)
        st.parent = hand_plate
        st.location = (sloc[0] / 0.072, sloc[1] / 0.082, sloc[2] / 0.020)
        st.scale = (1.0 / 0.072, 1.0 / 0.082, 1.0 / 0.020)

        mat_s = bpy.data.materials.new(f"Mat_{sname}")
        mat_s.use_nodes = True
        nts = mat_s.node_tree
        nts.nodes.clear()
        ems = nts.nodes.new("ShaderNodeEmission")
        ems.inputs["Color"].default_value = scol
        nts.links.new(ems.outputs["Emission"], nts.nodes.new("ShaderNodeOutputMaterial").inputs["Surface"])
        st.data.materials.append(mat_s)

        ss = ems.inputs["Strength"]
        for fk, vk in [(1, 0.2), (f_ign - 1, 0.2), (f_ign, peak_e), (f_ign + 5, hold_e), (FRAME_END, hold_e)]:
            ss.default_value = vk
            ss.keyframe_insert("default_value", frame=fk)

        stone_rim.data.color = scol[:3]
        stone_rim.data.keyframe_insert("color", frame=f_ign)
        stone_rim.data.energy = 32.0 if sname == "Stone_Mind" else 18.0
        stone_rim.data.keyframe_insert("energy", frame=f_ign)
        stone_rim.data.energy = 6.0
        stone_rim.data.keyframe_insert("energy", frame=f_ign + 4)

    stone_rim.data.energy = 0.0
    stone_rim.data.keyframe_insert("energy", frame=1)
    stone_rim.data.keyframe_insert("energy", frame=110)

    # 4. Articulated Armored Finger Caps (Index/Middle/Ring/Little/Thumb 1-2)
    finger_caps = []
    for fname in ("Index", "Middle", "Ring", "Little", "Thumb"):
        for seg, rad in ((1, 0.011), (2, 0.009)):
            bname = f"J_Bip_R_{fname}{seg}"
            pb = arm.pose.bones.get(bname)
            if not pb:
                continue
            p0 = arm.matrix_world @ pb.head
            child_pb = arm.pose.bones.get(f"J_Bip_R_{fname}{seg+1}")
            p1 = (arm.matrix_world @ child_pb.head) if child_pb else (p0 + Vector((0.025, 0, 0)))
            fdir = (p1 - p0).normalized() if (p1 - p0).length > 1e-4 else Vector((1, 0, 0))
            fmid = (p0 + p1) * 0.5
            cap = _create_tapered_frustum_mesh(f"Gauntlet_Finger_{fname}{seg}", rad, rad * 0.85, 0.022, segs=8)
            fx_col.objects.link(cap)
            cap.data.materials.append(mat_gold)
            _bone_parent_world(arm, cap, bname, Matrix.Translation(fmid) @ fdir.to_track_quat('Z', 'Y').to_matrix().to_4x4())
            finger_caps.append((cap, 92 + seg * 4))

    # Nanotech Covering Animation (F65..108)
    for ob, f_start in forearm_parts + [(hand_plate, 86)] + finger_caps:
        base_sc = (0.072, 0.082, 0.020) if ob == hand_plate else (1.0, 1.0, 1.0)
        for f in range(1, FRAME_END + 1):
            if f < f_start:
                ob.scale = (0.001, 0.001, 0.001)
                ob.hide_viewport = True
                ob.hide_render = True
            elif f <= f_start + 7:
                u = smoothstep((f - f_start) / 7.0)
                pop = 1.07 * u if u < 0.80 else lerp(1.07, 1.0, (u - 0.80) / 0.20)
                ob.scale = tuple(s * pop for s in base_sc)
                ob.hide_viewport = False
                ob.hide_render = False
            else:
                ob.scale = base_sc
                ob.hide_viewport = False
                ob.hide_render = False
            ob.keyframe_insert("scale", frame=f)
            ob.keyframe_insert("hide_viewport", frame=f)
            ob.keyframe_insert("hide_render", frame=f)

    # Surge Light parented to J_Bip_R_Hand
    _bone_parent_world(arm, surge_light, "J_Bip_R_Hand", Matrix.Translation(r_wri + Vector((0, 0.05, 0))))
    for f, e in [(1, 0.0), (150, 0.0), (153, 18.0), (165, 9.0), (215, 7.0), (238, 3.0), (FRAME_END, 3.0)]:
        surge_light.data.energy = e
        surge_light.data.keyframe_insert("energy", frame=f)

    # Snap Flash Sphere (F256..270)
    bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=12, radius=1.0, location=(0, 0, 0))
    flash = bpy.context.view_layer.objects.active
    flash.name = "FX_Snap_Flash"
    for c in list(flash.users_collection):
        c.objects.unlink(flash)
    fx_col.objects.link(flash)
    _bone_parent_world(arm, flash, "J_Bip_R_Hand", Matrix.Translation(r_wri))
    mat_fl = bpy.data.materials.new("Mat_SnapFlash")
    mat_fl.use_nodes = True
    ntfl = mat_fl.node_tree
    ntfl.nodes.clear()
    efl = ntfl.nodes.new("ShaderNodeEmission")
    efl.inputs["Color"].default_value = (1.0, 0.95, 0.72, 1.0)
    efl.inputs["Strength"].default_value = 22.0
    ntfl.links.new(efl.outputs["Emission"], ntfl.nodes.new("ShaderNodeOutputMaterial").inputs["Surface"])
    flash.data.materials.append(mat_fl)
    for f in range(1, FRAME_END + 1):
        if f < 256:
            flash.scale = (0.001, 0.001, 0.001)
            flash.hide_viewport = True
            flash.hide_render = True
        elif f <= 258:
            s = 0.28 if f == 257 else 0.08
            flash.scale = (s, s, s)
            flash.hide_viewport = False
            flash.hide_render = False
        else:
            u = ease_out_cubic((f - 258) / 12.0)
            s = lerp(0.18, 6.0, u)
            flash.scale = (s, s, s)
            flash.hide_viewport = False
            flash.hide_render = False
        flash.keyframe_insert("scale", frame=f)
        flash.keyframe_insert("hide_viewport", frame=f)
        flash.keyframe_insert("hide_render", frame=f)

    return hand_plate


# ==============================================================================
# PHASE 2: PROCEDURAL THANOS COSMIC ENERGY VEINS
# ==============================================================================
def build_cosmic_veins(cols):
    arm = bpy.data.objects["Armature"]
    vfx_col = cols["03_Cosmic_VFX"]

    bpy.context.scene.frame_set(1)
    for pb in arm.pose.bones:
        pb.matrix_basis.identity()
    bpy.context.view_layer.update()

    vein_specs = [
        ("Vein_R_Forearm_A", "J_Bip_R_LowerArm", "J_Bip_R_Hand",      (0.69, 0.15, 1.0, 1.0), 151, 158, 0.006),
        ("Vein_R_Forearm_B", "J_Bip_R_LowerArm", "J_Bip_R_Hand",      (0.00, 0.70, 1.0, 1.0), 153, 160, 0.005),
        ("Vein_R_Bicep_A",   "J_Bip_R_UpperArm", "J_Bip_R_LowerArm",  (1.00, 0.12, 0.18, 1.0), 156, 163, 0.006),
        ("Vein_R_Bicep_B",   "J_Bip_R_UpperArm", "J_Bip_R_LowerArm",  (1.00, 0.88, 0.16, 1.0), 158, 165, 0.005),
        ("Vein_R_Shoulder",  "J_Bip_R_Shoulder", "J_Bip_R_UpperArm",  (1.00, 0.48, 0.00, 1.0), 162, 170, 0.005),
        ("Vein_Chest_A",     "J_Bip_C_UpperChest", "J_Bip_R_Shoulder",(0.00, 1.00, 0.42, 1.0), 164, 174, 0.004),
        ("Vein_Neck_A",      "J_Bip_C_Neck",     "J_Bip_C_Head",      (0.69, 0.15, 1.0, 1.0), 168, 178, 0.004),
        ("Vein_Neck_B",      "J_Bip_C_Neck",     "J_Bip_C_Head",      (1.00, 0.88, 0.16, 1.0), 170, 180, 0.003),
        ("Vein_L_Shoulder",  "J_Bip_L_Shoulder", "J_Bip_L_UpperArm",  (0.00, 0.70, 1.0, 1.0), 177, 190, 0.005),
        ("Vein_L_Bicep",     "J_Bip_L_UpperArm", "J_Bip_L_LowerArm",  (1.00, 0.12, 0.18, 1.0), 186, 198, 0.005),
        ("Vein_L_Forearm",   "J_Bip_L_LowerArm", "J_Bip_L_Hand",      (1.00, 0.48, 0.00, 1.0), 195, 208, 0.004),
    ]

    for idx, (vname, b0, b1, col, f_on, f_full, bdepth) in enumerate(vein_specs):
        p0 = arm.matrix_world @ arm.pose.bones[b0].head
        p1 = arm.matrix_world @ arm.pose.bones[b1].head
        # Surface offset ~5-7mm forward/upward so vein hugs outside sleeve/skin
        off = Vector((0.0, 0.055 if "Arm" in b0 or "Shoulder" in b0 else 0.045, 0.015))
        if "Neck" in b0:
            off = Vector((0.025 * (1 if idx % 2 == 0 else -1), 0.042, 0.0))

        cdata = bpy.data.curves.new(vname, 'CURVE')
        cdata.dimensions = '3D'
        cdata.bevel_depth = bdepth
        cdata.bevel_resolution = 2
        sp = cdata.splines.new('BEZIER')
        sp.bezier_points.add(2)
        pts = [p0 + off, p0.lerp(p1, 0.5) + off + Vector((0, 0.012, 0.012 * math.sin(idx))), p1 + off]
        for pi, pt in enumerate(pts):
            bp = sp.bezier_points[pi]
            bp.co = pt
            bp.handle_left_type = 'AUTO'
            bp.handle_right_type = 'AUTO'

        vob = bpy.data.objects.new(vname, cdata)
        vfx_col.objects.link(vob)
        _bone_parent_world(arm, vob, b0, Matrix.Identity(4))

        mat_v = bpy.data.materials.new(f"Mat_{vname}")
        mat_v.use_nodes = True
        ntv = mat_v.node_tree
        ntv.nodes.clear()
        emv = ntv.nodes.new("ShaderNodeEmission")
        emv.inputs["Color"].default_value = col
        ntv.links.new(emv.outputs["Emission"], ntv.nodes.new("ShaderNodeOutputMaterial").inputs["Surface"])
        vob.data.materials.append(mat_v)

        # Animate bevel_factor_end, emission strength, and visibility (hide once retracted at F239)
        for fk, bf in [(1, 0.0), (f_on - 1, 0.0), (f_full, 1.0), (218, 1.0), (238, 0.0)]:
            cdata.bevel_factor_end = bf
            cdata.keyframe_insert("bevel_factor_end", frame=fk)

        es = emv.inputs["Strength"]
        for fk, ev in [(1, 0.0), (f_on - 1, 0.0), (f_on + 3, 20.0), (215, 16.0), (238, 0.0), (FRAME_END, 0.0)]:
            es.default_value = ev
            es.keyframe_insert("default_value", frame=fk)

        for fk, hv in [(1, True), (f_on - 1, True), (f_on, False), (238, False), (239, True)]:
            vob.hide_viewport = hv
            vob.hide_render = hv
            vob.keyframe_insert("hide_viewport", frame=fk)
            vob.keyframe_insert("hide_render", frame=fk)


# ==============================================================================
# PHASE 3: SHOT-BY-SHOT BODY, SNAP, HAIR PHYSICS & FACIAL ACTING (F1..270)
# ==============================================================================
FINGER_NAMES = ["Index", "Middle", "Ring", "Little"]

def apply_hand_state(arm, side, state, prev_quats=None):
    sign = 1.0 if side == 'R' else -1.0
    if state == 'RELAXED':
        curls = [(18, 22, 15), (22, 26, 18), (28, 32, 22), (34, 38, 25)]
        thumb = [(10, 12, -15), (0, 14, -8), (0, 12, 0)]
    elif state == 'FIST':
        curls = [(82, 95, 72), (86, 98, 76), (88, 98, 76), (86, 95, 72)]
        thumb = [(28, 42, -55), (0, 48, -25), (0, 52, -15)]
    elif state == 'SNAP_READY':
        curls = [(10, 12, 8), (68, 82, 55), (82, 92, 70), (85, 95, 72)]
        thumb = [(20, 42, -38), (0, 28, -12), (0, 18, -6)]
    else:  # SNAP_DONE
        curls = [(14, 16, 10), (88, 98, 78), (85, 95, 72), (85, 95, 72)]
        thumb = [(-18, -12, 18), (0, -8, 12), (0, -4, 6)]

    for idx, fname in enumerate(FINGER_NAMES):
        c1, c2, c3 = curls[idx]
        for seg, deg in enumerate([c1, c2, c3], start=1):
            pb = arm.pose.bones.get(f"J_Bip_{side}_{fname}{seg}")
            if pb:
                set_bone_anat_rot(pb, anat_quat(0.0, sign * deg, 0.0), prev_quats)
    for seg, (rx, ry, rz) in enumerate(thumb, start=1):
        pb = arm.pose.bones.get(f"J_Bip_{side}_Thumb{seg}")
        if pb:
            set_bone_anat_rot(pb, anat_quat(rx, sign * ry, sign * rz), prev_quats)


def animate_body_and_face(arm):
    scene = bpy.context.scene
    act = bpy.data.actions.new("Act1_Prime_270")
    act.use_fake_user = True
    if not arm.animation_data:
        arm.animation_data_create()
    for tr in list(arm.animation_data.nla_tracks):
        arm.animation_data.nla_tracks.remove(tr)
    arm.animation_data.action = act

    for pb in arm.pose.bones:
        pb.scale = (1.0, 1.0, 1.0)
        pb.rotation_mode = 'QUATERNION'

    with open(os.path.join(BASE_DIR, "poses", "act0_end_pose.json"), "r", encoding="utf-8") as f:
        act0_pose = json.load(f)
    start_hips_loc = Vector(act0_pose["hips_location"])
    start_quats = {k: Quaternion(v) for k, v in act0_pose["bones"].items()}

    # Key anatomical poses
    stance_pose = {
        "J_Bip_C_Hips": (-4, 0, -4), "J_Bip_C_Spine": (2, 0, 2), "J_Bip_C_Chest": (3, 0, 2),
        "J_Bip_C_UpperChest": (2, 0, 2), "J_Bip_C_Neck": (-2, 0, 2), "J_Bip_C_Head": (-4, 0, 4),
        "J_Bip_L_UpperLeg": (8, 2, 10), "J_Bip_L_LowerLeg": (-14, 0, 0), "J_Bip_L_Foot": (6, 0, 0),
        "J_Bip_R_UpperLeg": (-6, -2, -10), "J_Bip_R_LowerLeg": (-12, 0, 0), "J_Bip_R_Foot": (18, 0, 0),
        "J_Bip_L_Shoulder": (0, 6, -6), "J_Bip_L_UpperArm": (4, -56, -10), "J_Bip_L_LowerArm": (0, 0, -22), "J_Bip_L_Hand": (0, 0, 0),
        "J_Bip_R_Shoulder": (0, -10, 16), "J_Bip_R_UpperArm": (-32, 34, 48), "J_Bip_R_LowerArm": (0, 0, -88), "J_Bip_R_Hand": (0, -10, 10),
    }
    equip_pose = dict(stance_pose)
    equip_pose.update({
        "J_Bip_C_Head": (-14, -4, -6),  # Glancing down toward Gauntlet in front
        "J_Bip_R_UpperArm": (-34, 32, 54), "J_Bip_R_LowerArm": (0, 0, -96), "J_Bip_R_Hand": (-12, -16, 12),
    })
    roar_pose = dict(stance_pose)
    roar_pose.update({
        "J_Bip_C_Spine": (12, 0, 0), "J_Bip_C_Chest": (12, 0, 0), "J_Bip_C_UpperChest": (8, 0, 0),
        "J_Bip_C_Neck": (18, 0, 0), "J_Bip_C_Head": (28, 0, 0),  # Dramatic head-back roar skyward!
        "J_Bip_L_Shoulder": (0, 14, -22), "J_Bip_L_UpperArm": (-28, -18, -55), "J_Bip_L_LowerArm": (0, 0, -28),
        "J_Bip_R_Shoulder": (0, -14, 22), "J_Bip_R_UpperArm": (-28, 18, 55), "J_Bip_R_LowerArm": (0, 0, -28), "J_Bip_R_Hand": (0, 0, 0),
    })
    snap_pose = dict(stance_pose)
    snap_pose.update({
        "J_Bip_C_Head": (-2, -6, 8),
        "J_Bip_R_UpperArm": (-32, 30, 52), "J_Bip_R_LowerArm": (0, 0, -104), "J_Bip_R_Hand": (14, 8, -18),
    })

    hips_pb = arm.pose.bones["J_Bip_C_Hips"]
    hips_rest_w = arm.matrix_world @ hips_pb.bone.head_local
    prev_quats = dict(start_quats)
    mw = arm.matrix_world

    def blend_poses(pA, pB, t):
        return {k: tuple(lerp(pA[k][i], pB[k][i], t) for i in range(3)) for k in pA}

    for f in range(FRAME_START, FRAME_END + 1):
        if f <= 14:
            # Hold Act 0 landing look-up
            hips_pb.location = start_hips_loc.copy()
            for bn, q in start_quats.items():
                arm.pose.bones[bn].rotation_quaternion = q.copy()
                prev_quats[bn] = q.copy()
            r_hand, l_hand = 'FIST', 'RELAXED'
        elif f <= 58:
            # Slow weighted rise F15..58
            u = ease_in_out_cubic((f - 14) / 44.0)
            hips_w = Vector((0.0, 0.0, lerp(0.42, 0.89, u)))
            set_bone_anat_loc(hips_pb, mw.to_3x3().inverted() @ (hips_w - hips_rest_w))
            hips_pb.location = start_hips_loc.lerp(hips_pb.location, u)
            for bname, degs in stance_pose.items():
                pb = arm.pose.bones[bname]
                q_t = (pb.bone.matrix_local.to_quaternion().inverted() @ anat_quat(*degs) @ pb.bone.matrix_local.to_quaternion()).normalized()
                q_s = start_quats[bname]
                if q_s.dot(q_t) < 0.0:
                    q_t = -q_t
                pb.rotation_quaternion = q_s.slerp(q_t, u)
                prev_quats[bname] = pb.rotation_quaternion.copy()
            r_hand, l_hand = 'RELAXED', 'RELAXED'
        else:
            hips_w = Vector((0.0, 0.0, 0.89 + 0.005 * math.sin(2.0 * math.pi * ((f - 58) / 36.0))))
            set_bone_anat_loc(hips_pb, mw.to_3x3().inverted() @ (hips_w - hips_rest_w))
            if f <= 75:
                cur = blend_poses(stance_pose, equip_pose, smoothstep((f - 58) / 17.0))
                r_hand, l_hand = 'RELAXED', 'RELAXED'
            elif f <= 150:
                cur = equip_pose
                r_hand, l_hand = 'RELAXED', 'RELAXED'
            elif f <= 176:
                u = smoothstep((f - 150) / 26.0)
                cur = blend_poses(equip_pose, roar_pose, u)
                r_hand, l_hand = 'FIST', 'FIST'
            elif f <= 224:
                # Tremble slightly at peak cosmic surge
                trem = 1.5 * math.sin(f * 1.9) if f <= 210 else 0.0
                cur = dict(roar_pose)
                cur["J_Bip_C_Chest"] = (roar_pose["J_Bip_C_Chest"][0] + trem, 0, 0)
                r_hand, l_hand = 'FIST', 'FIST'
            elif f <= 240:
                cur = blend_poses(roar_pose, snap_pose, ease_in_out_cubic((f - 224) / 16.0))
                r_hand, l_hand = 'RELAXED', 'RELAXED'
            else:
                cur = snap_pose
                r_hand = 'SNAP_READY' if f < 256 else 'SNAP_DONE'
                l_hand = 'RELAXED'

            for bname, degs in cur.items():
                set_bone_anat_rot(arm.pose.bones[bname], anat_quat(*degs), prev_quats)

        if f > 14:
            apply_hand_state(arm, 'L', l_hand, prev_quats)
            apply_hand_state(arm, 'R', r_hand, prev_quats)

        # Ground clamp feet to Z = 0.000m
        bpy.context.view_layer.update()
        low_z = min((mw @ arm.pose.bones["J_Bip_L_ToeBase"].head).z - SHOE_SOLE_OFFSET,
                    (mw @ arm.pose.bones["J_Bip_R_ToeBase"].head).z - SHOE_SOLE_OFFSET)
        hips_pb.location += hips_pb.bone.matrix_local.to_3x3().inverted() @ (mw.to_3x3().inverted() @ Vector((0, 0, -low_z)))

        hips_pb.keyframe_insert("location", frame=f)
        for pb in arm.pose.bones:
            if pb.name.startswith("J_Bip_"):
                pb.keyframe_insert("rotation_quaternion", frame=f)

    # Secondary Hair & Coat Physics across F1..270
    hair_bones = [pb for pb in arm.pose.bones if "HairJ" in pb.name]
    coat_bones = [pb for pb in arm.pose.bones if "CoatSkirt" in pb.name]
    head_pb = arm.pose.bones["J_Bip_C_Head"]
    head_pos = {}
    for f in range(FRAME_START, FRAME_END + 1):
        scene.frame_set(f)
        bpy.context.view_layer.update()
        head_pos[f] = (mw @ head_pb.head).copy()

    dt = 1.0 / FPS
    sub_dt = dt / 3.0
    spring_pull = Vector((0, 0, -1))
    spring_vel = Vector((0, 0, 0))
    for f in range(FRAME_START, FRAME_END + 1):
        scene.frame_set(f)
        bpy.context.view_layer.update()
        v_h = (head_pos[min(FRAME_END, f + 1)] - head_pos[max(FRAME_START, f - 1)]) / (2.0 * dt)
        tgt = (Vector((0, 0, -9.81)) - v_h * 1.15).normalized()
        for _ in range(3):
            frc = (tgt - spring_pull) * 28.0 - spring_vel * 8.5
            spring_vel += frc * sub_dt
            spring_pull = (spring_pull + spring_vel * sub_dt).normalized()
        for pb in hair_bones:
            is_r = (pb.parent and pb.parent.name == "J_Bip_C_Head")
            max_d = 22.0 if is_r else 8.0
            mp = mw @ (pb.parent.matrix if pb.parent else Matrix.Identity(4))
            rd = (mp.to_3x3() @ Vector((0, 0, -1))).normalized()
            ang = min(math.acos(clamp(rd.dot(spring_pull), -1, 1)) * 0.55, math.radians(max_d))
            ax = rd.cross(spring_pull)
            ql = (mw @ pb.matrix).to_quaternion().inverted() @ Quaternion(ax.normalized(), ang) @ (mw @ pb.matrix).to_quaternion() if ang > 1e-4 and ax.length > 1e-5 else Quaternion((1, 0, 0, 0))
            pb.rotation_quaternion = ql.normalized()
            pb.keyframe_insert("rotation_quaternion", frame=f)
        for pb in coat_bones:
            pb.rotation_quaternion = Quaternion((1, 0, 0, 0))
            pb.keyframe_insert("rotation_quaternion", frame=f)

    # Facial Acting & Eye Glow Continuity
    face = next((o for o in bpy.data.objects if o.type == 'MESH' and o.name.startswith('Face')), None)
    if face and face.data.shape_keys:
        kb = face.data.shape_keys.key_blocks
        def sk(n, v, fr):
            if n in kb:
                kb[n].value = v
                kb[n].keyframe_insert("value", frame=fr)
        for n in ["Fcl_EYE_Close", "Fcl_ALL_Fun", "Fcl_EYE_Joy", "Fcl_BRW_Angry", "Fcl_ALL_Surprised", "Fcl_MTH_A", "Fcl_ALL_Angry"]:
            sk(n, 0.0, 1)
        sk("Fcl_ALL_Surprised", 0.30, 66)
        sk("Fcl_ALL_Surprised", 0.0, 90)
        sk("Fcl_BRW_Angry", 0.70, 155)
        sk("Fcl_MTH_A", 0.85, 178)
        sk("Fcl_ALL_Angry", 0.85, 178)
        sk("Fcl_MTH_A", 0.85, 208)
        sk("Fcl_ALL_Angry", 0.85, 208)
        sk("Fcl_MTH_A", 0.0, 228)
        sk("Fcl_ALL_Angry", 0.0, 228)
        sk("Fcl_BRW_Angry", 0.15, 236)
        sk("Fcl_ALL_Fun", 0.60, 240)
        sk("Fcl_EYE_Joy", 0.20, 240)

    iris_mat = bpy.data.materials.get("N00_000_00_EyeIris_00_EYE (Instance)")
    if iris_mat and iris_mat.use_nodes:
        em = next((n for n in iris_mat.node_tree.nodes if n.type == "EMISSION"), None)
        if em:
            s = em.inputs["Strength"]
            for fk, ev in [(1, 8.5), (50, 2.0), (150, 2.0), (176, 14.0), (215, 10.0), (236, 3.0), (FRAME_END, 3.0)]:
                s.default_value = ev
                s.keyframe_insert("default_value", frame=fk)


# ==============================================================================
# PHASE 4: THANOS CINEMATOGRAPHY (Cam_Master) & COMPOSITOR FOG_GLOW
# ==============================================================================
def setup_thanos_camera(cols, hand_plate):
    scene = bpy.context.scene
    cam = bpy.data.objects.new("Cam_Master", bpy.data.cameras.new("Cam_Master"))
    cols["04_Cameras"].objects.link(cam)
    scene.camera = cam
    cam.data.sensor_fit = 'VERTICAL'
    cam.data.sensor_height = 24.0
    cam.data.clip_start = 0.05
    cam.rotation_mode = 'XYZ'

    arm = bpy.data.objects["Armature"]
    head_pb = arm.pose.bones["J_Bip_C_Head"]

    for f in range(FRAME_START, FRAME_END + 1):
        scene.frame_set(f)
        bpy.context.view_layer.update()
        hd_w = arm.matrix_world @ head_pb.head
        gp_w = hand_plate.matrix_world.translation

        if f <= 60:
            # Shot 1: Slow pull-back from glowing-eye close-up (95mm -> 38mm)
            u = ease_in_out_cubic((f - 1) / 59.0)
            loc = Vector((0.0, lerp(1.10, 2.50, u), lerp(0.70, 0.92, u)))
            tgt = Vector((0.0, 0.0, lerp(0.68, 0.96, u)))
            lens = lerp(95.0, 38.0, u)
            cam.data.dof.use_dof = (f < 40)
            cam.data.dof.focus_distance = (tgt - loc).length
            cam.data.dof.aperture_fstop = lerp(1.4, 4.0, u)
        elif f <= 150:
            # Shot 2: Continuous glide-in curving ~25 deg around Gauntlet (38mm -> 75mm)
            u = ease_in_out_cubic((f - 60) / 90.0)
            ang = math.radians(25.0 * u)
            dist = lerp(2.50, 0.62, u)
            off = Vector((dist * math.sin(ang), dist * math.cos(ang), lerp(-0.15, 0.04, u)))
            tgt = Vector((0.0, 0.0, 0.96)).lerp(gp_w, u)
            loc = tgt + off
            lens = lerp(38.0, 75.0, u)
            cam.data.dof.use_dof = True
            cam.data.dof.focus_object = hand_plate
            cam.data.dof.aperture_fstop = lerp(4.0, 2.0, u)
        elif f <= 175:
            # Shot 3A: Hard cut to low-angle medium surge (35mm, 18 deg up-tilt) + tremor
            u = (f - 151) / 24.0
            trem = Vector((0.008 * math.sin(f * 2.3), 0.0, 0.008 * math.cos(f * 3.1)))
            loc = Vector((0.0, lerp(1.65, 1.48, u), 0.95)) + trem
            tgt = Vector((0.0, 0.0, 1.38))
            lens = 35.0
            cam.data.dof.use_dof = False
        elif f <= 192:
            # Shot 3B: Fast low whip-orbit under chin looking steeply upward (28mm)
            u = smoothstep((f - 175) / 17.0)
            loc = Vector((0.0, lerp(1.48, 1.15, u), lerp(0.95, 1.05, u)))
            tgt = Vector((0.0, 0.0, lerp(1.38, 1.56, u)))
            lens = lerp(35.0, 28.0, u)
            cam.data.dof.use_dof = False
        elif f <= 235:
            # Shot 3C: Hard cut to God's-Eye Top-Down Crane Descent (Z=3.45->1.65, Y=0.95->1.45)
            u = ease_in_out_cubic((f - 193) / 42.0)
            loc = Vector((0.0, lerp(0.95, 1.45, u), lerp(3.45, 1.65, u)))
            tgt = Vector((0.0, 0.0, lerp(1.25, 1.32, u)))
            lens = lerp(28.0, 42.0, u)
            cam.data.dof.use_dof = False
        else:
            # Shot 3D: Tight 50mm Hero MCU + 2-frame snap punch at F256
            u = smoothstep((f - 236) / 14.0)
            punch = -0.05 if f in (256, 257) else 0.0
            loc = Vector((0.04 * u, lerp(1.45, 1.18, u) + punch, lerp(1.65, 1.42, u)))
            tgt = Vector((0.02, 0.0, lerp(1.32, 1.38, u)))
            lens = lerp(42.0, 50.0, u)
            cam.data.dof.use_dof = False

        cam.location = loc
        cam.rotation_euler = (tgt - loc).normalized().to_track_quat('-Z', 'Y').to_euler('XYZ')
        cam.data.lens = lens
        cam.keyframe_insert("location", frame=f)
        cam.keyframe_insert("rotation_euler", frame=f)
        cam.data.keyframe_insert("lens", frame=f)

    # CONSTANT interpolation on hard-cut frames F150 & F192
    for id_db in (cam, cam.data):
        for fc in get_action_fcurves(id_db):
            for kp in fc.keyframe_points:
                fr = int(round(kp.co[0]))
                if fr in (150, 192):
                    kp.interpolation = 'CONSTANT'
                else:
                    kp.interpolation = 'BEZIER'
                    kp.handle_left_type = 'AUTO_CLAMPED'
                    kp.handle_right_type = 'AUTO_CLAMPED'

    # Blender 5.2 Compositor Fog Glow
    nt = scene.compositing_node_group
    if nt is None:
        nt = bpy.data.node_groups.new("Act1_Compositor", "CompositorNodeTree")
        scene.compositing_node_group = nt
    nt.nodes.clear()
    rl = nt.nodes.new("CompositorNodeRLayers")
    glare = nt.nodes.new("CompositorNodeGlare")
    glare.inputs["Type"].default_value = "Fog Glow"
    glare.inputs["Threshold"].default_value = 1.4
    glare.inputs["Strength"].default_value = 0.72
    glare.inputs["Size"].default_value = 0.75
    out_n = nt.nodes.new("NodeGroupOutput")
    if not nt.interface.items_tree:
        nt.interface.new_socket(name="Image", in_out='OUTPUT', socket_type='NodeSocketColor')
    nt.links.new(rl.outputs["Image"], glare.inputs["Image"])
    nt.links.new(glare.outputs["Image"], out_n.inputs["Image"])

    for area in bpy.context.window_manager.windows[0].screen.areas:
        if area.type == 'VIEW_3D':
            for sp in area.spaces:
                if sp.type == 'VIEW_3D':
                    sp.shading.use_compositor = 'CAMERA'


def build_act1_v2():
    cols, stone_rim, surge_light = setup_scene_and_env()
    hand_plate = build_tapered_gauntlet(cols, stone_rim, surge_light)
    build_cosmic_veins(cols)
    animate_body_and_face(bpy.data.objects["Armature"])
    setup_thanos_camera(cols, hand_plate)
    bpy.context.scene.frame_set(144)
    bpy.context.view_layer.update()
    print("SUCCESS: ACT 1 v2 (270 frames @ 30fps) built.")


if __name__ == "__main__":
    build_act1_v2()
