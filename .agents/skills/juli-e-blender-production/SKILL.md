---
name: juli-e-blender-production
description: >-
  End-to-end Blender 5.2 + Blender MCP production skill for the JULI-E VRM / Infinity Gauntlet
  3D anime-cinematic Shorts pipeline. Enforces i7-9850H/UHD-630 thermal safety, Blender 5.2
  Channelbag/Compositor/bmesh APIs, bone-roll-immune VRM quaternion math, Euler/quaternion
  continuity (zero 360-degree flips), premade Gauntlet co-axial mirroring & forward nanotech
  wipe, 9:16 mobile-safe camera framing, OpenGL playblast batching, and AUTOblender Git backups.
  Use on any Blender 5.2 / JULI-E animation, rigging, lighting, or playblast task in this project.
---

# JULI-E Blender 5.2 Production Skill

Battle-tested engineering & animation rules distilled from building Act 0 and Act 1 (`Frames 1–186`) in Blender 5.2 via Blender MCP.

---

## 1. Hardware, Thermal & Blender 5.2 API Rules

- **Thermal Safety (i7-9850H + Intel UHD 630):**
  - Keep `VIEW_3D` in `SOLID` shading while running scripts; use `MATERIAL` only during `look` audits and final OpenGL playblasts.
  - Set `FPS = 30`, `scene.render.use_simplify = True`, `simplify_subdivision = 0`, `simplify_gpu_textures = '1024'`, `use_persistent_data = False`, and `scene.render.use_sequencer = False` (prevents pure-black EEVEE/OpenGL renders).
  - Never insert bone `Scale` keyframes.
- **Blender 5.2 API Gotchas (Verified):**
  - **Channelbag F-Curves:** Always use `bpy_extras.anim_utils.action_get_channelbag_for_slot(act, slot)` with legacy `act.fcurves` fallback.
  - **Pose Bone Selection:** Use `pb.select = True` on `PoseBone` (NOT `pb.bone.select`).
  - **Compositor Glare:** Socket-based — `glare.inputs["Type"].default_value = 'Fog Glow'` (Title Case, NOT `'FOG_GLOW'`).
  - **Post-`open_mainfile` Context:** `bpy.context.screen` and `bpy.context.active_object` may be `None` immediately after `bpy.ops.wm.open_mainfile(...)`:
    - Access areas via `bpy.context.window_manager.windows[0].screen.areas`.
    - Create procedural meshes via `bmesh` + `bpy.data.meshes.new(...)` + `bpy.data.objects.new(...)` instead of `bpy.ops.mesh.primitive_*`.
  - **`DataTransfer` / `modifier_apply`:** Wrap in `bpy.context.temp_override(object=obj, active_object=obj, selected_objects=[obj], selected_editable_objects=[obj])`.

---

## 2. JULI-E VRM Rig & Continuity Math

- **Scene Orientation:** Character faces `+Y`; `Cam_Master` sits on `+Y` looking `-Y`; `SHOE_SOLE_OFFSET = 0.041m`.
- **Rest Pose Limb Axes:**
  - `J_Bip_R_Shoulder -> UpperArm -> LowerArm -> Hand -> Middle3` extends along **`+X`** (`+Z` = back of hand, `-Z` = palm, `+Y` = thumb).
  - `J_Bip_L_*` arm extends along **`-X`**.
  - `J_Bip_L/R_UpperLeg -> LowerLeg -> Foot` points **`-Z`**; `Foot -> ToeBase` points **`+Y`** (`-pitch` = plantar flexion / pointed toes).
- **Bone-Roll-Immune Anatomical Quaternions:**
  ```python
  q_rest = pb.bone.matrix_local.to_quaternion()
  q_local = (q_rest.inverted() @ q_anat @ q_rest).normalized()
  ```
- **Mandatory Continuity (Prevent 360° Backflips & 90° Camera Spikes):**
  - **Bones:** Enforce `if q_new.dot(q_prev) < 0.0: q_new = -q_new` across every keyframe (critical when blending out of `poses/act0_end_pose.json` where `J_Bip_C_Hips` has `w = -0.943`).
  - **Camera Euler:** Enforce `eul = q.to_euler(cam.rotation_mode, prev_euler)` across every keyframe so `Z` never wraps `+180° -> -175°` (`355°` off-screen whip) or `(-90°, +180°, 0) -> (+90°, 0, +180°)` (`90°` roll spike).
  - **Interpolation:** Set `BEZIER` with `AUTO_CLAMPED` handles on all animation curves (except `CONSTANT` on visibility/mask toggles).

---

## 3. Premade Gauntlet Fitting, Nanotech Wipe & Gold Lighting

- **Co-Axial Mirroring (`manoplainfinitoglb.glb` Left -> Right Hand):**
  - Transform vertices deterministically in `bmesh` in `REST` pose along `J_Bip_R_LowerArm -> Middle3`:
    `X = cuff_x + s * ry`, `Y = hand_y - s * rx`, `Z = hand_z + s * rz`, then `bmesh.ops.recalc_face_normals` and `Shade Smooth`.
  - Skin via `DataTransfer` (`VGROUP_WEIGHTS`, `POLYINTERP_NEAREST`) restricted to the `17` `J_Bip_R_*` arm/hand/finger vertex groups.
- **Guaranteed Forward Nanotech Sweep:**
  - Parent `FX_NanoWipe_Ctrl` to `J_Bip_R_LowerArm` at the cuff with its local `+X` aligned to `(Middle3.tail - LowerArm.head)` (verify `dot >= 0.99`).
  - Drive `ShaderNodeTexCoord(Object=FX_NanoWipe_Ctrl).X` against an animated `ShaderNodeValue` (`Wipe_Progress`: `F75` cuff -> `F112` past fingertips) with a `22.0` golden-amber leading edge.
  - Keyframe `Mask_R_Hand` (`CONSTANT`) on `Body` to stay `False` (`F1–87`) and turn `True` (`F88+`) only after the wave passes the wrist.
- **Studio Specular Gold Rig (`04_Lighting`):**
  - Use 3 Area Lights (`Light_Studio_Key_Overhead`, `Light_Studio_Gold_Strip` front-left, `Light_Studio_Cyan_Rim` back-right) with `Metallic = 0.90`, `Roughness = 0.24`.
  - Delete any stray `Vein_*` curves (`03_Cosmic_VFX`) before levitation so no glowing tubes clip the sleeve/collar.

---

## 4. Portfolio Camera (`Cam_Master`) & Biomechanical Standards

- **9:16 Safe-Zone Framing:** `1920x1080`, `sensor_fit = 'VERTICAL'`, `sensor_height = 24.0mm`, `clip_start = 0.05`. Keep face + Gauntlet inside the center `31.64%` width.
- **DoF Discipline:** Keyframe `cam.data.dof.focus_distance` directly (do NOT leave `focus_object = Premade_Gauntlet` active during `95mm f/1.4` eye close-ups).
- **Biomechanical Checkpoints:**
  - **Arm Lift:** `J_Bip_R_Shoulder` leads by `3` frames, elbow stays rib-tucked, `J_Bip_R_Hand` trails by `2` frames, fingers cascade (`Index -> Little`).
  - **Living Micro-Motion:** Subtle chest breathing (`±1.5°`), shoulder float (`±0.8°`), Mind Stone recoil (`F142`), eye-bone glances (`J_Adj_L/R_FaceEye`), and facial expressions (`Fcl_ALL_Fun`, `Fcl_EYE_Close`).
  - **Cosmic Levitation (`F150–186`):** Hard-lock `Right Arm + 15 Fingers` verbatim to `F150`, peel heels before toes (`F151–157`), cap head upward pitch `<= +6°` (face 100% visible), bend knees asymmetrically (`-34° L / -18° R`) with pointed toes (`-35° / -38°`), bake critically damped hair/coat-skirt springs **last**, and drive a counter-moving low-angle crane (`0.14s` target lag) with `14` parallax floor shards.

---

## 5. Mandatory Visual Audits, Playblasts & Git Workflow

- **Visual Gates First:** Before rendering a playblast, inspect key frames via `look(frames=[...], mode="frames", view="camera", shading="material")` and verify `0.000000` lock error / zero clipping / face visibility.
- **Batched OpenGL Playblast (`MATERIAL`, Overlays OFF, `640x360`, `30 FPS`):**
  - Render in `<= 75`-frame batches using `bpy.ops.render.opengl(animation=True)` to stay well below the 3-minute MCP timeout, then restore `SOLID` + overlays ON + `1920x1080`.
  - Mux with `ffmpeg -y -framerate 30 -start_number 1 -i "frame_%04d.png" -c:v libx264 -pix_fmt yuv420p -movflags +faststart out.mp4` and delete temporary PNG folders.
- **GitHub Backup (`https://github.com/sp25126/AUTOblender.git`):**
  - Always commit and push a backup to `main` before deleting intermediate `.blend` / `.blend1` / `.mp4` files, and never overwrite the user's approved main `.blend` when testing experimental scripts (save to an isolated `test_*.blend` first).
